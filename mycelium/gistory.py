"""Minimal Python client for the Gistory sync relay.

Transport only: key derivation, the ``iv.ciphertext`` payload codec, and the
relay routes. Colony merge rules live in :mod:`mycelium.colony`. The protocol
is pinned at Gistory ``ea08fbd`` (``src/sync/SPEC.md``).

Installing ``mycelium-db[forage]`` brings in ``cryptography`` for AES-GCM.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

PBKDF2_ITERATIONS = 100_000
TAG_RAW = 0x01
TAG_DEFLATE = 0x02
MAX_DECODED_PLAINTEXT_BYTES = 64 * 1024 * 1024
PULL_LIMIT = 500
DEFAULT_RELAY = "https://gistory.creadev.org"
# Cloudflare's browser-integrity guard answers Python-urllib's default UA with 1010.
USER_AGENT = "mycelium-gistory/0.1 (+https://github.com/dhaupin/mycelium)"

_TOKEN = re.compile(r"^GS1-([A-Za-z0-9-]{8,64})\.([A-Za-z0-9_-]{43,128})$", re.IGNORECASE)


def default_relay() -> str:
    return (os.environ.get("MYCELIUM_FORAGE_RELAY") or DEFAULT_RELAY).rstrip("/")


class GistoryError(RuntimeError):
    """The relay, the token, or the ciphertext is unusable."""


@dataclass(frozen=True)
class Pairing:
    chain_id: str
    write_secret: str


def _aesgcm():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:  # pragma: no cover - exercised only without the extra
        raise GistoryError(
            "the Gistory client needs cryptography; install mycelium-db[forage]"
        ) from exc
    return AESGCM


def derive_key(passphrase: str, chain_id: str) -> bytes:
    if not passphrase:
        raise GistoryError("passphrase must not be empty")
    if not chain_id:
        raise GistoryError("chain id must not be empty")
    return hashlib.pbkdf2_hmac(
        "sha256",
        passphrase.encode("utf-8"),
        chain_id.encode("utf-8"),
        PBKDF2_ITERATIONS,
        dklen=32,
    )


def _deflate(body: bytes) -> bytes:
    import zlib

    compressor = zlib.compressobj(level=9, wbits=-15)
    return compressor.compress(body) + compressor.flush()


def _inflate(body: bytes) -> bytes:
    import zlib

    decompressor = zlib.decompressobj(-15)
    out = decompressor.decompress(body, MAX_DECODED_PLAINTEXT_BYTES)
    if decompressor.unconsumed_tail:
        raise GistoryError("ciphertext inflates past the plaintext ceiling")
    out += decompressor.flush()
    if len(out) > MAX_DECODED_PLAINTEXT_BYTES:
        raise GistoryError("ciphertext inflates past the plaintext ceiling")
    return out


def _encode_body(data) -> bytes:
    body = json.dumps(
        data, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")
    deflated = _deflate(body)
    if len(deflated) < len(body):
        return bytes([TAG_DEFLATE]) + deflated
    return bytes([TAG_RAW]) + body


def encrypt_payload(data, key: bytes) -> str:
    iv = os.urandom(12)
    ciphertext = _aesgcm()(key).encrypt(iv, _encode_body(data), None)
    return base64.b64encode(iv).decode("ascii") + "." + base64.b64encode(
        ciphertext
    ).decode("ascii")


def decrypt_payload(payload: str, key: bytes):
    try:
        iv64, data64 = payload.split(".", 1)
        iv = base64.b64decode(iv64, validate=True)
        ciphertext = base64.b64decode(data64, validate=True)
    except (ValueError, TypeError) as exc:
        raise GistoryError("malformed ciphertext") from exc
    try:
        plaintext = _aesgcm()(key).decrypt(iv, ciphertext, None)
    except Exception as exc:  # cryptography raises InvalidTag
        raise GistoryError("ciphertext did not authenticate") from exc
    if not plaintext:
        raise GistoryError("empty plaintext")
    tag, body = plaintext[0], plaintext[1:]
    if tag == TAG_RAW:
        text = body
    elif tag == TAG_DEFLATE:
        text = _inflate(body)
    else:
        text = plaintext
    try:
        return json.loads(text.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GistoryError("plaintext is not JSON") from exc


def new_chain_id() -> str:
    import uuid

    return str(uuid.uuid4())


def new_write_secret() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")


def pairing_token(chain_id: str, write_secret: str) -> str:
    return f"GS1-{chain_id}.{write_secret}"


def parse_pairing_token(token: str) -> Pairing:
    match = _TOKEN.match((token or "").strip())
    if not match:
        raise GistoryError("pairing token must look like GS1-<chainId>.<writeSecret>")
    return Pairing(match.group(1), match.group(2))


def device_id_for(name: str) -> str:
    return hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]


class GistoryClient:
    """One device on one chain. The passphrase never leaves this object."""

    def __init__(
        self,
        *,
        relay: str = DEFAULT_RELAY,
        chain_id: str,
        write_secret: str,
        device_id: str,
        device_name: str,
        passphrase: str | None = None,
        key: bytes | None = None,
        timeout: float = 20.0,
    ):
        if key is None:
            key = derive_key(passphrase or "", chain_id)
        self.relay = (relay or DEFAULT_RELAY).rstrip("/")
        self.chain_id = chain_id
        self.write_secret = write_secret
        self.device_id = device_id
        self.device_name = device_name
        self.key = key
        self.timeout = timeout

    def _request(self, method: str, path: str, *, body=None, headers=None) -> dict:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request_headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if body is not None:
            request_headers["Content-Type"] = "application/json"
        request_headers.update(headers or {})
        last_error = None
        for attempt in range(3):
            request = urllib.request.Request(
                f"{self.relay}{path}",
                data=data,
                headers=request_headers,
                method=method,
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    raw = response.read().decode("utf-8") or "{}"
                    return json.loads(raw)
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:200]
                if exc.code == 429 and attempt < 2:
                    retry = exc.headers.get("Retry-After", "1")
                    try:
                        delay = min(max(float(retry), 0.5), 5.0)
                    except (TypeError, ValueError):
                        delay = 1.0
                    time.sleep(delay)
                    last_error = f"{exc.code} {detail}"
                    continue
                raise GistoryError(
                    f"relay {method} {path} failed: {exc.code} {detail}"
                ) from None
            except urllib.error.URLError as exc:
                raise GistoryError(f"relay unreachable: {exc.reason}") from None
        raise GistoryError(f"relay {method} {path} failed: {last_error or 'throttled'}")

    def handshake(self) -> dict:
        return self._request(
            "POST",
            "/sync/handshake",
            body={
                "chainId": self.chain_id,
                "deviceId": self.device_id,
                "deviceName": self.device_name,
                "writeSecret": self.write_secret,
            },
        )

    def push(self, data) -> dict:
        return self._request(
            "POST",
            "/sync/push",
            body={
                "chainId": self.chain_id,
                "deviceId": self.device_id,
                "data": encrypt_payload(data, self.key),
                "writeSecret": self.write_secret,
            },
        )

    def _read_device_id(self) -> str:
        # The relay excludes the caller's own rows. A stateless CLI still has
        # to see its own live claim and prior receipts, so read under a stable
        # observer identity. It never handshakes and is not in the roster.
        return "read-" + hashlib.sha256(self.device_id.encode("utf-8")).hexdigest()[:32]

    def pull(self, since: int = 0, *, include_self: bool = False) -> dict:
        records = []
        watermark = int(since or 0)
        read_device = self._read_device_id() if include_self else self.device_id
        for _ in range(20):
            query = urllib.parse.urlencode(
                {
                    "chain": self.chain_id,
                    "since": watermark,
                    "deviceId": read_device,
                    "limit": PULL_LIMIT,
                }
            )
            page = self._request("GET", f"/sync/pull?{query}")
            blobs = page.get("blobs") or []
            for blob in blobs:
                records.append(
                    {
                        "seq": blob.get("seq"),
                        "deviceId": blob.get("deviceId"),
                        "data": decrypt_payload(blob.get("data", ""), self.key),
                    }
                )
            server_seq = int(page.get("serverSeq") or watermark)
            if not blobs:
                watermark = max(watermark, server_seq)
                break
            watermark = max(watermark, int(blobs[-1].get("seq") or watermark))
            if len(blobs) < PULL_LIMIT:
                break
        return {"records": records, "serverSeq": watermark}

    def status(self) -> dict:
        query = urllib.parse.urlencode(
            {"chain": self.chain_id, "deviceId": self.device_id}
        )
        return self._request(
            "GET",
            f"/sync/status?{query}",
            headers={"X-Gistry-Write-Secret": self.write_secret},
        )
