"""Incremental local replication between two Mycelium databases.

Replication compares two open databases by key, vector, and payload, then
applies the difference in bounded ``write_batch`` frames. It is a one-way sync:
the source is read-only during the operation and the target receives writes.
There is no conflict resolution, vector-clock, or remote transport here.

This is useful for copying a snapshot forward, refreshing a read replica, or
seeding a second database without exporting and importing the whole file.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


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


def compare(source, target) -> ReplicationDiff:
    """Return the writes and deletes needed to make ``target`` match ``source``."""
    if source.dim != target.dim:
        raise ValueError(f"dimension mismatch: {source.dim} vs {target.dim}")
    source_records = _records(source)
    target_keys = set(target.keys())
    to_write = []
    same = 0
    for key in sorted(source_records):
        vector, payload = source_records[key]
        if key not in target_keys:
            to_write.append((key, vector, payload))
            continue
        target_vector, target_payload = target.get(key)
        if _vector_equal(vector, target_vector) and payload == target_payload:
            same += 1
        else:
            to_write.append((key, vector, payload))
    to_delete = tuple(sorted(target_keys - set(source_records)))
    return ReplicationDiff(
        to_write=tuple(to_write),
        to_delete=to_delete,
        same=same,
        source_count=len(source_records),
        target_count=len(target_keys),
    )


def replicate(
    source,
    target,
    *,
    delete_missing: bool = True,
    batch_size: int = 500,
    dry_run: bool = False,
) -> dict:
    """Apply a one-way source-to-target replication.

    ``delete_missing`` controls whether target-only keys are removed. Without
    it, the target keeps extra records and only receives source changes.
    """
    if isinstance(batch_size, bool) or not isinstance(batch_size, int):
        raise TypeError("batch_size must be an integer")
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    if source is target:
        raise ValueError("source and target must be different databases")
    if (
        getattr(source, "path", None)
        and getattr(target, "path", None)
        and Path(source.path).resolve() == Path(target.path).resolve()
    ):
        raise ValueError("source and target paths must differ")
    diff = compare(source, target)
    operations = [
        {"op": "put", "key": key, "vector": vector, "payload": payload}
        for key, vector, payload in diff.to_write
    ]
    if delete_missing:
        operations.extend({"op": "delete", "key": key} for key in diff.to_delete)
    if not dry_run:
        for start in range(0, len(operations), batch_size):
            target.write_batch(operations[start : start + batch_size])
    return {
        **diff.to_dict(),
        "applied_writes": 0 if dry_run else len(diff.to_write),
        "applied_deletes": 0 if dry_run else (len(diff.to_delete) if delete_missing else 0),
        "batches": 0 if dry_run else (len(operations) + batch_size - 1) // batch_size,
        "dry_run": dry_run,
    }


def _records(db) -> dict:
    page = db.scan(limit=max(1, len(db)), include_vectors=True)
    return {
        item.key: (item.vector, item.payload)
        for item in page.items
    }


def _vector_equal(left, right) -> bool:
    if left is None or right is None:
        return left is None and right is None
    if len(left) != len(right):
        return False
    return all(float(a) == float(b) for a, b in zip(left, right))
