"""A durable local colony store for one device.

The relay is the transport and the colony snapshot is the shared truth, but a
device still needs its own record of what it did: the handshake it made, the
shards it claimed, the signed receipts it published, and the head it last read.
Without one, every command re-reads the whole chain, and a device that goes
offline has nothing to show.

One directory per colony::

    <root>/state.json     checkpoint: materialized state + last applied seq
    <root>/journal.jsonl  append-only events, one JSON object per line with a
                          CRC32 trailer
    <root>/lock           writers serialize on an exclusive lock

The journal is the source of truth. ``state.json`` is a checkpoint written every
:data:`CHECKPOINT_EVERY` events and when the journal is compacted; opening a
store loads the checkpoint and replays the journal past it. A torn final line (a
write that died mid-line) is truncated and counted in :attr:`ColonyStore.recovered`;
corruption anywhere else raises :class:`ColonyStoreError`, because a hole in the
middle of a log is not a crash we can interpret.

Readers take no lock: the checkpoint is replaced with ``os.replace`` and a
journal append is a single write under the lock, so a second process reads whole,
CRC-checked lines. A writer replays whatever another process appended before it
appends its own, so concurrent writers do not lose each other's events.

Ordering is by event sequence, never by wall clock. ``at`` is recorded for
display only, because a device's clock can be wrong; claim expiry is read from
the ``expires`` string the colony stored, not computed from local time.
"""

from __future__ import annotations

import json
import os
import time
import zlib
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .colony import empty_colony
from .fsutil import fsync_directory
from .store.locking import DatabaseLockedError, FileLock

SCHEMA = "mycelium-colony-store@1"
EVENT_SCHEMA = "mycelium-colony-store-event@1"
CHECKPOINT_EVERY = 64
COMPACT_BYTES = 1 << 20
LOCK_TIMEOUT_SECONDS = 5.0


class ColonyStoreError(ValueError):
    """A colony store is unreadable or a record cannot be applied."""


def _canonical(value) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _blank() -> dict:
    return {
        "schema": SCHEMA,
        "chain": None,
        "relay": None,
        "device": None,
        "deviceName": None,
        "head": None,
        "handshake": None,
        "devices": {},
        "claims": {},
        "receipts": {},
        "events": 0,
        "staleHeads": 0,
        "updatedAt": None,
    }


