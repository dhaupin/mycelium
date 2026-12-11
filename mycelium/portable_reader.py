"""Read Node portable snapshots plus their ``MYCD3`` delta journals.

Node writes the base as ``MYCS3`` and appends puts/tombstones to a
``<snapshot>.delta`` sidecar. This module decodes the base codec, validates the
delta CRC, and rebuilds the final keys/vectors/codes once.
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from .portable import read_snapshot
from .store import Match
from .store.lane_scope import normalize_visibility
from .store.codecs import codec_from_metadata
from .store.delta import DeltaJournal, DeltaRecord, append_delta, read_delta


class PortableSnapshot:
    """A decoded ``MYCS3`` snapshot plus its applied delta."""

    def __init__(
        self,
        path,
        manifest: dict,
        codes: bytes,
        magic: bytes,
        apply_delta: bool = True,
    ):
        self.path = Path(path)
        self.format = magic.strip().decode("ascii")
        self.manifest = manifest
        self.dim = int(manifest["dim"])
        self.lane = manifest.get("lane")
        self.space = manifest.get("space")
        self.saturation = manifest.get("saturation")
        self.lane_visibility = normalize_visibility(
            manifest.get("lane_visibility", "public")
        )
        self.codec = codec_from_metadata(manifest)
        self.code_nbytes = int(manifest.get("code_nbytes", self.codec.nbytes))
        self._keys = list(manifest["keys"])
        self.payloads = list(manifest.get("payloads") or [])
        self.count = int(manifest["count"])
        if self.count != len(self._keys):
            raise ValueError("portable snapshot count mismatch")
        if len(codes) != self.count * self.code_nbytes:
            raise ValueError("portable snapshot codes length mismatch")
        if len(self.payloads) != self.count:
            self.payloads = [None] * self.count

        self.codes = [
            bytes(codes[index * self.code_nbytes : (index + 1) * self.code_nbytes])
            for index in range(self.count)
        ]
        self.vectors = (
            np.asarray(self.codec.decode_batch(self.codes), dtype=float)
            if self.codes
            else np.empty((0, self.dim), dtype=float)
        )
        self.delta_path = Path(f"{self.path}.delta")
        self.delta_version = None
        self.delta_records = 0
        self.delta_deletes = 0
        self.delta_bytes = 0
        if apply_delta and self.delta_path.exists():
            journal = read_delta(self.delta_path)
            self._apply_delta(journal)
            self.delta_version = journal.version
            self.delta_records = len(journal.records)
            self.delta_deletes = journal.deletes
            self.delta_bytes = journal.nbytes
        self._key_to_id = {key: index for index, key in enumerate(self._keys)}

    def _apply_delta(self, journal: DeltaJournal) -> None:
        last_delete: dict[str, int] = {}
        for index, record in enumerate(journal.records):
            if record.op == 2:
                last_delete[record.key] = index

        keys: list[str] = []
        payloads: list = []
        vectors: list[np.ndarray] = []
        codes: list[bytes] = []

        for index, key in enumerate(self._keys):
            if key in last_delete:
                continue
            keys.append(key)
            payloads.append(self.payloads[index])
            vectors.append(np.asarray(self.vectors[index], dtype=float).copy())
            codes.append(self.codes[index])

        for index, record in enumerate(journal.records):
            if record.op != 1:
                continue
            deleted_at = last_delete.get(record.key)
            if deleted_at is not None and deleted_at > index:
                continue
            if record.vector is None or record.vector.shape != (self.dim,):
                raise ValueError(f"delta vector for {record.key!r} has the wrong dimension")
            code = self.codec.encode(record.vector)
            vectors.append(np.asarray(self.codec.decode(code), dtype=float))
            codes.append(bytes(code))
            keys.append(record.key)
            payloads.append(record.payload or {})

        self._keys = keys
        self.payloads = payloads
        self.codes = codes
        self.vectors = (
            np.asarray(vectors, dtype=float)
            if vectors
            else np.empty((0, self.dim), dtype=float)
        )
        self.count = len(keys)
        self._key_to_id = {key: index for index, key in enumerate(keys)}

    def append(self, items, *, fsync: bool = True) -> dict:
        """Append puts to the Node-style delta journal and apply them."""
        records = []
        for item in items:
            key = item.get("key", item.get("id"))
            if not isinstance(key, str) or not key:
                raise ValueError("every delta put needs a string key")
            vector = np.asarray(item["vector"], dtype=float).reshape(-1)
            if vector.shape != (self.dim,):
                raise ValueError(f"expected a {self.dim}-vector")
            records.append(
                DeltaRecord(op=1, key=key, vector=vector, payload=item.get("payload"))
            )
        if not records:
            return {"appended": 0, "count": self.count}
        journal = append_delta(self.delta_path, records, fsync=fsync)
        self._apply_delta(journal)
        self.delta_version = 3
        self.delta_records += len(records)
        self.delta_bytes = journal.nbytes
        return {"appended": len(records), "count": self.count, "delta_bytes": journal.nbytes}

    def delete_bulk(self, keys, *, fsync: bool = True) -> dict:
        """Append tombstones to the delta journal and apply them."""
        records = []
        for key in keys:
            if not isinstance(key, str) or not key:
                raise ValueError("every delta tombstone needs a string key")
            records.append(DeltaRecord(op=2, key=key, vector=None, payload=None))
        if not records:
            return {"deleted": 0, "count": self.count}
        journal = append_delta(self.delta_path, records, fsync=fsync)
        self._apply_delta(journal)
        self.delta_version = 3
        self.delta_records += len(records)
        self.delta_deletes += len(records)
        self.delta_bytes = journal.nbytes
        return {"deleted": len(records), "count": self.count, "delta_bytes": journal.nbytes}

    def __len__(self) -> int:
        return self.count

    def __contains__(self, key: str) -> bool:
        return key in self._key_to_id

    def keys(self) -> list[str]:
        return list(self._keys)

    def get(self, key: str):
        try:
            index = self._key_to_id[key]
        except KeyError:
            raise KeyError(key) from None
        return self.vectors[index].copy(), self.payloads[index]

    def items(self):
        for key, vector, payload in zip(self._keys, self.vectors, self.payloads):
            yield key, vector.copy(), payload

    def nearest(self, vector, k: int = 10) -> list[Match]:
        if k <= 0:
            raise ValueError("k must be positive")
        if not self.count:
            return []
        query = np.asarray(vector, dtype=float).reshape(-1)
        if query.shape != (self.dim,):
            raise ValueError(f"expected a {self.dim}-vector")
        distances = np.sum((self.vectors - query[None, :]) ** 2, axis=1)
        order = np.argsort(distances, kind="stable")[:k]
        return [
            Match(self._keys[int(index)], float(distances[int(index)]), self.payloads[int(index)])
            for index in order
        ]

    def to_store(self, path=None):
        """Convert to a compact ``MyceliumKV`` (no WAL by default)."""
        from .store import MyceliumKV

        store = MyceliumKV(
            self.dim,
            compact=True,
            compact_codec=self.codec.codec_id,
            lane_visibility=self.lane_visibility,
            path=path,
            log=False,
            auto_flush=False,
            fsync=False,
        )
        store._keys = list(self._keys)
        store._key_to_id = dict(self._key_to_id)
        store._vectors = [vector.copy() for vector in self.vectors]
        store._payloads = list(self.payloads)
        store._codec = self.codec
        if hasattr(self.codec, "base"):
            store.compact_bits = self.codec.base_bits
            store.residual_bits = self.codec.residual_bits
        else:
            store.compact_bits = self.codec.bits
        store._codes = [bytes(code) for code in self.codes]
        store.space = getattr(self, "space", None)
        store._dirty = True
        return store


def load_portable(path, apply_delta: bool = True) -> PortableSnapshot:
    """Load a Node ``MYCS3`` snapshot and apply its delta sidecar."""
    start = time.perf_counter()
    manifest, codes, magic = read_snapshot(path)
    snapshot = PortableSnapshot(path, manifest, codes, magic, apply_delta=apply_delta)
    snapshot.load_ms = round((time.perf_counter() - start) * 1000, 1)
    return snapshot
