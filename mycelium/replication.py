"""Incremental replication between two Mycelium databases.

Replication compares two open databases by key, vector, and payload, then
applies the difference in bounded ``write_batch`` frames. It is a one-way sync:
the source is read-only during the operation and the target receives writes.
The target may be a local ``MyceliumDB`` or an ``HttpReplicationTarget`` backed
by the JSON HTTP API. There is no conflict resolution or vector clock.

This is useful for copying a snapshot forward, refreshing a read replica, or
seeding a second database without exporting and importing the whole file.
"""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import numpy as np

from .http_util import open_url
from .jsonutil import json_equal


def _reject_constant(value: str):
    raise ValueError(f"replication response has a non-finite number: {value}")


@dataclass(frozen=True)
class ReplicationDiff:
    to_write: tuple
    to_delete: tuple
    same: int
    source_count: int
    target_count: int

    def to_dict(self) -> dict:
        return {
            "to_write": len(self.to_write),
            "to_delete": len(self.to_delete),
            "same": self.same,
            "source_count": self.source_count,
            "target_count": self.target_count,
        }


MAX_RESPONSE_BYTES = 64 * 1024 * 1024


class ReplicationError(RuntimeError):
    """A replication failed; ``resume_after`` is the last committed key."""

    def __init__(
        self,
        message,
        *,
        resume_after=None,
        applied_writes=0,
        applied_deletes=0,
        status=None,
    ):
        super().__init__(message)
        self.resume_after = resume_after
        self.applied_writes = applied_writes
        self.applied_deletes = applied_deletes
        self.status = status


class ReplicationConflict(ReplicationError):
    """The target changed under a guarded replication."""


def compare(source, target) -> ReplicationDiff:
    """Return the writes and deletes needed to make ``target`` match ``source``."""
    if source.dim != target.dim:
        raise ValueError(f"dimension mismatch: {source.dim} vs {target.dim}")
    source_space = getattr(source, "space", None)
    target_space = getattr(target, "space", None)
    if source_space and target_space and source_space != target_space:
        raise ValueError(f"space mismatch: {source_space} vs {target_space}")
    source_records = _iter_records(source)
    target_records = _iter_records(target)
    source_item = next(source_records, None)
    target_item = next(target_records, None)
    to_write = []
    to_delete = []
    same = 0
    source_count = 0
    target_count = 0
    while source_item is not None or target_item is not None:
        if target_item is None or (
            source_item is not None and source_item[0] < target_item[0]
        ):
            key, vector, payload = source_item
            to_write.append((key, vector, payload))
            source_count += 1
            source_item = next(source_records, None)
        elif source_item is None or target_item[0] < source_item[0]:
            to_delete.append(target_item[0])
            target_count += 1
            target_item = next(target_records, None)
        else:
            key, vector, payload = source_item
            target_vector, target_payload = target_item[1:]
            source_count += 1
            target_count += 1
            if _vector_equal(vector, target_vector) and json_equal(
                payload, target_payload
            ):
                same += 1
            else:
                to_write.append((key, vector, payload))
            source_item = next(source_records, None)
            target_item = next(target_records, None)
    return ReplicationDiff(
        to_write=tuple(to_write),
        to_delete=tuple(to_delete),
        same=same,
        source_count=source_count,
        target_count=target_count,
    )


