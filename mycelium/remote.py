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
import re
import struct
import urllib.error
import urllib.request
from dataclasses import dataclass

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

_CONTENT_RANGE = re.compile(r"bytes\s+(\d+)-(\d+)/(\d+|\*)")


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
    def __init__(self, url: str, headers=None, timeout: float = 30.0):
        if not isinstance(url, str) or not url:
            raise ValueError("url must be a non-empty string")
        self.url = url
        self.headers = {"Accept-Encoding": "identity", **dict(headers or {})}
        self.timeout = float(timeout)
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
            body = response.read()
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
            raise ValueError("HTTP server returned a short range")
        if self._etag is not None and etag is not None and etag != self._etag:
            raise ValueError("HTTP object ETag changed while reading")
        if self._etag is None and etag is not None:
            self._etag = etag
        return body

    def _discover_size(self) -> int:
        request = urllib.request.Request(self.url, method="HEAD", headers=self.headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                length = response.headers.get("Content-Length")
                etag = response.headers.get("ETag")
                if length is not None:
                    self._etag = etag
                    return int(length)
        except urllib.error.HTTPError as error:
            if error.code not in (405, 501):
                raise
        # Some object servers do not answer HEAD. A one-byte range still
        # reveals the total through Content-Range.
        response = self._open("GET", {"Range": "bytes=0-0"})
        try:
            content_range = response.headers.get("Content-Range")
            etag = response.headers.get("ETag")
            response.read()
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
            return urllib.request.urlopen(request, timeout=self.timeout)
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
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        if manifest.get("version") != 4:
            raise ValueError("MYCS4 manifest version is not 4")
        if manifest.get("content_hash") != content_hash(manifest):
            raise ValueError("MYCS4 manifest content hash mismatch")
        self.manifest = manifest
        self.count = int(manifest["count"])
        self.dim = int(manifest["dim"])
        self.code_nbytes = int(manifest["code_nbytes"])

    @classmethod
    def open(cls, url: str, headers=None, timeout: float = 30.0) -> "RemoteSnapshot":
        return cls(HttpRangeSource(url, headers=headers, timeout=timeout))

    def record(self, index: int, verify: bool = False):
        if index < 0 or index >= self.count:
            raise IndexError(f"record index {index} is outside 0..{self.count - 1}")
        index_section = self.header.section(SECTION_RECORD_INDEX)
        first = self.source.read(index_section.offset + index * 16, 16)
        second = self.source.read(index_section.offset + (index + 1) * 16, 16)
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
        key = self.source.read(
            key_section.offset + key_start, key_end - key_start
        ).decode("utf-8")
        payload_raw = self.source.read(
            payload_section.offset + payload_start, payload_end - payload_start
        )
        payload = json.loads(payload_raw.decode("utf-8")) if payload_raw else None
        code_section = self.header.section(SECTION_CODES)
        code = self.source.read(
            code_section.offset + index * self.code_nbytes, self.code_nbytes
        )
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
