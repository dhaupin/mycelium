"""Read portable snapshots plus their ``MYCD3`` delta journals.

The base may be ``MYCS1``-``MYCS4``; Node writes ``MYCS3`` by default, and
writers append puts/tombstones to a ``<snapshot>.delta`` sidecar. This module decodes
the base codec, validates the delta CRC, and rebuilds the final
keys/vectors/codes once.
"""

from __future__ import annotations

import json
import struct
import time
from pathlib import Path

import numpy as np

from . import portable4
from .jsonutil import clone_payload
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
        self.payloads = [
            clone_payload(payload)
            for payload in (manifest.get("payloads") or [])
        ]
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
        # Base references stay untouched until a delta is applied; keeping them
        # lazy avoids duplicating the decoded vector matrix on plain loads.
        self._base_keys = None
        self._base_payloads = None
        self._base_vectors = None
        self._base_codes = None
        self.delta_path = Path(f"{self.path}.delta")
        self.delta_version = None
        self.delta_records = 0
        self.delta_deletes = 0
        self.delta_bytes = 0
        self.delta_duplicates = 0
        self.delta_duplicate_records = 0
        self._delta_key_counts: dict[str, int] = {}
        self._delta_size: int | None = 0
        if apply_delta and self.delta_path.exists():
            journal = read_delta(self.delta_path)
            self._apply_delta(journal)
            self._set_delta_metadata(journal)
        elif self.delta_path.exists():
            self._delta_size = None
        self._key_to_id = {key: index for index, key in enumerate(self._keys)}

    def _set_delta_metadata(self, journal: DeltaJournal) -> None:
        self.delta_version = journal.version
        self.delta_records = len(journal.records)
        self.delta_deletes = journal.deletes
        self.delta_bytes = journal.nbytes
        self.delta_duplicates = journal.duplicates
        self.delta_duplicate_records = journal.duplicate_records
        counts: dict[str, int] = {}
        for record in journal.records:
            counts[record.key] = counts.get(record.key, 0) + 1
        self._delta_key_counts = counts
        self._delta_size = journal.nbytes

    def _reload_delta(self) -> DeltaJournal:
        journal = read_delta(self.delta_path)
        self._apply_delta(journal)
        self._set_delta_metadata(journal)
        return journal

    def _restore_base(self) -> None:
        if self._base_keys is None:
            return
        self._keys = list(self._base_keys)
        self.payloads = list(self._base_payloads)
        self.vectors = self._base_vectors
        self.codes = list(self._base_codes)
        self.count = len(self._keys)
        self._key_to_id = {key: index for index, key in enumerate(self._keys)}

    def _ensure_delta_current(self) -> None:
        """Reload the journal only when another writer changed it on disk."""
        exists = self.delta_path.exists()
        size = self.delta_path.stat().st_size if exists else 0
        if self._delta_size == size:
            return
        if size == 0:
            self._restore_base()
            self.delta_version = None
            self.delta_records = 0
            self.delta_deletes = 0
            self.delta_bytes = 0
            self.delta_duplicates = 0
            self.delta_duplicate_records = 0
            self._delta_key_counts = {}
            self._delta_size = 0
            return
        self._reload_delta()

    def _apply_new_records(self, records) -> None:
        """Apply one appended batch over the current state, not from base."""
        self._capture_base()
        deletes = {record.key for record in records if record.op == 2}
        if deletes:
            keep = [
                index
                for index, key in enumerate(self._keys)
                if key not in deletes
            ]
            keys = [self._keys[index] for index in keep]
            payloads = [self.payloads[index] for index in keep]
            vectors = [self.vectors[index] for index in keep]
            codes = [self.codes[index] for index in keep]
            index = {key: position for position, key in enumerate(keys)}
        else:
            keys = list(self._keys)
            payloads = list(self.payloads)
            vectors = [self.vectors[index] for index in range(len(self._keys))]
            codes = list(self.codes)
            index = dict(self._key_to_id)
        for record in records:
            if record.op == 2:
                continue
            if record.vector is None or record.vector.shape != (self.dim,):
                raise ValueError(
                    f"delta vector for {record.key!r} has the wrong dimension"
                )
            # Match a reload: the journal stores float32 values, so encode the
            # same rounded vector that read_delta would return.
            source_vector = np.asarray(record.vector, dtype="<f4").astype(float)
            if not np.isfinite(source_vector).all():
                raise ValueError(
                    f"delta vector for {record.key!r} has non-finite values"
                )
            code = bytes(self.codec.encode(source_vector))
            vector = np.asarray(self.codec.decode(code), dtype=float)
            payload = clone_payload(
                record.payload if record.payload is not None else {}
            )
            position = index.get(record.key)
            if position is None:
                index[record.key] = len(keys)
                keys.append(record.key)
                payloads.append(payload)
                vectors.append(vector)
                codes.append(code)
            else:
                payloads[position] = payload
                vectors[position] = vector
                codes[position] = code
        self._keys = keys
        self.payloads = payloads
        self.codes = codes
        self.vectors = (
            np.asarray(vectors, dtype=float)
            if keys
            else np.empty((0, self.dim), dtype=float)
        )
        self.count = len(keys)
        self._key_to_id = index

    def _update_delta_metadata(self, records, journal: DeltaJournal) -> None:
        counts = self._delta_key_counts
        for record in records:
            total = counts.get(record.key, 0) + 1
            counts[record.key] = total
            if total == 2:
                self.delta_duplicates += 1
            if total >= 2:
                self.delta_duplicate_records += 1
        self.delta_version = journal.version
        self.delta_records += len(records)
        self.delta_deletes += sum(1 for record in records if record.op == 2)
        self.delta_bytes = journal.nbytes
        self._delta_size = journal.nbytes

    def _capture_base(self) -> None:
        if self._base_keys is not None:
            return
        self._base_keys = self._keys
        self._base_payloads = self.payloads
        self._base_vectors = self.vectors
        self._base_codes = self.codes

    def _apply_delta(self, journal: DeltaJournal) -> None:
        self._capture_base()
        # Dict insertion order matches the old list order: updates keep their
        # position, deletes remove the key, and new puts append at the end.
        state: dict[str, tuple[object, np.ndarray, bytes]] = {
            key: (
                self._base_payloads[index],
                self._base_vectors[index],
                self._base_codes[index],
            )
            for index, key in enumerate(self._base_keys)
        }

        for record in journal.records:
            if record.op == 2:
                state.pop(record.key, None)
                continue
            if record.vector is None or record.vector.shape != (self.dim,):
                raise ValueError(
                    f"delta vector for {record.key!r} has the wrong dimension"
                )
            if not np.isfinite(record.vector).all():
                raise ValueError(
                    f"delta vector for {record.key!r} has non-finite values"
                )
            code = bytes(self.codec.encode(record.vector))
            state[record.key] = (
                clone_payload(
                    record.payload if record.payload is not None else {}
                ),
                np.asarray(self.codec.decode(code), dtype=float),
                code,
            )

        order = list(state)
        self._keys = order
        self.payloads = [item[0] for item in state.values()]
        self.vectors = (
            np.asarray([item[1] for item in state.values()], dtype=float)
            if order
            else np.empty((0, self.dim), dtype=float)
        )
        self.codes = [item[2] for item in state.values()]
        self.count = len(order)
        self._key_to_id = {key: index for index, key in enumerate(order)}

    def append(self, items, *, fsync: bool = True) -> dict:
        """Append puts to the delta journal and apply them."""
        records = []
        for item in items:
            key = item.get("key", item.get("id"))
            if not isinstance(key, str) or not key:
                raise ValueError("every delta put needs a string key")
            vector = np.asarray(item["vector"], dtype=float).reshape(-1).copy()
            if vector.shape != (self.dim,):
                raise ValueError(f"expected a {self.dim}-vector")
            if not np.all(np.isfinite(vector)):
                raise ValueError("delta vector must contain finite values")
            payload = clone_payload(
                item.get("payload"), f"payload for {key!r}"
            )
            records.append(
                DeltaRecord(op=1, key=key, vector=vector, payload=payload)
            )
        if not records:
            return {"appended": 0, "count": self.count}
        self._ensure_delta_current()
        journal = append_delta(self.delta_path, records, fsync=fsync)
        self._apply_new_records(records)
        self._update_delta_metadata(records, journal)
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
        self._ensure_delta_current()
        journal = append_delta(self.delta_path, records, fsync=fsync)
        self._apply_new_records(records)
        self._update_delta_metadata(records, journal)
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
        return self.vectors[index].copy(), clone_payload(
            self.payloads[index]
        )

    def items(self):
        for key, vector, payload in zip(self._keys, self.vectors, self.payloads):
            yield key, vector.copy(), clone_payload(payload)

    def nearest(self, vector, k: int = 10) -> list[Match]:
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            raise ValueError("k must be a positive integer")
        if not self.count:
            return []
        query = np.asarray(vector, dtype=float).reshape(-1)
        if query.shape != (self.dim,):
            raise ValueError(f"expected a {self.dim}-vector")
        if not np.isfinite(query).all():
            raise ValueError("query vector must contain finite values")
        distances = np.sum((self.vectors - query[None, :]) ** 2, axis=1)
        order = sorted(
            range(self.count),
            key=lambda index: (float(distances[index]), self._keys[index]),
        )[:k]
        return [
            Match(
                self._keys[int(index)],
                float(distances[int(index)]),
                clone_payload(self.payloads[int(index)]),
            )
            for index in order
        ]

    def to_store(self, path=None, **overrides):
        """Convert to a compact ``MyceliumKV`` (no WAL by default).

        ``index`` and index keyword options can be supplied so a portable
        shard rebuilds its configured search index from decoded rows.
        """
        from .store import MyceliumKV
        from .store.kv import INDEX_KWARG_NAMES

        unknown = sorted(set(overrides) - {"index"} - INDEX_KWARG_NAMES)
        if unknown:
            raise TypeError(
                "unsupported portable store options: " + ", ".join(unknown)
            )
        index = overrides.pop("index", "flat")
        store = MyceliumKV(
            self.dim,
            index=index,
            compact=True,
            compact_codec=self.codec.codec_id,
            lane_visibility=self.lane_visibility,
            path=path,
            log=False,
            auto_flush=False,
            fsync=False,
            **overrides,
        )
        store._keys = list(self._keys)
        store._key_to_id = dict(self._key_to_id)
        store._vectors = [vector.copy() for vector in self.vectors]
        store._vector_basis = ["decoded"] * len(store._vectors)
        store._payloads = [clone_payload(payload) for payload in self.payloads]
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