def replicate(
    source,
    target,
    *,
    delete_missing: bool = True,
    batch_size: int = 500,
    dry_run: bool = False,
    start_after: str | None = None,
    expected_count: int | None = None,
    expected_fit_sha256: str | None = None,
) -> dict:
    """Apply a one-way source-to-target replication.

    ``delete_missing`` controls whether target-only keys are removed. Without
    it, the target keeps extra records and only receives source changes.

    ``start_after`` resumes from an exclusive key cursor; operations are
    applied in key order so a failed batch can be retried from
    ``ReplicationError.resume_after``. ``expected_count`` and
    ``expected_fit_sha256`` are optional optimistic guards: they abort before
    writing when the target changed since the caller read its stats.
    """
    if isinstance(batch_size, bool) or not isinstance(batch_size, int):
        raise TypeError("batch_size must be an integer")
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    if start_after is not None and not isinstance(start_after, str):
        raise TypeError("start_after must be a string")
    if source is target:
        raise ValueError("source and target must be different databases")
    if (
        getattr(source, "path", None)
        and getattr(target, "path", None)
        and Path(source.path).resolve() == Path(target.path).resolve()
    ):
        raise ValueError("source and target paths must differ")
    if getattr(target, "readonly", False):
        raise ValueError("target is read-only")
    diff = compare(source, target)
    stats = _target_stats(target)
    if expected_count is not None:
        if stats is None:
            raise ValueError("expected_count needs a target that reports stats")
        if stats.get("count") != expected_count:
            raise ReplicationConflict(
                "target count changed: expected "
                f"{expected_count}, found {stats.get('count')}"
            )
    if expected_fit_sha256 is not None:
        if stats is None:
            raise ValueError("expected_fit_sha256 needs a target that reports stats")
        if stats.get("fit_sha256") != expected_fit_sha256:
            raise ReplicationConflict(
                "target fit changed: expected "
                f"{expected_fit_sha256}, found {stats.get('fit_sha256')}"
            )
    operations = [
        {
            "op": "put",
            "key": key,
            "vector": _vector_values(vector),
            "payload": payload,
        }
        for key, vector, payload in diff.to_write
    ]
    if delete_missing:
        operations.extend({"op": "delete", "key": key} for key in diff.to_delete)
    operations.sort(key=lambda operation: operation["key"])
    if start_after is not None:
        operations = [
            operation for operation in operations if operation["key"] > start_after
        ]
    if dry_run:
        return {
            **diff.to_dict(),
            "applied_writes": 0,
            "applied_deletes": 0,
            "batches": 0,
            "dry_run": True,
            "start_after": start_after,
            "next_after": None,
        }
    applied_writes = 0
    applied_deletes = 0
    batches = 0
    last_key = start_after
    try:
        for start in range(0, len(operations), batch_size):
            batch = operations[start : start + batch_size]
            target.write_batch(batch)
            batches += 1
            applied_writes += sum(1 for op in batch if op["op"] == "put")
            applied_deletes += sum(1 for op in batch if op["op"] == "delete")
            last_key = batch[-1]["key"]
    except Exception as error:
        raise ReplicationError(
            f"replication interrupted after key {last_key!r}: {error}",
            resume_after=last_key,
            applied_writes=applied_writes,
            applied_deletes=applied_deletes,
            status=getattr(error, "status", None),
        ) from error
    if delete_missing and start_after is None:
        final = _target_stats(target)
        if final is not None and final.get("count") != diff.source_count:
            raise ReplicationConflict(
                f"target count {final.get('count')} != source "
                f"{diff.source_count}; concurrent writer?"
            )
    return {
        **diff.to_dict(),
        "applied_writes": applied_writes,
        "applied_deletes": applied_deletes,
        "batches": batches,
        "dry_run": False,
        "start_after": start_after,
        "next_after": last_key,
    }


