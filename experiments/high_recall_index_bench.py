"""Measure high-recall codecs end to end with E8 product and IVF indexes."""

from __future__ import annotations

import gc
import hashlib
import json
import platform
import shutil
import tempfile
import time
from pathlib import Path

import numpy as np

from mycelium import MyceliumDB
from mycelium.store import native
from mycelium.store.e8_index import E8IVFPQIndex, E8PQIndex
from mycelium.store.sharding import ShardedDB

COUNT = 5000
DIM = 64
QUERIES = 40
K = 10
CLUSTERS = 16
SEED = 11
CODECS = ("packed-residual-e8-hp", "packed-residual-e8-e8")
INDEXES = ("e8pq", "e8ivf")
INDEX_TYPES = {"e8pq": E8PQIndex, "e8ivf": E8IVFPQIndex}


def _options(index: str) -> dict:
    if index == "e8ivf":
        return {"nlist": 16, "nprobe": 6, "candidates": 400}
    return {"candidates": 250}


def _corpus():
    rng = np.random.default_rng(SEED)
    centers = rng.normal(size=(CLUSTERS, DIM)).astype(np.float32)
    labels = rng.integers(0, CLUSTERS, size=COUNT)
    data = (
        centers[labels] + 0.5 * rng.normal(size=(COUNT, DIM))
    ).astype(np.float32)
    picked = rng.choice(COUNT, size=QUERIES, replace=False)
    queries = (
        data[picked] + 0.2 * rng.normal(size=(QUERIES, DIM))
    ).astype(np.float32)
    keys = [f"k{index:05d}" for index in range(COUNT)]
    return data, queries, keys


def _exact_keys(vectors, keys, query, k: int = K) -> list[str]:
    distances = ((vectors - query) ** 2).sum(axis=1)
    order = np.argsort(distances, kind="stable")[:k]
    return [keys[int(index)] for index in order]


def _targets(vectors, keys, queries) -> list[list[str]]:
    return [_exact_keys(vectors, keys, query) for query in queries]


def _recall(rows, targets) -> float:
    hits = sum(
        len({match.key for match in row} & set(target))
        for row, target in zip(rows, targets)
    )
    total = sum(len(target) for target in targets)
    return round(hits / total, 6) if total else 0.0


def _timed_ms(function, *args, trials: int = 1, **kwargs):
    samples = []
    result = None
    enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(trials):
            started = time.perf_counter()
            result = function(*args, **kwargs)
            samples.append((time.perf_counter() - started) * 1000.0)
    finally:
        if enabled:
            gc.enable()
    return round(min(samples), 3), result


def _code_batch(db, queries):
    return [db.search(query, k=K, source="codes") for query in queries]


def _snapshot_members(path: Path) -> list[str]:
    with np.load(path) as archive:
        return list(archive.files)