def _head(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ColonyStoreError(f"head must be a non-negative integer: {value!r}")
    return value


class ColonyStore:
    """One colony's local record, in a directory a second process can read."""

    def __init__(self, root, *, chain: str | None = None, create: bool = True):
        self.root = Path(root)
        self.chain = chain
        self.recovered = 0
        self._state = _blank()
        self._offset = 0
        self._applied = 0
        self._journal = self.root / "journal.jsonl"
        self._checkpoint = self.root / "state.json"
        self._lock = FileLock(self.root / "lock")
        if create:
            self.root.mkdir(parents=True, exist_ok=True)
        elif not self._journal.exists():
            # A reader must not invent a colony: a wrong path would otherwise
            # answer "no devices, no head" instead of "nothing was recorded here".
            raise ColonyStoreError(f"no colony store at {self.root} (no journal.jsonl)")
        self._load()

    # -- reading ---------------------------------------------------------

    def state(self) -> dict:
        """Return a copy of the materialized state."""
        return json.loads(json.dumps(self._state))

    def summary(self) -> dict:
        state = self._state
        return {
            "chain": state["chain"],
            "relay": state["relay"],
            "device": state["device"],
            "deviceName": state["deviceName"],
            "head": state["head"],
            "events": state["events"],
            "staleHeads": state["staleHeads"],
            "recovered": self.recovered,
            "devices": len(state["devices"]),
            "claims": len(state["claims"]),
            "receipts": len(state["receipts"]),
            "updatedAt": state["updatedAt"],
        }

    def colony(self) -> dict:
        """Return the local record as a colony snapshot ``colony.merge`` accepts."""
        state = self._state
        snapshot = empty_colony()
        snapshot["devices"] = json.loads(json.dumps(state["devices"]))
        snapshot["claims"] = json.loads(json.dumps(state["claims"]))
        snapshot["receipts"] = json.loads(json.dumps(state["receipts"]))
        return snapshot

    def events(self, limit: int | None = None) -> list[dict]:
        records = []
        for record in self._read_journal(0):
            records.append({k: v for k, v in record.items() if k != "crc"})
        return records[-limit:] if limit else records

    # -- writing ---------------------------------------------------------

    def record_handshake(
        self,
        *,
        relay: str | None,
        device: str,
        device_name: str | None,
        head=None,
        devices=None,
    ) -> dict:
        roster = []
        for row in devices or []:
            if isinstance(row, dict) and isinstance(row.get("id"), str):
                roster.append(
                    {
                        "id": row["id"],
                        "name": str(row.get("name") or row["id"]),
                        "lastSeen": row.get("lastSeen"),
                    }
                )
        return self._append(
            "handshake",
            {
                "relay": relay,
                "device": device,
                "deviceName": device_name,
                "head": _head(head),
                "devices": roster,
            },
        )

    def record_claims(self, claims, *, head=None) -> dict:
        rows = []
        for claim in claims or []:
            if (
                not isinstance(claim, dict)
                or not isinstance(claim.get("shard"), str)
                or not claim["shard"]
                or not isinstance(claim.get("device"), str)
                or not claim["device"]
            ):
                raise ColonyStoreError("claim needs a shard and a device")
            rows.append(claim)
        if not rows:
            return {}
        return self._append("claims", {"claims": rows, "head": _head(head)})

    def record_receipts(self, receipts, *, head=None) -> dict:
        rows = []
        for receipt in receipts or []:
            if (
                not isinstance(receipt, dict)
                or not isinstance(receipt.get("receipt_hash"), str)
                or not receipt["receipt_hash"]
            ):
                raise ColonyStoreError("receipt needs a receipt_hash")
            rows.append(receipt)
        if not rows:
            return {}
        return self._append("receipts", {"receipts": rows, "head": _head(head)})

    def record_head(self, head, *, source: str = "read") -> dict:
        value = _head(head)
        if value is None:
            return {}
        return self._append("head", {"head": value, "source": source})

    # -- internals -------------------------------------------------------

    def _load(self) -> None:
        if self._checkpoint.exists():
            self._load_checkpoint()
        size = self._journal.stat().st_size if self._journal.exists() else 0
        self._replay(self._journal.read_bytes() if size else b"")
        if self.recovered and size:
            with self._exclusive():
                self._truncate_journal_locked()

    def _load_checkpoint(self) -> None:
        try:
            document = json.loads(self._checkpoint.read_bytes())
        except (OSError, ValueError) as exc:
            raise ColonyStoreError(f"{self._checkpoint}: {exc}") from None
        if not isinstance(document, dict) or document.get("schema") != SCHEMA:
            raise ColonyStoreError(f"{self._checkpoint}: not a colony store checkpoint")
        state = document.get("state")
        if not isinstance(state, dict) or state.get("schema") != SCHEMA:
            raise ColonyStoreError(f"{self._checkpoint}: checkpoint has no state")
        applied = document.get("applied")
        if isinstance(applied, bool) or not isinstance(applied, int):
            raise ColonyStoreError(f"{self._checkpoint}: checkpoint has no applied seq")
        if self.chain and state.get("chain") not in (None, self.chain):
            raise ColonyStoreError(
                f"{self._checkpoint}: holds chain {state.get('chain')}, not {self.chain}"
            )
        self._state = state
        self._applied = applied

    def _read_journal(self, offset: int) -> list[dict]:
        if not self._journal.exists():
            return []
        raw = self._journal.read_bytes()[offset:]
        records, _ = self._parse(raw)
        return records

    def _parse(self, raw: bytes) -> tuple[list[dict], int]:
        records: list[dict] = []
        offset = 0
        while True:
            newline = raw.find(b"\n", offset)
            if newline < 0:
                break
            line = raw[offset:newline]
            offset = newline + 1
            if not line.strip():
                continue
            records.append(self._verify(line))
        if offset < len(raw):
            # No trailing newline: the writer died mid-line. A line that does
            # end in a newline was written whole, so a bad one still raises.
            self.recovered += 1
        return records, offset

    def _verify(self, line: bytes) -> dict:
        try:
            record = json.loads(line)
        except ValueError:
            raise ColonyStoreError("journal line is not JSON") from None
        if not isinstance(record, dict) or record.get("schema") != EVENT_SCHEMA:
            raise ColonyStoreError("journal line is not a colony store event")
        body = {k: v for k, v in record.items() if k != "crc"}
        expected = f"{zlib.crc32(_canonical(body)) & 0xFFFFFFFF:08x}"
        if record.get("crc") != expected:
            raise ColonyStoreError("journal line failed its CRC check")
        return record

    def _replay(self, raw: bytes, *, base: int = 0) -> None:
        records, offset = self._parse(raw)
        for record in records:
            self._apply(record)
        self._offset = base + offset

    def _apply(self, record: dict) -> None:
        seq = record.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int) or seq <= 0:
            raise ColonyStoreError("journal event has no sequence number")
        if seq <= self._applied:
            return
        if seq != self._applied + 1:
            raise ColonyStoreError(
                f"journal skips from event {self._applied} to {seq}"
            )
        kind = record.get("kind")
        data = record.get("data")
        if not isinstance(data, dict):
            raise ColonyStoreError(f"journal event {seq} has no data")
        chain = record.get("chain")
        if chain is not None and not isinstance(chain, str):
            raise ColonyStoreError(f"journal event {seq} has a non-string chain")
        state = self._state
        if chain:
            if self.chain and chain != self.chain:
                raise ColonyStoreError(
                    f"journal holds chain {chain}, not {self.chain}"
                )
            state["chain"] = chain
        if kind == "handshake":
            state["relay"] = data.get("relay") or state["relay"]
            state["device"] = data.get("device") or state["device"]
            state["deviceName"] = data.get("deviceName") or state["deviceName"]
            roster = data.get("devices") or []
            for row in roster:
                if isinstance(row, dict) and isinstance(row.get("id"), str):
                    state["devices"][row["id"]] = {
                        "id": row["id"],
                        "name": str(row.get("name") or row["id"]),
                        "lastSeen": row.get("lastSeen"),
                    }
            state["handshake"] = {
                "at": record.get("at"),
                "head": data.get("head"),
                "devices": len(roster),
            }
            self._advance(data.get("head"))
        elif kind == "claims":
            for claim in data.get("claims") or []:
                state["claims"][claim["shard"]] = claim
            self._advance(data.get("head"))
        elif kind == "receipts":
            for receipt in data.get("receipts") or []:
                state["receipts"][receipt["receipt_hash"]] = receipt
            self._advance(data.get("head"))
        elif kind == "head":
            self._advance(data.get("head"))
        else:
            raise ColonyStoreError(f"journal event {seq} has unknown kind {kind!r}")
        state["events"] = seq
        state["updatedAt"] = record.get("at")
        self._applied = seq

    def _advance(self, head) -> None:
        value = _head(head)
        if value is None:
            return
        current = self._state["head"]
        if current is not None and value < current:
            self._state["staleHeads"] += 1
            return
        self._state["head"] = value

    @contextmanager
    def _exclusive(self):
        deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
        while True:
            try:
                self._lock.acquire(shared=False)
                break
            except DatabaseLockedError:
                if time.monotonic() >= deadline:
                    raise ColonyStoreError(
                        f"colony store is locked by another process: {self.root}"
                    ) from None
                time.sleep(0.02)
        try:
            yield
        finally:
            self._lock.release()

    def _sync_locked(self) -> None:
        size = self._journal.stat().st_size if self._journal.exists() else 0
        if size <= self._offset:
            return
        with self._journal.open("rb") as handle:
            handle.seek(self._offset)
            raw = handle.read()
        self._replay(raw, base=self._offset)

    def _append(self, kind: str, data: dict) -> dict:
        if self.chain is None:
            raise ColonyStoreError("colony store needs a chain id before it records")
        with self._exclusive():
            self._sync_locked()
            self._state["chain"] = self.chain
            seq = self._applied + 1
            body = {
                "schema": EVENT_SCHEMA,
                "chain": self.chain,
                "seq": seq,
                "at": _now(),
                "kind": kind,
                "data": data,
            }
            crc = f"{zlib.crc32(_canonical(body)) & 0xFFFFFFFF:08x}"
            payload = _canonical({**body, "crc": crc}) + b"\n"
            with self._journal.open("ab") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            self._offset += len(payload)
            self._apply({**body, "crc": crc})
            if seq % CHECKPOINT_EVERY == 0:
                self._checkpoint_locked()
            elif self._offset > COMPACT_BYTES:
                self._checkpoint_locked()
                with self._journal.open("wb") as handle:
                    handle.flush()
                    os.fsync(handle.fileno())
                self._offset = 0
        return {"seq": seq, "kind": kind}

    def _truncate_journal_locked(self) -> None:
        with self._journal.open("r+b") as handle:
            handle.truncate(self._offset)
            handle.flush()
            os.fsync(handle.fileno())
        fsync_directory(self.root)

    def _checkpoint_locked(self) -> None:
        temporary = self.root / "state.json.tmp"
        document = {
            "schema": SCHEMA,
            "applied": self._applied,
            "state": self._state,
        }
        with temporary.open("wb") as handle:
            handle.write(_canonical(document))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self._checkpoint)
        fsync_directory(self.root)

    def close(self) -> None:
        if self._lock.held:
            self._lock.release()

    def __enter__(self) -> "ColonyStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def open_store(root, chain: str) -> ColonyStore:
    """Open the store for ``chain`` under ``root``."""
    if not chain:
        raise ColonyStoreError("colony store needs a chain id")
    return ColonyStore(root, chain=chain)


__all__ = [
    "CHECKPOINT_EVERY",
    "ColonyStore",
    "ColonyStoreError",
    "EVENT_SCHEMA",
    "SCHEMA",
    "open_store",
]