class HttpReplicationTarget:
    """A replication target backed by the JSON HTTP API.

    The target reads its records once with ``vectors=1``, compares them
    in memory, and applies bounded batches through the atomic transaction
    endpoint. It needs a ``write`` or ``admin`` API key.
    """

    def __init__(
        self,
        base_url: str,
        *,
        collection: str = "documents",
        token: str | None = None,
        timeout: float = 30.0,
        page_size: int = 1000,
    ):
        if not isinstance(base_url, str) or not base_url.startswith(
            ("http://", "https://")
        ):
            raise ValueError("base_url must start with http:// or https://")
        if not isinstance(collection, str) or not collection:
            raise ValueError("collection must be a non-empty string")
        try:
            timeout_value = float(timeout)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("timeout must be a positive number") from error
        if not math.isfinite(timeout_value) or timeout_value <= 0:
            raise ValueError("timeout must be a positive number")
        if (
            isinstance(page_size, bool)
            or not isinstance(page_size, int)
            or page_size <= 0
            or page_size > 1000
        ):
            raise ValueError("page_size must be an integer between 1 and 1000")
        self.base_url = base_url.rstrip("/")
        self.collection = collection
        self.token = token
        self.timeout = timeout_value
        self.page_size = page_size
        self._records = None

    def _request(self, method: str, path: str, body=None):
        data = (
            None
            if body is None
            else json.dumps(body, separators=(",", ":"), allow_nan=False).encode(
                "utf-8"
            )
        )
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            method=method,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        try:
            with open_url(request, timeout=self.timeout) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise ReplicationError(
                        f"{method} {path} response exceeds {MAX_RESPONSE_BYTES} bytes"
                    )
                try:
                    payload = (
                        json.loads(raw, parse_constant=_reject_constant)
                        if raw
                        else None
                    )
                except ValueError as error:
                    raise ReplicationError(
                        f"{method} {path} returned invalid JSON: {error}"
                    ) from error
                return response.status, payload
        except urllib.error.HTTPError as error:
            raw = error.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ReplicationError(
                    f"{method} {path} error response exceeds {MAX_RESPONSE_BYTES} bytes",
                    status=error.code,
                ) from error
            try:
                payload = json.loads(raw, parse_constant=_reject_constant)
            except Exception:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            detail = payload.get("error")
            message = (
                detail.get("message") if isinstance(detail, dict) else None
            ) or raw.decode("utf-8", "replace")
            raise ReplicationError(
                f"{method} {path} failed ({error.code}): {message}",
                status=error.code,
            ) from error
        except urllib.error.URLError as error:
            raise ReplicationError(
                f"{method} {path} failed: {error.reason}"
            ) from error

    @staticmethod
    def _object_body(body, label: str) -> dict:
        if body is not None and not isinstance(body, dict):
            raise ReplicationError(f"HTTP target returned a non-object {label}")
        return body or {}

    def health(self) -> dict:
        _, body = self._request("GET", "/health")
        return self._object_body(body, "health response")

    def stats(self) -> dict:
        collection = quote(self.collection, safe="")
        _, body = self._request("GET", f"/v1/collections/{collection}/stats")
        return self._object_body(body, "stats response")

    @property
    def dim(self) -> int:
        return int(self.stats()["dim"])

    @property
    def space(self):
        return self.stats().get("space")

    @property
    def readonly(self) -> bool:
        return bool(self.health().get("readonly"))

    def iter_records(self):
        """Yield ``(key, vector, payload)`` pages in ascending key order."""
        after = None
        seen_cursors: set[str] = set()
        collection = quote(self.collection, safe="")
        yielded = 0
        while True:
            path = (
                f"/v1/collections/{collection}/records"
                f"?limit={self.page_size}&vectors=1"
            )
            if after is not None:
                path += f"&after={quote(after, safe='')}"
            _, body = self._request("GET", path)
            if not isinstance(body, dict):
                raise ReplicationError("HTTP target returned a non-object records page")
            items = body.get("records", [])
            if not isinstance(items, list):
                raise ReplicationError("HTTP target returned a non-list records page")
            before = yielded
            for item in items:
                if not isinstance(item, dict) or not isinstance(item.get("key"), str):
                    raise ReplicationError("HTTP target returned a record without a key")
                yielded += 1
                yield item["key"], item.get("vector"), item.get("payload")
            has_more = body.get("has_more", False)
            if not isinstance(has_more, bool):
                raise ReplicationError("HTTP target returned a non-boolean has_more")
            if not has_more:
                break
            next_after = body.get("next_after")
            if not isinstance(next_after, str) or not next_after:
                raise ReplicationError(
                    "HTTP target reported has_more without a usable next_after cursor"
                )
            if next_after in seen_cursors:
                raise ReplicationError(
                    "HTTP target returned a repeated pagination cursor"
                )
            if yielded == before:
                raise ReplicationError(
                    "HTTP target reported has_more without returning new records"
                )
            seen_cursors.add(next_after)
            after = next_after

    def records(self) -> dict:
        if self._records is not None:
            return self._records
        self._records = {
            key: (vector, payload)
            for key, vector, payload in self.iter_records()
        }
        return self._records

    def keys(self):
        return list(self.records())

    def get(self, key):
        try:
            return self.records()[key]
        except KeyError:
            raise KeyError(key) from None

    def write_batch(self, operations):
        operations = list(operations)
        if len(operations) > 1000:
            raise ValueError("HTTP target accepts at most 1000 operations per batch")
        if not operations:
            return {"written": 0, "deleted": 0, "count": self.stats().get("count")}
        collection = quote(self.collection, safe="")
        self._records = None
        _, body = self._request(
            "POST",
            f"/v1/collections/{collection}/transaction",
            {"operations": operations},
        )
        return self._object_body(body, "transaction response")

    def close(self):
        return None


def _target_stats(target):
    stats = getattr(target, "stats", None)
    if not callable(stats):
        return None
    try:
        return stats()
    except Exception:
        return None


_REPLICATION_PAGE = 1000


def _iter_records(db):
    """Yield ``(key, vector, payload)`` in key order, one page at a time."""
    iter_records = getattr(db, "iter_records", None)
    if callable(iter_records):
        yield from iter_records()
        return
    scan = getattr(db, "scan", None)
    if callable(scan):

        def _page(**kwargs):
            try:
                return scan(include_vectors=True, **kwargs)
            except TypeError:
                try:
                    return scan(**kwargs)
                except TypeError:
                    fallback = {
                        key: value
                        for key, value in kwargs.items()
                        if key == "after"
                    }
                    return scan(limit=max(1, len(db)), **fallback)

        page = _page(limit=_REPLICATION_PAGE)
        while True:
            for item in page.items:
                vector = getattr(item, "vector", None)
                if vector is None:
                    vector, _ = db.get(item.key)
                yield item.key, vector, item.payload
            if not getattr(page, "has_more", False):
                break
            next_after = getattr(page, "next_after", None)
            if next_after is None:
                break
            page = _page(limit=_REPLICATION_PAGE, after=next_after)
        return
    records = getattr(db, "records", None)
    if callable(records):
        items = records()
        for key in sorted(items):
            vector, payload = items[key]
            yield key, vector, payload
        return
    for key in sorted(db.keys()):
        vector, payload = db.get(key)
        yield key, vector, payload


def _vector_values(vector) -> list:
    if isinstance(vector, np.ndarray):
        return vector.tolist()
    return [float(value) for value in vector]


def _vector_equal(left, right) -> bool:
    if left is None or right is None:
        return left is None and right is None
    if len(left) != len(right):
        return False
    try:
        return bool(
            np.array_equal(
                np.asarray(left, dtype=float), np.asarray(right, dtype=float)
            )
        )
    except (TypeError, ValueError):
        return all(float(a) == float(b) for a, b in zip(left, right))
