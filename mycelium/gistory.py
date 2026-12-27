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
_RETRY_CEILING_SECONDS = 5.0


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
        for attempt in range(_RETRY_ATTEMPTS):
            try:
                return super()._request(method, path, body=body, headers=headers)
            except GistoryError as exc:
                if not exc.retryable or attempt == _RETRY_ATTEMPTS - 1:
                    raise
                delay = min(
                    max((exc.retry_after_ms or 1000) / 1000, 0.5),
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
