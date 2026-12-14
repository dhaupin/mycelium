"""Bounded-range reads for ``MYCS4`` snapshots over HTTP.

``HttpRangeSource`` implements the same ``size``/``read`` surface as the local
file source, so the existing MYCS4 parser and record reader work unchanged. A
remote reader must send one Range request per section or record; it must never
download the whole object to answer one record.

This is transport, not authentication. Pass a pre-signed URL or an
``Authorization`` header for a private R2 bucket. The source refuses a server
that ignores ``Range`` instead of silently accepting a full-object response.
"""

from __future__ import annotations

import json
import math
import re
import struct
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

import numpy as np

from .http_util import open_url
from .portable4 import (
    SECTION_CODES,
    SECTION_KEY_BLOB,
    SECTION_MANIFEST,
    SECTION_PAYLOAD_BLOB,
    SECTION_RECORD_INDEX,
    content_hash,
    read_header,
    read_section,
)
from .store.codecs import codec_from_metadata

_CONTENT_RANGE = re.compile(r"bytes\s+(\d+)-(\d+)/(\d+|\*)")


def _reject_constant(value: str):
    raise ValueError(f"MYCS4 JSON has a non-finite number: {value}")


@dataclass(frozen=True)
class RangeStats:
    requests: int
    bytes_read: int
    ranges: tuple[tuple[int, int], ...]

    def to_dict(self) -> dict:
        return {
            "requests": self.requests,
            "bytes_read": self.bytes_read,
            "ranges": [{"offset": offset, "length": length} for offset, length in self.ranges],
        }


class CountingRangeSource:
    def __init__(self, source):
        self.source = source
        self.requests = 0
        self.bytes_read = 0
        self.ranges: list[tuple[int, int]] = []

    def size(self) -> int:
        return self.source.size()

    def read(self, offset: int, length: int) -> bytes:
        data = self.source.read(offset, length)
        self.requests += 1
        self.bytes_read += len(data)
        self.ranges.append((offset, length))
        return data

    def stats(self) -> RangeStats:
        return RangeStats(self.requests, self.bytes_read, tuple(self.ranges))


