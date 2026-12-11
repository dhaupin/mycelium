"""A small persistent key-value store with nearest-neighbor lookup.

Keys are strings. Each entry holds a vector and an optional JSON-serializable
payload. The store keeps exact vectors for reranking and builds an ANN index on
demand. Deletes and updates mark the index stale; the next search rebuilds it.

Snapshots are a single compressed ``.npz`` file containing the vectors and a
JSON manifest (keys, payloads, index configuration).
"""

from __future__ import annotations

import base64
import json
import os
import zipfile
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np

from . import l2
from .d4_index import D4Index, D4PQIndex
from .e8_index import E8IVFPQIndex, E8PQIndex
from .ivf import D4IVFPQIndex
from .lane_scope import normalize_visibility
from .codecs import make_codec
from .wal import append_records, read_records
from ..jsonutil import validate_payload
from ..payload_index import PayloadIndex, candidate_keys, is_plannable

SNAPSHOT_VERSION = 1


@contextmanager
def _open_snapshot(source: Path):
    """Open a snapshot, turning archive failures into a ValueError.

    NumPy reports a truncated archive as EOFError, BadZipFile, or a bare
    ValueError from its pickle probe; callers should see one error type with
    the path attached. Validation errors raised by the body pass through.
    """
    try:
        archive = np.load(source, allow_pickle=False)
    except (OSError, EOFError, ValueError, zipfile.BadZipFile) as error:
        raise ValueError(f"cannot read snapshot {source}: {error}") from error
    try:
        with archive as data:
            yield data
    except (
        OSError,
        EOFError,
        KeyError,
        json.JSONDecodeError,
        zipfile.BadZipFile,
    ) as error:
        raise ValueError(f"cannot read snapshot {source}: {error}") from error


class Match(NamedTuple):
    key: str
    distance: float
    payload: Any


class FlatIndex:
    """Exact brute-force index. Always correct; used as the baseline."""

    def __init__(self, dim: int):
        self.dim = dim
        self._kind = "flat"
        self._vectors: list[np.ndarray] = []
        self._payloads: list = []
        self._matrix: np.ndarray | None = None

    def __len__(self) -> int:
        return len(self._vectors)

    def add(self, vectors, payloads=None) -> "FlatIndex":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"FlatIndex expects an (N, {self.dim}) array")
        if payloads is None:
            payloads = [None] * len(array)
        if len(payloads) != len(array):
            raise ValueError("payloads must match the number of vectors")
        self._vectors.extend(np.asarray(vector, dtype=float) for vector in array)
        self._payloads.extend(payloads)
        self._matrix = None
        return self

    def search(self, query, k: int = 1):
        if not self._vectors:
            return [], []
        if self._matrix is None:
            self._matrix = np.asarray(self._vectors)
        return l2.nearest(self._matrix, query, k)

    def payload(self, index: int):
        return self._payloads[index]

    def state_dict(self) -> dict | None:
        return {"type": self._kind} if self._vectors else None

    def load_state(self, meta, arrays, vectors, payloads) -> "FlatIndex":
        self.add(np.asarray(vectors), list(payloads))
        return self


