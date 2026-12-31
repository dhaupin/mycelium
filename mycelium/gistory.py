"""Mycelium's Gistory transport, built on the published ``gistory-sync`` package.

The framing, key derivation, and relay routes are owned by Gistory. Mycelium
keeps only policy that belongs to a forager: its relay environment variable,
bounded 429/503 retries, and the observer identity used to read its own writes.
"""

from __future__ import annotations

import os
import time

from gistory_sync import (
    DEFAULT_RELAY,
    MAX_DECODED_PLAINTEXT_BYTES,
    PBKDF2_ITERATIONS,
    PULL_LIMIT,
    TAG_DEFLATE,
    TAG_RAW,
    GistoryError,
    Pairing,
    decrypt_payload,
    derive_key,
    device_id_for,
    encrypt_payload,
    new_chain_id,
    new_write_secret,
    pairing_token,
    parse_pairing_token,
)
from gistory_sync import GistoryClient as _GistoryClient

USER_AGENT = "mycelium-gistory/0.2 (+https://github.com/dhaupin/mycelium)"

_RETRY_ATTEMPTS = 3
_RETRY_FLOOR_SECONDS = 0.5
_RETRY_CEILING_SECONDS = 60.0
_DEFAULT_RETRY_SECONDS = 1.0

# A route's answer must carry this field. An empty 200, a proxy's HTML page, or a
# changed payload shape would otherwise read as "nothing there", which for a
# colony means no devices, no claims, and no head.
_RESPONSE_FIELDS = {
    "/sync/handshake": "serverSeq",
    "/sync/push": "seq",
    "/sync/pull": "blobs",
    "/sync/status": "serverSeq",
}


def default_relay() -> str:
    return (
        os.environ.get("MYCELIUM_FORAGE_RELAY")
        or os.environ.get("GISTORY_RELAY")
        or DEFAULT_RELAY
    ).rstrip("/")


class GistoryClient(_GistoryClient):
    """A relay client with Mycelium's env, retries, and own-read semantics."""

    def __init__(
        self,
        *,
        relay: str | None = None,
        write_secret: str = "",
        **kwargs,
    ):
        super().__init__(
            relay=relay or default_relay(),
            write_secret=write_secret,
            **kwargs,
        )

    def _request(self, method: str, path: str, *, body=None, headers=None) -> dict:
        route = path.split("?", 1)[0]
        payload = self._request_with_retries(
            method, path, body=body, headers=headers
        )
        field = _RESPONSE_FIELDS.get(route)
        if field is not None:
            if not isinstance(payload, dict) or field not in payload:
                raise GistoryError(
                    f"relay {method} {route} returned no {field!r}; "
                    "an empty or unexpected answer is not an empty colony"
                )
        return payload

    def _request_with_retries(self, method: str, path: str, *, body, headers) -> dict:
        for attempt in range(_RETRY_ATTEMPTS):
            try:
                return super()._request(method, path, body=body, headers=headers)
            except GistoryError as exc:
                if not exc.retryable or attempt == _RETRY_ATTEMPTS - 1:
                    raise
                wait_ms = (
                    exc.retry_after_ms
                    if exc.retry_after_ms is not None
                    else int(_DEFAULT_RETRY_SECONDS * 1000)
                )
                delay = min(
                    max(wait_ms / 1000, _RETRY_FLOOR_SECONDS),
                    _RETRY_CEILING_SECONDS,
                )
                time.sleep(delay)
        raise GistoryError(f"relay {method} {path} failed after retries")


__all__ = [
    "DEFAULT_RELAY",
    "MAX_DECODED_PLAINTEXT_BYTES",
    "PBKDF2_ITERATIONS",
    "PULL_LIMIT",
    "TAG_DEFLATE",
    "TAG_RAW",
    "GistoryClient",
    "GistoryError",
    "Pairing",
    "USER_AGENT",
    "decrypt_payload",
    "default_relay",
    "derive_key",
    "device_id_for",
    "encrypt_payload",
    "new_chain_id",
    "new_write_secret",
    "pairing_token",
    "parse_pairing_token",
]