def _reject_json_constant(value: str):
    raise ValueError(f"MYCS4 JSON has a non-finite number: {value}")


class _MappedPayloadList(list):
    def __init__(self, snapshot):
        self._snapshot = snapshot

    def __len__(self) -> int:
        return self._snapshot.count

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [
                self._snapshot._payload_at(position)
                for position in range(*index.indices(len(self)))
            ]
        return self._snapshot._payload_at(index)

    def __iter__(self):
        snapshot = self._snapshot
        for index in range(snapshot.count):
            yield snapshot._payload_at(index)

    def __eq__(self, other):
        if isinstance(other, (_MappedPayloadList, list)):
            return len(self) == len(other) and all(
                left == right for left, right in zip(self, other)
            )
        return NotImplemented

    def copy(self):
        return list(self)

    def __repr__(self) -> str:
        return f"<mapped payloads len={len(self)}>"


class _MappedCodeList(list):
    def __init__(self, snapshot):
        self._snapshot = snapshot

    def __len__(self) -> int:
        return self._snapshot.count

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [
                self._snapshot._code_at(position)
                for position in range(*index.indices(len(self)))
            ]
        return self._snapshot._code_at(index)

    def __iter__(self):
        snapshot = self._snapshot
        for index in range(snapshot.count):
            yield snapshot._code_at(index)

    def __eq__(self, other):
        if isinstance(other, (_MappedCodeList, list)):
            return len(self) == len(other) and all(
                left == right for left, right in zip(self, other)
            )
        return NotImplemented

    def copy(self):
        return list(self)

    def __repr__(self) -> str:
        return f"<mapped codes len={len(self)}>"