class MyceliumKV:
    """Persistent key-value store with vector search.

    ``index`` is one of ``flat``, ``d4``, ``d4pq``, ``e8pq``, ``ivf``, or
    ``e8ivf``. Extra keyword arguments go to the index constructor.
    """

    def __init__(
        self,
        dim: int,
        index: str = "flat",
        path=None,
        metric: str = "l2",
        auto_flush: bool = True,
        log: bool = True,
        fsync: bool = True,
        log_path=None,
        compact: bool = False,
        compact_codec: str | None = None,
        compact_bits: int = 6,
        residual_bits: int = 5,
        lane_visibility: str = "public",
        wal_limit_bytes: int | None = None,
        space: str | None = None,
        **index_kwargs,
    ):
        if dim <= 0:
            raise ValueError("dim must be positive")
        if metric != "l2":
            raise ValueError("only squared L2 distance is supported")
        if space is not None and (not isinstance(space, str) or not space):
            raise ValueError("space must be a non-empty string or None")
        self.dim = dim
        # An opaque name for the vector space (model + corpus), never parsed by
        # the store. It travels in the snapshot so two spaces cannot be merged
        # by accident.
        self.space = space
        if compact and compact_codec is None:
            compact_codec = (
                "packed-d4"
                if dim % 4 == 0 and dim % 8 != 0
                else "packed-residual-e8"
            )
        if compact:
            try:
                make_codec(compact_codec, dim, compact_bits, residual_bits)
            except ValueError as error:
                if (
                    compact_codec != "packed-residual-e8"
                    or dim % 8 == 0
                    or "multiple of 8" not in str(error)
                ):
                    raise
                hint = "packed-d4" if dim % 4 == 0 else "scalar-int8"
                raise ValueError(
                    f"dim {dim} is not a multiple of 8 for packed-residual-e8; "
                    f"pass compact_codec={hint!r}"
                ) from error
        self.index_name = index
        self.metric = metric
        self.compact = compact
        self.compact_codec = compact_codec or "packed-residual-e8"
        self.compact_bits = compact_bits
        self.residual_bits = residual_bits
        self.lane_visibility = normalize_visibility(lane_visibility)
        self.wal_limit_bytes = wal_limit_bytes
        self.index_kwargs = dict(index_kwargs)
        self.path = Path(path) if path is not None else None
        self.auto_flush = auto_flush
        # A compact flush re-encodes every vector, so auto-flush would be
        # quadratic in the number of puts.
        if compact and auto_flush and self.path is not None:
            self.auto_flush = False
        self.log_enabled = log
        self.fsync = fsync
        self._log_path_explicit = log_path is not None
        if not log:
            self.log_path = None
        elif log_path is not None:
            self.log_path = Path(log_path)
        elif self.path is not None:
            self.log_path = self.path.parent / (self.path.name + ".wal")
        else:
            self.log_path = None
        self._keys: list[str] = []
        self._key_to_id: dict[str, int] = {}
        self._vectors: list[np.ndarray] = []
        self._payloads: list = []
        self._codec: object | None = None
        self._codes: list[bytes | None] | None = [] if compact else None
        self._index = self._make_index()
        self._dirty = False
        self._payload_index: PayloadIndex | None = None
        self.wal_repair: dict | None = None

    def _make_index(self):
        if self.index_name == "flat":
            return FlatIndex(self.dim)
        if self.index_name == "d4":
            if self.dim != 4:
                raise ValueError("the d4 index requires dim=4")
            return D4Index(**self.index_kwargs)
        if self.index_name == "d4pq":
            return D4PQIndex(self.dim, **self.index_kwargs)
        if self.index_name == "e8pq":
            return E8PQIndex(self.dim, **self.index_kwargs)
        if self.index_name == "ivf":
            return D4IVFPQIndex(self.dim, **self.index_kwargs)
        if self.index_name == "e8ivf":
            return E8IVFPQIndex(self.dim, **self.index_kwargs)
        raise ValueError(
            "index must be one of flat, d4, d4pq, e8pq, ivf, e8ivf"
        )

    def _vector(self, vector) -> np.ndarray:
        array = np.asarray(vector, dtype=float).reshape(-1)
        if array.shape != (self.dim,):
            raise ValueError(f"expected a {self.dim}-vector")
        if not np.all(np.isfinite(array)):
            raise ValueError("vector must contain finite values")
        return array

    def _ensure_index(self) -> None:
        if not self._dirty:
            return
        self._index = self._make_index()
        if self._vectors:
            self._index.add(np.asarray(self._vectors), list(self._keys))
        self._dirty = False

    def _maybe_flush(self) -> None:
        if self.auto_flush and self.path is not None:
            self.flush()
            return
        if (
            self.wal_limit_bytes is not None
            and self.path is not None
            and self.log_path is not None
            and self.log_path.exists()
            and self.log_path.stat().st_size >= self.wal_limit_bytes
        ):
            self.flush()

    def build_index(self) -> "MyceliumKV":
        self._ensure_index()
        return self

    def _append_records(self, records) -> None:
        if self.log_path is None:
            return
        append_records(self.log_path, records, fsync=self.fsync)

    def _append_log(self, record: dict) -> None:
        self._append_records([record])

    def _replay_log(self, repair: bool = True) -> int:
        """Replay the WAL and record any repair on ``wal_repair``.

        Returns the number of applied records. ``wal_repair`` is ``None`` for a
        clean log or when ``repair`` is off, otherwise the truncation report
        from :func:`mycelium.store.wal.read_records`.
        """
        self.wal_repair = None
        if self.log_path is None or not self.log_path.exists():
            return 0
        report: dict = {}
        applied = 0
        for record in read_records(self.log_path, repair=repair, report=report):
            operation = record.get("op")
            if operation == "put":
                self._put_array(
                    record["key"],
                    self._vector(record["vector"]),
                    record.get("payload"),
                    flush=False,
                )
            elif operation == "put_many":
                for item in record.get("items", []):
                    self._put_array(
                        item["key"],
                        self._vector(item["vector"]),
                        item.get("payload"),
                        flush=False,
                    )
            elif operation == "put_code":
                if self._codec is None:
                    raise ValueError("compact WAL record without a codec")
                code = base64.b64decode(record["code"])
                self._put_array(
                    record["key"],
                    self._codec.decode(code),
                    record.get("payload"),
                    flush=False,
                    code=code,
                )
            elif operation == "put_many_code":
                if self._codec is None:
                    raise ValueError("compact WAL record without a codec")
                for item in record.get("items", []):
                    code = base64.b64decode(item["code"])
                    self._put_array(
                        item["key"],
                        self._codec.decode(code),
                        item.get("payload"),
                        flush=False,
                        code=code,
                    )
            elif operation == "delete":
                if record["key"] in self._key_to_id:
                    self._delete(record["key"], flush=False)
            elif operation == "delete_many":
                for key in record.get("keys", []):
                    if key in self._key_to_id:
                        self._delete(key, flush=False)
            elif operation == "batch":
                for item in record.get("items", []):
                    item_operation = item.get("op")
                    if item_operation == "put":
                        self._put_array(
                            item["key"],
                            self._vector(item["vector"]),
                            item.get("payload"),
                            flush=False,
                        )
                    elif item_operation == "put_code":
                        if self._codec is None:
                            raise ValueError("compact WAL record without a codec")
                        code = base64.b64decode(item["code"])
                        self._put_array(
                            item["key"],
                            self._codec.decode(code),
                            item.get("payload"),
                            flush=False,
                            code=code,
                        )
                    elif item_operation == "delete":
                        if item["key"] in self._key_to_id:
                            self._delete(item["key"], flush=False)
                    else:
                        raise ValueError(
                            f"unknown batch WAL operation: {item_operation}"
                        )
            applied += 1
        if report:
            self.wal_repair = report
        if applied:
            self._dirty = True
        return applied

    def put(self, key: str, vector, payload=None) -> "MyceliumKV":
        if not isinstance(key, str):
            raise TypeError("keys must be strings")
        payload = validate_payload(payload, f"payload for {key!r}")
        array = self._vector(vector)
        code = None
        if self.compact and self._codec is not None:
            code = self._codec.encode(array)
            self._append_log(
                {
                    "op": "put_code",
                    "key": key,
                    "code": base64.b64encode(code).decode("ascii"),
                    "payload": payload,
                }
            )
        else:
            self._append_log(
                {
                    "op": "put",
                    "key": key,
                    "vector": [float(value) for value in array],
                    "payload": payload,
                }
            )
        return self._put_array(key, array, payload, code=code)

    def _put_array(self, key, array, payload=None, flush: bool = True, code=None):
        payload = validate_payload(payload, f"payload for {key!r}")
        self._payload_index = None
        if key in self._key_to_id:
            index = self._key_to_id[key]
            self._vectors[index] = array
            self._payloads[index] = payload
            if self.compact and self._codes is not None:
                self._codes[index] = code
            self._dirty = True
        else:
            self._key_to_id[key] = len(self._keys)
            self._keys.append(key)
            self._vectors.append(array)
            self._payloads.append(payload)
            if self.compact and self._codes is not None:
                self._codes.append(code)
            if not self._dirty:
                self._index.add(array[None, :], [key])
        if flush:
            self._maybe_flush()
        return self

    def put_many(self, keys, vectors, payloads=None) -> "MyceliumKV":
        key_list = list(keys)
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        if len(key_list) != len(array):
            raise ValueError("keys must match the number of vectors")
        if any(not isinstance(key, str) for key in key_list):
            raise TypeError("keys must be strings")
        if payloads is None:
            payloads = [None] * len(array)
        if len(payloads) != len(array):
            raise ValueError("payloads must match the number of vectors")
        payloads = [
            validate_payload(payload, f"payload for {key!r}")
            for key, payload in zip(key_list, payloads)
        ]
        prepared = [
            (key, self._vector(vector), payload)
            for key, vector, payload in zip(key_list, array, payloads)
        ]
        codes = None
        if self.compact and self._codec is not None:
            codes = self._codec.encode_batch([vector for _, vector, _ in prepared])
            self._append_log(
                {
                    "op": "put_many_code",
                    "items": [
                        {
                            "key": key,
                            "code": base64.b64encode(code).decode("ascii"),
                            "payload": payload,
                        }
                        for (key, _, payload), code in zip(prepared, codes)
                    ],
                }
            )
        else:
            self._append_log(
                {
                    "op": "put_many",
                    "items": [
                        {
                            "key": key,
                            "vector": [float(value) for value in vector],
                            "payload": payload,
                        }
                        for key, vector, payload in prepared
                    ],
                }
            )
        # A batch may add or replace many vectors, so rebuild rather than
        # feeding single vectors into an index that may need a fit.
        self._dirty = True
        for position, (key, vector, payload) in enumerate(prepared):
            self._put_array(
                key,
                vector,
                payload,
                flush=False,
                code=codes[position] if codes is not None else None,
            )
        self._maybe_flush()
        return self

    def write_batch(self, operations) -> dict:
        """Apply puts and deletes as one WAL frame and one in-memory commit."""
        if isinstance(operations, (str, bytes, Mapping)):
            raise TypeError("operations must be an iterable of mappings")
        prepared = []
        for position, operation in enumerate(operations):
            if not isinstance(operation, Mapping):
                raise TypeError(f"operation {position} must be a mapping")
            name = operation.get("op")
            if name == "put":
                key = operation.get("key")
                if not isinstance(key, str):
                    raise TypeError(f"operation {position} key must be a string")
                array = self._vector(operation.get("vector"))
                payload = validate_payload(
                    operation.get("payload"), f"payload for {key!r}"
                )
                code = None
                if self.compact and self._codec is not None:
                    code = self._codec.encode(array)
                prepared.append(
                    {
                        "op": "put",
                        "key": key,
                        "vector": array,
                        "payload": payload,
                        "code": code,
                    }
                )
            elif name == "delete":
                key = operation.get("key")
                if not isinstance(key, str):
                    raise TypeError(f"operation {position} key must be a string")
                prepared.append({"op": "delete", "key": key})
            else:
                raise ValueError(f"operation {position} has unknown op: {name!r}")
        if not prepared:
            return {"written": 0, "deleted": 0, "count": len(self)}

        items = []
        for item in prepared:
            if item["op"] == "put":
                if item["code"] is not None:
                    items.append(
                        {
                            "op": "put_code",
                            "key": item["key"],
                            "code": base64.b64encode(item["code"]).decode("ascii"),
                            "payload": item["payload"],
                        }
                    )
                else:
                    items.append(
                        {
                            "op": "put",
                            "key": item["key"],
                            "vector": [float(value) for value in item["vector"]],
                            "payload": item["payload"],
                        }
                    )
            else:
                items.append({"op": "delete", "key": item["key"]})
        self._append_log({"op": "batch", "items": items})

        written = 0
        deleted = 0
        for item in prepared:
            if item["op"] == "put":
                self._put_array(
                    item["key"],
                    item["vector"],
                    item["payload"],
                    flush=False,
                    code=item["code"],
                )
                written += 1
            elif item["key"] in self._key_to_id:
                self._delete(item["key"], flush=False)
                deleted += 1
        self._maybe_flush()
        return {"written": written, "deleted": deleted, "count": len(self)}

    def get(self, key: str):
        try:
            index = self._key_to_id[key]
        except KeyError:
            raise KeyError(key) from None
        return self._vectors[index].copy(), self._payloads[index]

    def delete(self, key: str) -> "MyceliumKV":
        if key not in self._key_to_id:
            raise KeyError(key)
        self._append_log({"op": "delete", "key": key})
        return self._delete(key)

    def delete_many(self, keys) -> int:
        key_list = list(dict.fromkeys(keys))
        if any(not isinstance(key, str) for key in key_list):
            raise TypeError("keys must be strings")
        existing = [key for key in key_list if key in self._key_to_id]
        if not existing:
            return 0
        self._append_log({"op": "delete_many", "keys": existing})
        for key in existing:
            self._delete(key, flush=False)
        self._maybe_flush()
        return len(existing)

    def _delete(self, key: str, flush: bool = True) -> "MyceliumKV":
        self._payload_index = None
        try:
            index = self._key_to_id.pop(key)
        except KeyError:
            raise KeyError(key) from None
        del self._keys[index]
        del self._vectors[index]
        del self._payloads[index]
        if self.compact and self._codes is not None:
            del self._codes[index]
        self._key_to_id = {item: position for position, item in enumerate(self._keys)}
        self._dirty = True
        if flush:
            self._maybe_flush()
        return self

    def payload_candidates(self, where):
        """Return an index candidate set, or ``None`` when a scan is needed."""
        if not is_plannable(where):
            return None
        if self._payload_index is None:
            self._payload_index = PayloadIndex(self._keys, self._payloads)
        return candidate_keys(where, self._payload_index)

    def payload_index_stats(self) -> dict:
        if self._payload_index is None:
            return {"built": False}
        return {"built": True, **self._payload_index.stats()}

    def nearest(self, vector, k: int = 10, keys=None, **search_kwargs) -> list[Match]:
        if k <= 0:
            raise ValueError("k must be positive")
        if not self._keys:
            return []
        query = self._vector(vector)
        if keys is not None:
            ids = sorted(
                {self._key_to_id[key] for key in keys if key in self._key_to_id}
            )
            if not ids:
                return []
            matrix = np.asarray([self._vectors[index] for index in ids])
            positions, distances = l2.nearest(matrix, query, k)
            return [
                Match(
                    self._keys[ids[int(position)]],
                    float(distance),
                    self._payloads[ids[int(position)]],
                )
                for position, distance in zip(positions, distances)
            ]
        self._ensure_index()
        ids, distances = self._index.search(query, k=k, **search_kwargs)
        return [
            Match(self._keys[int(i)], float(d), self._payloads[int(i)])
            for i, d in zip(ids, distances)
        ]

    def __len__(self) -> int:
        return len(self._keys)

    def __contains__(self, key: str) -> bool:
        return key in self._key_to_id

    def keys(self) -> list[str]:
        return list(self._keys)

    def items(self):
        for key, vector, payload in zip(self._keys, self._vectors, self._payloads):
            yield key, vector.copy(), payload

    def iter_payloads(self):
        yield from zip(self._keys, self._payloads)

    def flush(self, path=None) -> Path:
        target = Path(path) if path is not None else self.path
        if target is None:
            raise ValueError("no path configured; call save(path) or set path=")
        for key, payload in zip(self._keys, self._payloads):
            validate_payload(payload, f"payload for {key!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        meta = {
            "version": SNAPSHOT_VERSION,
            "dim": self.dim,
            "space": self.space,
            "metric": self.metric,
            "index": self.index_name,
            "index_kwargs": self.index_kwargs,
            "count": len(self._keys),
            "keys": self._keys,
            "payloads": self._payloads,
            "lane_visibility": self.lane_visibility,
            "updated": datetime.now(timezone.utc).isoformat(),
        }
        arrays: dict = {}
        if self.compact:
            codec = self._codec
            if codec is None:
                codec = make_codec(
                    self.compact_codec,
                    self.dim,
                    self.compact_bits,
                    self.residual_bits,
                )
                if self._vectors:
                    codec.fit(np.asarray(self._vectors))
                    self._codec = codec
            if self._vectors:
                if self._codes is None or len(self._codes) != len(self._vectors):
                    self._codes = [None] * len(self._vectors)
                missing = [
                    index for index, code in enumerate(self._codes) if code is None
                ]
                if missing:
                    fresh = codec.encode_batch([self._vectors[index] for index in missing])
                    for index, code in zip(missing, fresh):
                        self._codes[index] = code
                encoded = [bytes(code) for code in self._codes]
                arrays["codes"] = np.frombuffer(
                    b"".join(encoded), dtype=np.uint8
                ).reshape(len(encoded), codec.nbytes)
                if hasattr(codec, "fit_arrays"):
                    center, scale = codec.fit_arrays()
                elif hasattr(codec, "base"):
                    center = codec.base.center
                    scale = codec.base.scale
                else:
                    center = codec.center
                    scale = codec.scale
                arrays["compact_center"] = np.asarray(center, dtype=np.float32)
                arrays["compact_scale"] = np.asarray(scale, dtype=np.float32)
            else:
                self._codes = []
                arrays["codes"] = np.empty((0, codec.nbytes), dtype=np.uint8)
            meta["compact"] = {
                "codec": codec.codec_id,
                "base_bits": self.compact_bits,
                "residual_bits": self.residual_bits,
                "nbytes": codec.nbytes,
            }
        else:
            arrays["vectors"] = (
                np.asarray(self._vectors, dtype=np.float32)
                if self._vectors
                else np.empty((0, self.dim), dtype=np.float32)
            )
        index_meta: dict = {}
        index_arrays: dict = {}
        if not self.compact and not self._dirty and self._index is not None:
            state = self._index.state_dict()
            if state:
                for key, value in state.items():
                    if isinstance(value, np.ndarray):
                        index_arrays[f"idx_{key}"] = value
                    else:
                        index_meta[key] = value
        temporary = target.parent / (target.name + ".tmp")
        with open(temporary, "wb") as handle:
            np.savez_compressed(
                handle,
                meta=np.array(json.dumps(meta, allow_nan=False)),
                index_meta=np.array(json.dumps(index_meta, allow_nan=False)),
                **arrays,
                **index_arrays,
            )
            handle.flush()
            if self.fsync:
                os.fsync(handle.fileno())
        os.replace(temporary, target)
        if self.fsync:
            try:
                directory = os.open(target.parent, os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            except OSError:
                pass
        self.path = target
        if self.log_enabled:
            if not self._log_path_explicit:
                self.log_path = target.parent / (target.name + ".wal")
            if self.log_path is not None:
                self.log_path.write_bytes(b"")
        return target

    def save(self, path=None) -> Path:
        return self.flush(path)

    @classmethod
    def from_portable(cls, path, **overrides) -> "MyceliumKV":
        from ..portable_reader import load_portable

        return load_portable(path).to_store(**overrides)

    @classmethod
    def load(cls, path, repair_wal: bool = True, **overrides) -> "MyceliumKV":
        source = Path(path)
        with _open_snapshot(source) as data:
            meta = json.loads(str(data["meta"]))
            compact_meta = meta.get("compact") or {}
            compact_name = compact_meta.get("codec", "packed-residual-e8")
            if compact_name == "e8_residual":
                compact_name = "packed-residual-e8"
            compact_codes = None
            compact_codec = None
            if "codes" in data.files:
                codes = np.asarray(data["codes"], dtype=np.uint8)
                if len(codes):
                    codec = make_codec(
                        compact_name,
                        meta["dim"],
                        compact_meta.get("base_bits", 6),
                        compact_meta.get("residual_bits", 5),
                    )
                    center = np.asarray(data["compact_center"], dtype=float)
                    scale = np.asarray(data["compact_scale"], dtype=float)
                    codec.load_fit({"center": center, "scale": scale})
                    declared = compact_meta.get("nbytes")
                    if declared is not None and int(declared) != codec.nbytes:
                        raise ValueError(
                            "snapshot compact nbytes does not match the codec width"
                        )
                    if codes.ndim != 2 or codes.shape[1] != codec.nbytes:
                        raise ValueError(
                            "snapshot codes width does not match the codec width"
                        )
                    compact_codes = [bytes(row) for row in codes]
                    compact_codec = codec
                    vectors = codec.decode_batch(compact_codes)
                else:
                    compact_codes = []
                    vectors = np.empty((0, meta["dim"]), dtype=float)
            else:
                vectors = np.asarray(data["vectors"], dtype=float)
            index_meta = (
                json.loads(str(data["index_meta"]))
                if "index_meta" in data.files
                else {}
            )
            index_arrays = {
                key[4:]: data[key]
                for key in data.files
                if key.startswith("idx_")
            }
        if meta.get("version") != SNAPSHOT_VERSION:
            raise ValueError("unsupported snapshot version")
        if len(vectors) != meta["count"] or len(meta["keys"]) != len(vectors):
            raise ValueError("snapshot count mismatch")
        stored_visibility = normalize_visibility(meta.get("lane_visibility", "public"))
        requested_visibility = overrides.pop("lane_visibility", None)
        if requested_visibility is not None:
            requested_visibility = normalize_visibility(requested_visibility)
            if requested_visibility != stored_visibility:
                raise ValueError(
                    f"snapshot lane visibility is {stored_visibility!r}, not "
                    f"{requested_visibility!r}; visibility is fixed for an "
                    "existing database - pass release_lane=True to "
                    "export_portable to publish a private lane without "
                    "rewriting the source"
                )
        options = {
            "dim": meta["dim"],
            "index": meta["index"],
            "metric": meta["metric"],
            "space": meta.get("space"),
            "path": source,
            "auto_flush": True,
            "compact": bool(compact_meta),
            "compact_codec": compact_name,
            "compact_bits": compact_meta.get("base_bits", 6),
            "residual_bits": compact_meta.get("residual_bits", 5),
            "lane_visibility": stored_visibility,
            **meta.get("index_kwargs", {}),
        }
        options.update(overrides)
        store = cls(**options)
        store._keys = list(meta["keys"])
        store._key_to_id = {key: index for index, key in enumerate(store._keys)}
        store._vectors = [vectors[index] for index in range(len(vectors))]
        store._payloads = list(meta["payloads"])
        store._codec = compact_codec
        if store.compact:
            store._codes = (
                compact_codes
                if compact_codes is not None
                else [None] * len(store._vectors)
            )
        else:
            store._codes = None
        store._dirty = True
        if not compact_meta and index_meta.get("type"):
            store._index = store._make_index()
            store._index.load_state(
                index_meta, index_arrays, store._vectors, store._payloads
            )
            store._dirty = False
        store._replay_log(repair=repair_wal)
        return store
