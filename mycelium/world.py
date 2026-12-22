"""The game/world-state ledger (PRD_GAMES G1-G5): a hash-chained tick log.

An action carrying an ``idem`` key is applied at most once per world: the
ledger records its ``world:<id>:idem:<key>`` pointer in the same frame as the
tick, and a later tick that re-sends the key records the duplicate count and
drops it. One writer per world owns the ledger, so the check-then-commit
window is not shared.

Six nouns live in ``labs/PRD_GAMES.md``. This module implements the ledger
half: ``World`` metadata, ``record_tick`` (one WAL frame per tick), ``verify``
and ``replay``. Actions carry an idempotency key at ``(tick, seq)``; presence
leases and checkpoints are their own tasks.
"""

import hashlib
import json
import time
from pathlib import Path

from .db import MyceliumDB

GENESIS = "0" * 64
SCHEMA = "mycelium.world/1"


class WorldError(RuntimeError):
    def __init__(self, message, tick=None):
        super().__init__(message)
        self.tick = tick


def canonical(value) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def _meta_key(world_id: str) -> str:
    return f"world:{world_id}:meta"


def _tick_key(world_id: str, tick: int) -> str:
    return f"world:{world_id}:tick:{tick:016d}"


def _action_key(world_id: str, tick: int, seq: int) -> str:
    return f"world:{world_id}:action:{tick:016d}:{seq:04d}"


def _idem_key(world_id: str, idem: str) -> str:
    return f"world:{world_id}:idem:{idem}"


def _presence_key(world_id: str, actor: str) -> str:
    return f"world:{world_id}:actor:{actor}:presence"


def _checkpoint_key(world_id: str, tick: int) -> str:
    return f"world:{world_id}:checkpoint:{tick:016d}"


