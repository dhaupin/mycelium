"""Read portable snapshots plus their ``MYCD3`` delta journals.

The base may be ``MYCS1``-``MYCS4``; Node writes ``MYCS3`` by default, and
writers append puts/tombstones to a ``<snapshot>.delta`` sidecar. This module decodes
the base codec, validates the delta CRC, and rebuilds the final
keys/vectors/codes once.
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
    """A decoded portable snapshot plus its applied delta."""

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
        self.reconstruction = manifest.get("reconstruction")
        self.fit_generation = int(manifest.get("fit_generation") or 0)
        self.fit_sha256 = manifest.get("fit_sha256")
        self.fit_basis = manifest.get("fit_basis", "decoded")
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
        self._base_keys = list(self._keys)
        self._base_payloads = list(self.payloads)
        self._base_vectors = self.vectors.copy()
        self._base_codes = list(self.codes)
        self.delta_path = Path(f"{self.path}.delta")
        self.delta_version = None
        self.delta_records = 0
        self.delta_deletes = 0
        self.delta_bytes = 0
        self.delta_duplicates = 0
        self.delta_duplicate_records = 0
        if apply_delta and self.delta_path.exists():
            journal = read_delta(self.delta_path)
            self._apply_delta(journal)
            self._set_delta_metadata(journal)
        self._key_to_id = {key: index for index, key in enumerate(self._keys)}

    def _set_delta_metadata(self, journal: DeltaJournal) -> None:
        self.delta_version = journal.version
        self.delta_records = len(journal.records)
        self.delta_deletes = journal.deletes
        self.delta_bytes = journal.nbytes
        self.delta_duplicates = journal.duplicates
        self.delta_duplicate_records = journal.duplicate_records

    def _reload_delta(self) -> DeltaJournal:
        journal = read_delta(self.delta_path)
        self._apply_delta(journal)
        self._set_delta_metadata(journal)
        return journal

    def _apply_delta(self, journal: DeltaJournal) -> None:
        state: dict[str, tuple[dict | None, np.ndarray, bytes]] = {}
        order: list[str] = []
        for index, key in enumerate(self._base_keys):
            state[key] = (
                self._base_payloads[index],
                np.asarray(self._base_vectors[index], dtype=float).copy(),
                self._base_codes[index],
            )
            order.append(key)

        for record in journal.records:
            if record.op == 2:
                if record.key in state:
                    del state[record.key]
                    order.remove(record.key)
                continue
            if record.vector is None or record.vector.shape != (self.dim,):
                raise ValueError(
                    f"delta vector for {record.key!r} has the wrong dimension"
                )
            if not np.all(np.isfinite(record.vector)):
                raise ValueError(
                    f"delta vector for {record.key!r} has non-finite values"
                )
            code = bytes(self.codec.encode(record.vector))
            if record.key not in state:
                order.append(record.key)
            state[record.key] = (
                record.payload if record.payload is not None else {},
                np.asarray(self.codec.decode(code), dtype=float),
                code,
            )

        self._keys = order
        self.payloads = [state[key][0] for key in order]
        self.vectors = (
            np.asarray([state[key][1] for key in order], dtype=float)
            if order
            else np.empty((0, self.dim), dtype=float)
        )
        self.codes = [state[key][2] for key in order]
        self.count = len(order)
        self._key_to_id = {key: index for index, key in enumerate(order)}

    def append(self, items, *, fsync: bool = True) -> dict:
        """Append puts to the delta journal and apply them."""
        records = []
        for item in items:
            key = item.get("key", item.get("id"))
            if not isinstance(key, str) or not key:
                raise ValueError("every delta put needs a string key")
            vector = np.asarray(item["vector"], dtype=float).reshape(-1)
            if vector.shape != (self.dim,):
                raise ValueError(f"expected a {self.dim}-vector")
            if not np.all(np.isfinite(vector)):
                raise ValueError("delta vector must contain finite values")
            records.append(
                DeltaRecord(op=1, key=key, vector=vector, payload=item.get("payload"))
            )
        if not records:
            return {"appended": 0, "count": self.count}
        journal = append_delta(self.delta_path, records, fsync=fsync)
        self._reload_delta()
        return {
            "appended": len(records),
            "count": self.count,
            "delta_bytes": journal.nbytes,
        }

    def delete_bulk(self, keys, *, fsync: bool = True) -> dict:
        """Append tombstones to the delta journal and apply them."""
        if isinstance(keys, (str, bytes)):
            raise TypeError("keys must be an iterable of strings")
        records = []
        for key in keys:
            if not isinstance(key, str) or not key:
                raise ValueError("every delta tombstone needs a string key")
            records.append(DeltaRecord(op=2, key=key, vector=None, payload=None))
        if not records:
            return {"deleted": 0, "count": self.count}
        journal = append_delta(self.delta_path, records, fsync=fsync)
        self._reload_delta()
        return {
            "deleted": len(records),
            "count": self.count,
            "delta_bytes": journal.nbytes,
        }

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
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            raise ValueError("k must be a positive integer")
        if not self.count:
            return []
        query = np.asarray(vector, dtype=float).reshape(-1)
        if query.shape != (self.dim,):
            raise ValueError(f"expected a {self.dim}-vector")
        if not np.all(np.isfinite(query)):
            raise ValueError("query vector must contain finite values")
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
        store._vector_basis = ["decoded"] * len(store._vectors)
        store._payloads = list(self.payloads)
        store._codec = self.codec
        if hasattr(self.codec, "base"):
            store.compact_bits = self.codec.base_bits
            store.residual_bits = self.codec.residual_bits
        else:
            store.compact_bits = self.codec.bits
        store._codes = [bytes(code) for code in self.codes]
        store.space = getattr(self, "space", None)
        store.fit_generation = self.fit_generation
        store.fit_sha256 = self.fit_sha256
        store.fit_basis = self.fit_basis
        store.fit_saturation = self.saturation
        store.fit_reconstruction = self.reconstruction
        store.delta_version = self.delta_version
        store.delta_records = self.delta_records
        store.delta_deletes = self.delta_deletes
        store.delta_bytes = self.delta_bytes
        store.delta_duplicates = self.delta_duplicates
        store.delta_duplicate_records = self.delta_duplicate_records
        store._dirty = True
        return store


def load_portable(path, apply_delta: bool = True) -> PortableSnapshot:
    """Load a portable snapshot (``MYCS1``-``MYCS4``) and apply its delta sidecar."""
    start = time.perf_counter()
    manifest, codes, magic = read_snapshot(path)
    snapshot = PortableSnapshot(path, manifest, codes, magic, apply_delta=apply_delta)
    snapshot.load_ms = round((time.perf_counter() - start) * 1000, 1)
    return snapshot