class HttpRangeSource:
    def __init__(
        self, url: str, headers=None, timeout: float = 30.0, token: str | None = None
    ):
        if not isinstance(url, str) or not url:
            raise ValueError("url must be a non-empty string")
        if urlsplit(url).scheme not in ("http", "https"):
            raise ValueError("url must use http:// or https://")
        self.url = url
        merged = {"Accept-Encoding": "identity", **dict(headers or {})}
        if token and not any(name.lower() == "authorization" for name in merged):
            merged["Authorization"] = f"Bearer {token}"
        self.headers = merged
        try:
            timeout_value = float(timeout)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("timeout must be a positive number") from error
        if not math.isfinite(timeout_value) or timeout_value <= 0:
            raise ValueError("timeout must be a positive number")
        self.timeout = timeout_value
        self._size: int | None = None
        self._etag: str | None = None

    def size(self) -> int:
        if self._size is None:
            self._size = self._discover_size()
        return self._size

    def read(self, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0:
            raise ValueError("range must not be negative")
        if length == 0:
            return b""
        size = self.size()
        if offset + length > size:
            raise ValueError("range is outside the snapshot")
        response = self._open(
            "GET",
            {
                "Range": f"bytes={offset}-{offset + length - 1}",
                **self._if_match(),
            },
        )
        try:
            status = response.status
            body = response.read(length + 1)
            etag = response.headers.get("ETag")
            content_range = response.headers.get("Content-Range")
        finally:
            response.close()
        if status == 206:
            match = _CONTENT_RANGE.fullmatch((content_range or "").strip())
            if not match:
                raise ValueError("HTTP server returned 206 without a valid Content-Range")
            start, end, total = match.groups()
            if total != "*" and int(total) != size:
                raise ValueError("HTTP object size changed while reading")
            if int(start) != offset or int(end) != offset + length - 1:
                raise ValueError("HTTP server returned the wrong byte range")
        elif status == 200 and offset == 0 and length == size:
            pass
        else:
            raise ValueError(
                f"HTTP server ignored the Range request (status {status})"
            )
        if len(body) != length:
            raise ValueError("HTTP server returned the wrong number of bytes")
        if self._etag is not None and etag is not None and etag != self._etag:
            raise ValueError("HTTP object ETag changed while reading")
        if self._etag is None and etag is not None:
            self._etag = etag
        return body

    def _discover_size(self) -> int:
        request = urllib.request.Request(self.url, method="HEAD", headers=self.headers)
        try:
            with open_url(request, timeout=self.timeout) as response:
                length = response.headers.get("Content-Length")
                etag = response.headers.get("ETag")
                if length is not None:
                    size = int(length)
                    if size < 0:
                        raise ValueError("HTTP object reported a negative size")
                    self._etag = etag
                    return size
        except urllib.error.HTTPError as error:
            if error.code not in (405, 501):
                raise
        # Some object servers do not answer HEAD. A one-byte range still
        # reveals the total through Content-Range.
        response = self._open("GET", {"Range": "bytes=0-0"})
        try:
            content_range = response.headers.get("Content-Range")
            etag = response.headers.get("ETag")
            response.read(1)
        finally:
            response.close()
        match = _CONTENT_RANGE.fullmatch((content_range or "").strip())
        if not match or match.group(3) == "*":
            raise ValueError("HTTP server did not report the object size")
        self._etag = etag
        return int(match.group(3))

    def _if_match(self) -> dict:
        return {"If-Match": self._etag} if self._etag else {}

    def _open(self, method: str, headers: dict):
        request = urllib.request.Request(
            self.url, method=method, headers={**self.headers, **headers}
        )
        try:
            response = open_url(request, timeout=self.timeout)
            if urlsplit(response.geturl()).scheme not in ("http", "https"):
                response.close()
                raise ValueError("HTTP redirect left http(s)")
            return response
        except urllib.error.HTTPError as error:
            if error.code == 416:
                raise ValueError("requested range is not satisfiable") from error
            raise


class RemoteSnapshot:
    """A MYCS4 reader that fetches only the sections and records it needs."""

    def __init__(self, source):
        self.source = source if hasattr(source, "stats") else CountingRangeSource(source)
        self.header = read_header(self.source)
        manifest_bytes = read_section(
            self.source, self.header, SECTION_MANIFEST
        )
        manifest = json.loads(
            manifest_bytes.decode("utf-8"), parse_constant=_reject_constant
        )
        if not isinstance(manifest, dict):
            raise ValueError("MYCS4 manifest is not an object")
        if manifest.get("version") != 4:
            raise ValueError("MYCS4 manifest version is not 4")
        if manifest.get("content_hash") != content_hash(manifest):
            raise ValueError("MYCS4 manifest content hash mismatch")
        self.manifest = manifest
        for field in ("count", "dim", "code_nbytes"):
            value = manifest.get(field)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(
                    "MYCS4 manifest is missing a valid count, dim, or code width"
                )
        self.count = manifest["count"]
        self.dim = manifest["dim"]
        self.code_nbytes = manifest["code_nbytes"]
        if self.count < 0 or self.dim <= 0 or self.code_nbytes <= 0:
            raise ValueError("MYCS4 manifest has invalid count, dim, or code width")
        index_section = self.header.section(SECTION_RECORD_INDEX)
        if index_section.length != (self.count + 1) * 16:
            raise ValueError("MYCS4 record index has the wrong length")
        code_section = self.header.section(SECTION_CODES)
        if code_section.length != self.count * self.code_nbytes:
            raise ValueError("MYCS4 code section has the wrong length")
        self._raw_codes = None
        self._codes = None
        self._vectors = None
        self._codec = None

    @classmethod
    def open(
        cls,
        url: str,
        headers=None,
        timeout: float = 30.0,
        token: str | None = None,
    ) -> "RemoteSnapshot":
        return cls(
            HttpRangeSource(url, headers=headers, timeout=timeout, token=token)
        )

    def _offsets(self, index: int) -> tuple[int, int, int, int]:
        if isinstance(index, bool) or not isinstance(index, int):
            raise TypeError("record index must be an integer")
        if index < 0 or index >= self.count:
            raise IndexError(f"record index {index} is outside 0..{self.count - 1}")
        index_section = self.header.section(SECTION_RECORD_INDEX)
        first = self.source.read(index_section.offset + index * 16, 16)
        second = self.source.read(index_section.offset + (index + 1) * 16, 16)
        if len(first) != 16 or len(second) != 16:
            raise ValueError("truncated MYCS4 record index")
        key_start, payload_start = _unpack_pair(first)
        key_end, payload_end = _unpack_pair(second)
        key_section = self.header.section(SECTION_KEY_BLOB)
        payload_section = self.header.section(SECTION_PAYLOAD_BLOB)
        if (
            key_start > key_end
            or payload_start > payload_end
            or key_end > key_section.length
            or payload_end > payload_section.length
        ):
            raise ValueError("MYCS4 record offsets are outside the blobs")
        return key_start, key_end, payload_start, payload_end

    def key_payload(self, index: int):
        """Read one key and payload without touching the code section."""
        key_start, key_end, payload_start, payload_end = self._offsets(index)
        key_section = self.header.section(SECTION_KEY_BLOB)
        payload_section = self.header.section(SECTION_PAYLOAD_BLOB)
        key_raw = self.source.read(
            key_section.offset + key_start, key_end - key_start
        )
        if len(key_raw) != key_end - key_start:
            raise ValueError("truncated MYCS4 record key")
        key = key_raw.decode("utf-8")
        payload_raw = self.source.read(
            payload_section.offset + payload_start, payload_end - payload_start
        )
        if len(payload_raw) != payload_end - payload_start:
            raise ValueError("truncated MYCS4 record payload")
        payload = json.loads(
            payload_raw.decode("utf-8"), parse_constant=_reject_constant
        ) if payload_raw else None
        return key, payload

    def record(self, index: int, verify: bool = False):
        key, payload = self.key_payload(index)
        code_section = self.header.section(SECTION_CODES)
        code = self.source.read(
            code_section.offset + index * self.code_nbytes, self.code_nbytes
        )
        if len(code) != self.code_nbytes:
            raise ValueError("truncated MYCS4 record code")
        if verify:
            for section_id in (
                SECTION_MANIFEST,
                SECTION_RECORD_INDEX,
                SECTION_KEY_BLOB,
                SECTION_PAYLOAD_BLOB,
                SECTION_CODES,
            ):
                read_section(self.source, self.header, section_id)
        return key, payload, code

    def clear_cache(self) -> None:
        """Drop cached ranges; the next read fetches them again."""
        self._raw_codes = None
        self._codes = None
        self._vectors = None
        self._codec = None

    def _code_bytes(self) -> bytes:
        if self._raw_codes is None:
            self._raw_codes = read_section(self.source, self.header, SECTION_CODES)
        return self._raw_codes

    def codes(self) -> list[bytes]:
        """Read the code section once and split it into fixed-width codes."""
        if self._codes is None:
            raw = self._code_bytes()
            self._codes = [
                raw[index * self.code_nbytes : (index + 1) * self.code_nbytes]
                for index in range(self.count)
            ]
        return self._codes

    def vectors(self) -> np.ndarray:
        """Decode every code once; the caller owns the in-memory array."""
        if self._vectors is None:
            if self._codec is None:
                self._codec = codec_from_metadata(self.manifest)
            self._vectors = np.asarray(
                self._codec.decode_batch(self.codes()), dtype=float
            )
        return self._vectors

    def search(self, vector, k: int = 10, chunk: int = 50000):
        """Search one shard by reading its code section in bounded chunks."""
        query = np.asarray(vector, dtype=float)
        if query.shape != (self.dim,):
            raise ValueError(f"query must have dimension {self.dim}")
        if not np.all(np.isfinite(query)):
            raise ValueError("query contains a non-finite value")
        if isinstance(k, bool) or not isinstance(k, int) or k < 0:
            raise ValueError("k must be a non-negative integer")
        if isinstance(chunk, bool) or not isinstance(chunk, int) or chunk <= 0:
            raise ValueError("chunk must be a positive integer")
        if k == 0 or self.count == 0:
            return []
        if self._codec is None:
            self._codec = codec_from_metadata(self.manifest)
        raw = self._code_bytes()
        query_norm = float(query @ query)
        best = []
        for start in range(0, self.count, chunk):
            stop = min(start + chunk, self.count)
            codes = [
                raw[index * self.code_nbytes : (index + 1) * self.code_nbytes]
                for index in range(start, stop)
            ]
            vectors = np.asarray(self._codec.decode_batch(codes), dtype=float)
            norms = np.einsum("ij,ij->i", vectors, vectors)
            distances = norms + query_norm - 2.0 * (vectors @ query)
            take = min(k, len(distances))
            local = np.argpartition(distances, take - 1)[:take]
            best.extend((float(distances[position]), start + int(position)) for position in local)
            best.sort(key=lambda item: (item[0], item[1]))
            best = best[:k]
        results = []
        for distance, position in best:
            key, payload = self.key_payload(position)
            results.append((key, distance, payload, position))
        return results

    def records(self, verify: bool = False):
        for index in range(self.count):
            yield self.record(index, verify=verify)

    def stats(self) -> dict:
        stats = self.source.stats()
        return {
            **stats.to_dict(),
            "format": "MYCS4",
            "count": self.count,
            "dim": self.dim,
            "codec": self.manifest.get("codec"),
            "file_bytes": self.header.file_length,
        }


def _unpack_pair(raw: bytes) -> tuple[int, int]:
    if len(raw) != 16:
        raise ValueError("truncated MYCS4 record index")
    return struct.unpack("<QQ", raw)