class World:
    def __init__(self, db, meta: dict):
        self.db = db
        self.meta = meta

    @property
    def id(self) -> str:
        return self.meta["id"]

    @property
    def head_tick(self) -> int:
        return int(self.meta.get("head_tick", -1))

    @property
    def head_hash(self) -> str:
        return self.meta.get("head_hash", GENESIS)

    @classmethod
    def create(
        cls, db, world_id, seed, ruleset="default", tick_rate=10, created=None
    ):
        if not isinstance(world_id, str) or not world_id:
            raise WorldError("world id must be a non-empty string")
        if db.try_get(_meta_key(world_id)) is not None:
            raise WorldError(f"world already exists: {world_id}")
        meta = {
            "id": world_id,
            "seed": int(seed),
            "ruleset": str(ruleset),
            "tick_rate": int(tick_rate),
            "created": float(time.time() if created is None else created),
            "schema": SCHEMA,
            "head_tick": -1,
            "head_hash": GENESIS,
        }
        db.put(_meta_key(world_id), None, meta)
        return cls(db, meta)

    @classmethod
    def open(cls, db, world_id):
        record = db.try_get(_meta_key(world_id))
        if record is None:
            raise WorldError(f"world does not exist: {world_id}")
        return cls(db, record[1])

    def tick(self, index):
        record = self.db.try_get(_tick_key(self.id, int(index)))
        return None if record is None else record[1]

    def actions(self, index) -> list:
        record = self.tick(index)
        if record is None:
            raise WorldError(f"tick {index} is missing", index)
        count = int(record.get("actions", 0))
        if not count:
            return []
        page = self.db.scan(
            prefix=f"world:{self.id}:action:{int(index):016d}:", limit=count
        )
        return [item.payload for item in page.items]

    def applied(self, idem):
        record = self.db.try_get(_idem_key(self.id, str(idem)))
        return None if record is None else record[1]

    def record_tick(self, index, state_hash, actions=()):
        index = int(index)
        state_hash = str(state_hash)
        actions = list(actions)
        expected = self.head_tick + 1
        if index != expected:
            existing = self.tick(index)
            if existing is not None:
                if existing["state_hash"] == state_hash:
                    return existing
                raise WorldError(
                    f"tick {index} already recorded with another state hash", index
                )
            raise WorldError(
                f"tick {index} is out of order; expected {expected}", index
            )
        applied = []
        duplicates = 0
        seen = set()
        for action in actions:
            key = action.get("idem")
            if key is None:
                applied.append(action)
                continue
            key = str(key)
            if key in seen or self.db.try_get(_idem_key(self.id, key)) is not None:
                duplicates += 1
                continue
            seen.add(key)
            applied.append(action)
        actions = applied
        actions_digest = digest(actions)
        previous = self.head_hash
        record = {
            "tick": index,
            "state_hash": state_hash,
            "actions": len(actions),
            "duplicates": duplicates,
            "actions_digest": actions_digest,
            "prev_hash": previous,
            "hash": digest(
                {
                    "prev_hash": previous,
                    "tick": index,
                    "state_hash": state_hash,
                    "actions_digest": actions_digest,
                }
            ),
        }
        operations = [
            {
                "op": "put",
                "key": _tick_key(self.id, index),
                "vector": None,
                "payload": record,
            }
        ]
        for seq, action in enumerate(actions):
            operations.append(
                {
                    "op": "put",
                    "key": _action_key(self.id, index, seq),
                    "vector": None,
                    "payload": dict(action),
                }
            )
            if action.get("idem") is not None:
                operations.append(
                    {
                        "op": "put",
                        "key": _idem_key(self.id, str(action["idem"])),
                        "vector": None,
                        "payload": {"tick": index, "seq": seq},
                    }
                )
        meta = dict(self.meta, head_tick=index, head_hash=record["hash"])
        operations.append(
            {
                "op": "put",
                "key": _meta_key(self.id),
                "vector": None,
                "payload": meta,
            }
        )
        self.db.write_batch(operations)
        self.meta = meta
        return record

    def verify(self) -> dict:
        total = self.db.count(prefix=f"world:{self.id}:tick:")
        records = (
            [item.payload for item in self.db.scan(
                prefix=f"world:{self.id}:tick:", limit=total
            ).items]
            if total
            else []
        )
        expected = 0
        previous = GENESIS
        for record in records:
            index = int(record["tick"])
            if index != expected:
                raise WorldError(
                    f"tick gap: expected {expected}, found {index}", expected
                )
            if record["prev_hash"] != previous:
                raise WorldError(
                    f"tick {index} does not chain to its predecessor", index
                )
            body = digest(
                {
                    "prev_hash": record["prev_hash"],
                    "tick": index,
                    "state_hash": record["state_hash"],
                    "actions_digest": record["actions_digest"],
                }
            )
            if body != record["hash"]:
                raise WorldError(f"tick {index} hash does not verify", index)
            previous = record["hash"]
            expected += 1
        if self.head_tick >= 0 and (
            not records or records[-1]["hash"] != self.head_hash
        ):
            raise WorldError("the meta head does not match the last tick", self.head_tick)
        return {"world": self.id, "ticks": len(records), "ok": True}

    def heartbeat(self, actor, lease_until=None, tick=None, now=None, lease_seconds=5.0):
        now = time.time() if now is None else float(now)
        lease_until = (
            now + float(lease_seconds) if lease_until is None else float(lease_until)
        )
        if lease_until <= now:
            raise WorldError(f"lease_until must be in the future: {actor}")
        record = {
            "actor": str(actor),
            "lease_until": lease_until,
            "last_tick": -1 if tick is None else int(tick),
            "updated": now,
        }
        key = _presence_key(self.id, str(actor))
        for _attempt in range(3):
            current = self.db.try_get(key)
            if current is None:
                if self.db.compare_and_set(key, None, record, create=True):
                    return record
            elif self.db.compare_and_set(
                key, None, record, expected_payload=current[1]
            ):
                return record
        raise WorldError(f"presence heartbeat lost the lease race: {actor}")

    def presence(self, now=None) -> dict:
        now = time.time() if now is None else float(now)
        total = self.db.count(prefix=f"world:{self.id}:actor:")
        records = (
            [item.payload for item in self.db.scan(
                prefix=f"world:{self.id}:actor:", limit=total
            ).items]
            if total
            else []
        )
        live = [record for record in records if float(record["lease_until"]) > now]
        expired = [
            record for record in records if float(record["lease_until"]) <= now
        ]
        return {"live": live, "expired": expired}

    def collect_expired(self, now=None) -> int:
        expired = self.presence(now)["expired"]
        for record in expired:
            self.db.delete(_presence_key(self.id, record["actor"]))
        return len(expired)

    def checkpoint(self, path, tick=None, format=None) -> dict:
        """Export a checkpoint; ``format="mycs4"`` writes a range-readable pack."""
        tick = self.head_tick if tick is None else int(tick)
        record = self.tick(tick) if tick >= 0 else None
        if tick >= 0 and record is None:
            raise WorldError(f"tick {tick} is missing", tick)
        try:
            if format is None:
                self.db.export_portable(path)
            else:
                self.db.export_portable(path, format=format)
        except ValueError as error:
            raise WorldError(
                "checkpoint needs a compact store; open the world with compact=True"
            ) from error
        manifest = {
            "tick": tick,
            "hash": record["hash"] if record is not None else GENESIS,
            "path": str(path),
            "created": time.time(),
        }
        self.db.put(_checkpoint_key(self.id, tick), None, manifest)
        return manifest

    @classmethod
    def restore(cls, path, world_id):
        db = MyceliumDB.open_portable(path)
        return cls.open(db, world_id)

    def checkpoints(self) -> list:
        total = self.db.count(prefix=f"world:{self.id}:checkpoint:")
        if not total:
            return []
        page = self.db.scan(prefix=f"world:{self.id}:checkpoint:", limit=total)
        return [item.payload for item in page.items]

    def retain_checkpoints(self, keep=10) -> int:
        manifests = self.checkpoints()
        stale = manifests[:-keep] if keep > 0 else manifests
        for manifest in stale:
            self.db.delete(_checkpoint_key(self.id, int(manifest["tick"])))
            path = Path(str(manifest.get("path", "")))
            if path.is_file():
                path.unlink()
        return len(stale)

    def replay(self, handler, from_tick=0, to_tick=None) -> dict:
        start = int(from_tick)
        end = self.head_tick if to_tick is None else int(to_tick)
        checked = 0
        for index in range(start, end + 1):
            record = self.tick(index)
            if record is None:
                raise WorldError(f"tick {index} is missing", index)
            if handler(index, self.actions(index)) != record["state_hash"]:
                return {
                    "from": start,
                    "to": end,
                    "verified": False,
                    "hashes_checked": checked,
                    "first_divergence": index,
                }
            checked += 1
        return {
            "from": start,
            "to": end,
            "verified": True,
            "hashes_checked": checked,
            "first_divergence": None,
        }


__all__ = ["GENESIS", "SCHEMA", "World", "WorldError", "canonical", "digest"]