class MappedPortableSnapshot(PortableSnapshot):
    """A local ``MYCS4`` snapshot backed by a read-only mmap.

    Open validates the header, manifest, section CRCs, record ranges, keys,
    and payload JSON without retaining payloads, codes, or decoded vectors.
    Record reads decode one row or a bounded chunk; ``vectors`` and mutations
    materialize the eager state on demand.
    """

    _BATCH_CHUNK = 8192

    def __init__(
        self,
        path,
        manifest: dict,
        header,
        keys,
        source,
        magic: bytes,
        apply_delta: bool = True,
    ):
        self.path = Path(path)
        self.format = magic.strip().decode("ascii")
        self._source = source
        self._header = header
        self._lazy = True
        self._closed = False
        self._payloads_eager = None
        self._codes_eager = None
        self._vectors_eager = None
        self._vectors_cache = None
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
        self._keys = list(keys)
        self.count = int(manifest["count"])
        if self.count != len(self._keys):
            raise ValueError("portable snapshot count mismatch")
        self._payloads_view = _MappedPayloadList(self)
        self._codes_view = _MappedCodeList(self)
        self.manifest = {
            **manifest,
            "keys": self._keys,
            "payloads": self._payloads_view,
        }
        self._record_index = header.section(portable4.SECTION_RECORD_INDEX)
        self._key_blob = header.section(portable4.SECTION_KEY_BLOB)
        self._payload_blob = header.section(portable4.SECTION_PAYLOAD_BLOB)
        self._code_section = header.section(portable4.SECTION_CODES)
        self._base_keys = None
        self._base_payloads = None
        self._base_vectors = None
        self._base_codes = None
        self.delta_path = Path(f"{self.path}.delta")
        self.delta_version = None
        self.delta_records = 0
        self.delta_deletes = 0
        self.delta_bytes = 0
        self.delta_duplicates = 0
        self.delta_duplicate_records = 0
        self._delta_key_counts: dict[str, int] = {}
        self._delta_size: int | None = 0
        if apply_delta and self.delta_path.exists():
            journal = read_delta(self.delta_path)
            self._apply_delta(journal)
            self._set_delta_metadata(journal)
        elif self.delta_path.exists():
            self._delta_size = None
        self._key_to_id = {
            key: index for index, key in enumerate(self._keys)
        }

    @property
    def payloads(self):
        if self._lazy:
            return self._payloads_view
        return self._payloads_eager

    @payloads.setter
    def payloads(self, value) -> None:
        self._payloads_eager = value

    @property
    def codes(self):
        if self._lazy:
            return self._codes_view
        return self._codes_eager

    @codes.setter
    def codes(self, value) -> None:
        self._codes_eager = value

    @property
    def vectors(self):
        if not self._lazy:
            return self._vectors_eager
        if self._vectors_cache is None:
            if self.count:
                self._vectors_cache = np.asarray(
                    self.codec.decode_batch(self._codes_view), dtype=float
                )
            else:
                self._vectors_cache = np.empty((0, self.dim), dtype=float)
        return self._vectors_cache

    @vectors.setter
    def vectors(self, value) -> None:
        self._vectors_eager = value
        self._vectors_cache = value if isinstance(value, np.ndarray) else None

    def _source_or_raise(self):
        if self._source is None:
            raise ValueError("portable snapshot is closed")
        return self._source

    def _normalize_index(self, index) -> int:
        if isinstance(index, bool) or not isinstance(index, (int, np.integer)):
            raise TypeError("record index must be an integer")
        index = int(index)
        if index < 0:
            index += self.count
        if index < 0 or index >= self.count:
            raise IndexError("record index is out of range")
        return index

    def _record_offsets(self, index: int):
        index = self._normalize_index(index)
        source = self._source_or_raise()
        raw = source.read(self._record_index.offset + index * 16, 32)
        if len(raw) != 32:
            raise ValueError("truncated MYCS4 record index")
        key_start, payload_start, key_end, payload_end = struct.unpack(
            "<QQQQ", raw
        )
        if (
            key_start > key_end
            or key_end > self._key_blob.length
            or payload_start > payload_end
            or payload_end > self._payload_blob.length
        ):
            raise ValueError("MYCS4 record offsets are outside the blobs")
        return key_start, key_end, payload_start, payload_end

    def _code_at(self, index: int) -> bytes:
        index = self._normalize_index(index)
        if not self._lazy:
            return self._codes_eager[index]
        source = self._source_or_raise()
        raw = source.read(
            self._code_section.offset + index * self.code_nbytes,
            self.code_nbytes,
        )
        if len(raw) != self.code_nbytes:
            raise ValueError("truncated MYCS4 record code")
        return raw

    def _payload_at(self, index: int):
        index = self._normalize_index(index)
        if not self._lazy:
            return self._payloads_eager[index]
        _, _, payload_start, payload_end = self._record_offsets(index)
        source = self._source_or_raise()
        raw = source.read(
            self._payload_blob.offset + payload_start,
            payload_end - payload_start,
        )
        if len(raw) != payload_end - payload_start:
            raise ValueError("truncated MYCS4 record payload")
        if not raw:
            return None
        try:
            return json.loads(
                raw.decode("utf-8"), parse_constant=_reject_json_constant
            )
        except RecursionError:
            raise ValueError("MYCS4 payload JSON is nested too deeply") from None

    def _read_codes(self, start: int, stop: int) -> list[bytes]:
        count = stop - start
        if count <= 0:
            return []
        source = self._source_or_raise()
        length = count * self.code_nbytes
        raw = source.read(
            self._code_section.offset + start * self.code_nbytes, length
        )
        if len(raw) != length:
            raise ValueError("truncated MYCS4 codes")
        return [
            raw[offset * self.code_nbytes : (offset + 1) * self.code_nbytes]
            for offset in range(count)
        ]

    def _vector_at(self, index: int) -> np.ndarray:
        index = self._normalize_index(index)
        if not self._lazy:
            return np.asarray(self._vectors_eager[index], dtype=float)
        code = self._code_at(index)
        return np.asarray(self.codec.decode(code), dtype=float)

    def _set_eager(self, keys, payloads, codes, vectors) -> None:
        self._keys = keys
        self.count = len(keys)
        self._payloads_eager = payloads
        self._codes_eager = codes
        self._vectors_eager = vectors
        self._vectors_cache = vectors
        self._key_to_id = {key: index for index, key in enumerate(keys)}
        self._lazy = False
        source = self._source
        self._source = None
        if source is not None:
            source.close()

    def _materialize_state(self) -> None:
        if not self._lazy:
            return
        keys = list(self._keys)
        payloads = [self._payload_at(index) for index in range(self.count)]
        codes = [self._code_at(index) for index in range(self.count)]
        vectors = (
            np.asarray(self.codec.decode_batch(codes), dtype=float)
            if codes
            else np.empty((0, self.dim), dtype=float)
        )
        self._set_eager(keys, payloads, codes, vectors)

    def _capture_base(self) -> None:
        if self._base_keys is not None:
            return
        if self._lazy:
            self._materialize_state()
        super()._capture_base()

    def get(self, key: str):
        try:
            index = self._key_to_id[key]
        except KeyError:
            raise KeyError(key) from None
        if not self._lazy:
            return super().get(key)
        vector = self._vector_at(index)
        return vector.copy(), clone_payload(self._payload_at(index))

    def items(self):
        if not self._lazy:
            yield from super().items()
            return
        for start in range(0, self.count, self._BATCH_CHUNK):
            stop = min(start + self._BATCH_CHUNK, self.count)
            codes = self._read_codes(start, stop)
            vectors = np.asarray(
                self.codec.decode_batch(codes), dtype=float
            )
            for offset, vector in enumerate(vectors):
                index = start + offset
                yield (
                    self._keys[index],
                    vector.copy(),
                    clone_payload(self._payload_at(index)),
                )

    def nearest(self, vector, k: int = 10) -> list[Match]:
        if not self._lazy:
            return super().nearest(vector, k=k)
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            raise ValueError("k must be a positive integer")
        if not self.count:
            return []
        query = np.asarray(vector, dtype=float).reshape(-1)
        if query.shape != (self.dim,):
            raise ValueError(f"expected a {self.dim}-vector")
        if not np.isfinite(query).all():
            raise ValueError("query vector must contain finite values")
        distances = np.empty(self.count, dtype=float)
        for start in range(0, self.count, self._BATCH_CHUNK):
            stop = min(start + self._BATCH_CHUNK, self.count)
            codes = self._read_codes(start, stop)
            vectors = np.asarray(
                self.codec.decode_batch(codes), dtype=float
            )
            distances[start:stop] = np.sum(
                (vectors - query[None, :]) ** 2, axis=1
            )
        order = sorted(
            range(self.count),
            key=lambda index: (float(distances[index]), self._keys[index]),
        )[:k]
        return [
            Match(
                self._keys[index],
                float(distances[index]),
                clone_payload(self._payload_at(index)),
            )
            for index in order
        ]

    def close(self) -> None:
        source = self._source
        self._source = None
        self._closed = True
        if source is not None:
            source.close()

    def __enter__(self) -> "MappedPortableSnapshot":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


def load_portable(path, apply_delta: bool = True) -> PortableSnapshot:
    """Load a portable snapshot (``MYCS1``-``MYCS4``) and apply its delta sidecar."""
    start = time.perf_counter()
    source = None
    try:
        source = portable4.MMapRangeSource(path)
    except OSError:
        source = None
    if source is not None and source.size() >= len(portable4.MAGIC):
        try:
            if source.read(0, len(portable4.MAGIC)) == portable4.MAGIC:
                manifest, header, keys = portable4.inspect_snapshot(source)
                snapshot = MappedPortableSnapshot(
                    path,
                    manifest,
                    header,
                    keys,
                    source,
                    portable4.MAGIC,
                    apply_delta=apply_delta,
                )
                source = None
                snapshot.load_ms = round(
                    (time.perf_counter() - start) * 1000, 1
                )
                return snapshot
        finally:
            if source is not None:
                source.close()
    manifest, codes, magic = read_snapshot(path)
    snapshot = PortableSnapshot(path, manifest, codes, magic, apply_delta=apply_delta)
    snapshot.load_ms = round((time.perf_counter() - start) * 1000, 1)
    return snapshot
