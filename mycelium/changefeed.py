"""Append-only JSONL change feed for local Mycelium writes.

The feed is opt-in: open a database with ``change_log=True`` (or a path) and
every public put/delete/batch records a sequence-numbered event. Consumers read
with an exclusive ``after`` cursor. This is a local audit/tail feed, not a
replicated log: there is one writer, no compaction, and no remote transport.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import numpy as np


class ChangeFeed:
    def __init__(self, path, *, fsync: bool = True):
        self.path = Path(path)
        self.fsync = fsync
        self._seq = self._last_sequence()

    def append(self, operations) -> list[dict]:
        operations = list(operations)
        if not operations:
            return []
        records = []
        for operation in operations:
            self._seq += 1
            name = operation.get("op")
            if name == "put":
                vector = np.asarray(operation.get("vector"), dtype=float).tolist()
                record = {
                    "seq": self._seq,
                    "created": datetime.now(timezone.utc).isoformat(),
                    "op": "put",
                    "key": operation.get("key"),
                    "vector": vector,
                    "payload": operation.get("payload"),
                }
            elif name == "delete":
                record = {
                    "seq": self._seq,
                    "created": datetime.now(timezone.utc).isoformat(),
                    "op": "delete",
                    "key": operation.get("key"),
                }
            else:
                raise ValueError(f"unknown change operation: {name!r}")
            records.append(record)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            for record in records:
                handle.write(
                    json.dumps(
                        record,
                        sort_keys=True,
                        separators=(",", ":"),
                        allow_nan=False,
                    )
                    + "\n"
                )
            handle.flush()
            if self.fsync:
                os.fsync(handle.fileno())
        return records

    def read(self, after: int = 0, limit: int = 100) -> list[dict]:
        if isinstance(after, bool) or not isinstance(after, int) or after < 0:
            raise ValueError("after must be a non-negative integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be positive")
        if not self.path.exists():
            return []
        records = []
        with self.path.open("r", encoding="utf-8") as handle:
            for number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"change feed line {number} is not JSON: {error.msg}"
                    ) from error
                if record.get("seq", 0) > after:
                    records.append(record)
                    if len(records) >= limit:
                        break
        return records

    def tail(self, limit: int = 100) -> list[dict]:
        return self.read(0, limit=10**9)[-limit:]

    def stats(self) -> dict:
        return {
            "path": str(self.path),
            "last_seq": self._last_sequence(),
            "bytes": self.path.stat().st_size if self.path.exists() else 0,
        }

    def _last_sequence(self) -> int:
        if not self.path.exists():
            return 0
        last = 0
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    last = max(last, int(json.loads(line).get("seq", 0)))
                except (ValueError, TypeError, json.JSONDecodeError) as error:
                    raise ValueError(f"invalid change feed record: {error}") from error
        return last