def _run_case(root: Path, data, queries, keys, targets, codec, index):
    options = _options(index)
    poll = root / f"{codec}-{index}"
    path = poll / "db.myc"
    payloads = [{"i": number} for number in range(len(keys))]

    extra_key = "z-extra"
    extra = (data[0] + np.float32(0.01)).astype(np.float32)
    deleted_key = keys[1]
    kept = [position for position in range(len(keys)) if keys[position] != deleted_key]
    after_vectors = np.vstack([data[kept], extra])
    after_keys = [keys[position] for position in kept] + [extra_key]
    after_targets = _targets(after_vectors, after_keys, queries)

    with MyceliumDB.open(
        path,
        dim=DIM,
        compact=True,
        compact_codec=codec,
        compact_bits=6,
        residual_bits=10,
        index=index,
        fsync=False,
        **options,
    ) as db:
        started = time.perf_counter()
        db.put_many(keys, data, payloads)
        write_ms = round((time.perf_counter() - started) * 1000.0, 3)
        started = time.perf_counter()
        db.flush()
        flush_ms = round((time.perf_counter() - started) * 1000.0, 3)
        snapshot_after_flush = path.stat().st_size
        started = time.perf_counter()
        warm = db.warm_index()
        warm_ms = round((time.perf_counter() - started) * 1000.0, 3)
        snapshot_after_warm = path.stat().st_size
        assert warm["built"] and warm["persisted"]
        assert db.stats()["index_ready"] is True
        assert isinstance(db.store._index, INDEX_TYPES[index])
        lane = dict(db.lane)
        code_nbytes = len(db.store._codes[0])

        single_ms, single_hits = _timed_ms(
            db.search, queries[0], k=K, trials=3
        )
        batch_ms, vector_hits = _timed_ms(
            db.search_batch, queries, k=K, trials=3
        )
        codes_ms, code_hits = _timed_ms(_code_batch, db, queries, trials=2)
        vector_recall = _recall(vector_hits, targets)
        code_recall = _recall(code_hits, targets)
        assert vector_recall >= 0.95 and code_recall >= 0.95
        assert single_hits[0].key == keys[0] or vector_recall >= 0.95
        assert single_hits and all(len(row) == K for row in vector_hits + code_hits)

        db.search(queries[0], k=K)
        index_obj = db.store._index
        scanned = int(index_obj.last_scanned)
        if index == "e8ivf":
            assert scanned < len(keys)
        else:
            assert scanned == len(keys)

        db.put(extra_key, extra, {"i": -1})
        db.delete(deleted_key)
        started = time.perf_counter()
        compacted = db.compact()
        compact_ms = round((time.perf_counter() - started) * 1000.0, 3)
        assert compacted["compacted"] is True
        snapshot_after_compact = path.stat().st_size
        members_after_compact = _snapshot_members(path)
        index_persisted_after_compact = any(
            name.startswith("idx_") for name in members_after_compact
        )
        started = time.perf_counter()
        first_after_compact = db.search_batch(queries, k=K)
        first_search_after_compact_ms = round(
            (time.perf_counter() - started) * 1000.0, 3
        )
        assert db.search(extra, k=1)[0].key == extra_key
        post_ms, post_compact_hits = _timed_ms(
            db.search_batch, queries, k=K, trials=3
        )
        post_compact_recall = _recall(post_compact_hits, after_targets)
        assert post_compact_recall >= 0.95
        assert first_after_compact
        search = {
            "single_ms": single_ms,
            "batch_ms": batch_ms,
            "codes_batch_ms": codes_ms,
            "vector_recall_at_10": vector_recall,
            "codes_recall_at_10": code_recall,
            "index_scanned": scanned,
            "scanned_fraction": round(scanned / len(keys), 6),
            "q8_active": bool(
                getattr(db.store._index, "_decoded_q8", None) is not None
            ),
        }
        compaction = {
            "compacted": bool(compacted["compacted"]),
            "wal_bytes": compacted["wal_bytes"],
            "compact_ms": compact_ms,
            "snapshot_bytes": snapshot_after_compact,
            "index_persisted": index_persisted_after_compact,
            "first_search_after_ms": first_search_after_compact_ms,
            "post_compact_batch_ms": post_ms,
            "post_compact_recall_at_10": post_compact_recall,
        }
        assert snapshot_after_flush > 0 and snapshot_after_warm > 0
        assert members_after_compact
        assert db.search(extra, k=1)

    snapshot_bytes_after_close = path.stat().st_size
    started = time.perf_counter()
    reopened = MyceliumDB.open(path, readonly=True)
    reopen_open_ms = round((time.perf_counter() - started) * 1000.0, 3)
    try:
        ready_before = bool(reopened.stats()["index_ready"])
        assert ready_before is True
        assert isinstance(reopened.store._index, INDEX_TYPES[index])
        lane_after_reopen = dict(reopened.lane)
        assert lane_after_reopen["lane_id"] == lane["lane_id"]
        reopen_batch_ms, reopen_hits = _timed_ms(
            reopened.search_batch, queries, k=K, trials=3
        )
        reopen_codes_ms, reopen_code_hits = _timed_ms(
            _code_batch, reopened, queries, trials=2
        )
        reopen_recall = _recall(reopen_hits, after_targets)
        reopen_code_recall = _recall(reopen_code_hits, after_targets)
        assert reopen_recall >= 0.95 and reopen_code_recall >= 0.95
        assert reopened.search(extra, k=1)[0].key == extra_key
        mismatches = sum(
            1
            for before, after in zip(post_compact_hits, reopen_hits)
            if [match.key for match in before] != [match.key for match in after]
        )
        max_delta = max(
            abs(left.distance - right.distance)
            for before, after in zip(post_compact_hits, reopen_hits)
            for left, right in zip(before, after)
        )
        reopen = {
            "open_ms": reopen_open_ms,
            "snapshot_bytes": snapshot_bytes_after_close,
            "index_ready_before_search": ready_before,
            "index_type": type(reopened.store._index).__name__,
            "q8_loaded": bool(
                getattr(reopened.store._index, "_decoded_q8", None) is not None
            ),
            "batch_ms": reopen_batch_ms,
            "codes_batch_ms": reopen_codes_ms,
            "vector_recall_at_10": reopen_recall,
            "codes_recall_at_10": reopen_code_recall,
            "key_list_mismatches_vs_preclose": mismatches,
            "max_distance_delta_vs_preclose": round(float(max_delta), 8),
        }
    finally:
        reopened.close()

    storage = {
        "compact": True,
        "compact_codec": codec,
        "compact_bits": 6,
        "residual_bits": 10,
        **options,
    }
    shard_root = poll / "shards"
    with ShardedDB(shard_root, dim=DIM, shards=3, index=index, **storage) as db:
        started = time.perf_counter()
        db.put_many(keys, data, payloads)
        shard_write_ms = round((time.perf_counter() - started) * 1000.0, 3)
        started = time.perf_counter()
        db.flush()
        shard_flush_ms = round((time.perf_counter() - started) * 1000.0, 3)
        started = time.perf_counter()
        first_shard_hits = db.search_batch(queries, k=K)
        shard_first_batch_ms = round((time.perf_counter() - started) * 1000.0, 3)
        shard_batch_ms, shard_hits = _timed_ms(
            db.search_batch, queries, k=K, trials=3
        )
        shard_recall = _recall(shard_hits, targets)
        assert shard_recall >= 0.95
        assert first_shard_hits
        assert all(shard.index_name == index for shard in db.shards)
        db.flush()

    started = time.perf_counter()
    shard_reopened = ShardedDB(
        shard_root, dim=DIM, readonly=True, **storage
    )
    shard_reopen_open_ms = round((time.perf_counter() - started) * 1000.0, 3)
    try:
        assert all(
            shard.index_name == index
            and isinstance(shard._index, INDEX_TYPES[index])
            and shard._dirty is False
            for shard in shard_reopened.shards
        )
        shard_reopen_ms, shard_reopen_hits = _timed_ms(
            shard_reopened.search_batch, queries, k=K, trials=3
        )
        shard_reopen_recall = _recall(shard_reopen_hits, targets)
        assert shard_reopen_recall >= 0.95
        started = time.perf_counter()
        portable_manifest = shard_reopened.export_portable(poll / "portable")
        shard_export_ms = round((time.perf_counter() - started) * 1000.0, 3)
        assert portable_manifest["lane"]["lane_id"] == lane["lane_id"]
        assert portable_manifest["storage"]["index"] == index
    finally:
        shard_reopened.close()

    started = time.perf_counter()
    portable = ShardedDB.load_portable(poll / "portable")
    portable_open_ms = round((time.perf_counter() - started) * 1000.0, 3)
    try:
        assert all(shard.index_name == index for shard in portable.shards)
        assert all(
            isinstance(shard._index, INDEX_TYPES[index])
            for shard in portable.shards
        )
        started = time.perf_counter()
        portable_hits = portable.search_batch(queries, k=K)
        portable_first_batch_ms = round(
            (time.perf_counter() - started) * 1000.0, 3
        )
        portable_ms, portable_reopen_hits = _timed_ms(
            portable.search_batch, queries, k=K, trials=3
        )
        portable_recall = _recall(portable_reopen_hits, targets)
        assert portable_recall >= 0.95
        assert portable_hits
        assert all(shard._dirty is False for shard in portable.shards)
        batch_queries = portable.search_batch(
            queries[:6], k=K, batch_queries=True
        )
        assert len(batch_queries) == 6 and all(
            len(row) == K for row in batch_queries
        )
        portable_shards = {
            "open_ms": portable_open_ms,
            "restored_index": index,
            "manifest_lane_id": portable_manifest["lane"]["lane_id"],
            "manifest_storage_index": portable_manifest["storage"]["index"],
            "first_search_ms": portable_first_batch_ms,
            "batch_ms": portable_ms,
            "vector_recall_at_10": portable_recall,
            "index_types": [
                type(shard._index).__name__ for shard in portable.shards
            ],
        }
    finally:
        portable.close()

    assert isinstance(lane_after_reopen, dict)
    shards = {
        "write_ms": shard_write_ms,
        "flush_ms": shard_flush_ms,
        "first_batch_ms": shard_first_batch_ms,
        "batch_ms": shard_batch_ms,
        "vector_recall_at_10": shard_recall,
        "reopen_open_ms": shard_reopen_open_ms,
        "reopen_batch_ms": shard_reopen_ms,
        "reopen_recall_at_10": shard_reopen_recall,
        "export_portable_ms": shard_export_ms,
    }
    return {
        "codec": codec,
        "index": index,
        "options": options,
        "lane_id": lane["lane_id"],
        "spec_hash": lane["spec_hash"],
        "code_nbytes": code_nbytes,
        "write": {
            "put_many_ms": write_ms,
            "flush_ms": flush_ms,
            "warm_index_ms": warm_ms,
            "snapshot_bytes_after_flush": snapshot_after_flush,
            "snapshot_bytes_after_warm": snapshot_after_warm,
        },
        "search": search,
        "compaction": compaction,
        "reopen": reopen,
        "shards": shards,
        "portable_shards": portable_shards,
    }


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="mycelium-high-recall-"))
    try:
        data, queries, keys = _corpus()
        targets = _targets(data, keys, queries)
        results = [
            _run_case(root, data, queries, keys, targets, codec, index)
            for codec in CODECS
            for index in INDEXES
        ]
    finally:
        shutil.rmtree(root, ignore_errors=True)
    receipt = {
        "schema": "mycelium-high-recall-indexes@1",
        "task_key": "T274-CORE-VZSYC",
        "report": "labs/reports/T274_CORE_VZSYC_HIGH_RECALL_INDEXES.md",
        "environment": {
            "python": platform.python_version(),
            "native_mode": native.mode(),
            "native_i8_subset": bool(native.supports_i8_subset()),
            "native_i8_quantize": bool(native.supports_i8_quantize()),
        },
        "corpus": {
            "count": COUNT,
            "dim": DIM,
            "queries": QUERIES,
            "k": K,
            "clusters": CLUSTERS,
            "seed": SEED,
        },
        "results": results,
    }
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
