"""Measure filtered search and filtered batch search on a fixed corpus."""

from __future__ import annotations

import gc
import hashlib
import json
import os
import shutil
import tempfile
import time

import numpy as np

from mycelium import MyceliumDB

COUNT = 50_000
DIM = 64
QUERIES = 16
TRIALS = 5
CASES = {
    "equality": {"g": 1},
    "range_all": {"n": {"$gte": 0}},
    "or_pair": {"$or": [{"g": 1}, {"g": 2}]},
}


def _digest(rows) -> str:
    text = "\n".join(
        ",".join(f"{match.key}:{match.distance:.9f}" for match in row)
        for row in rows
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _timed_ms(function, *args, **kwargs):
    samples = []
    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(TRIALS):
            started = time.perf_counter()
            result = function(*args, **kwargs)
            samples.append((time.perf_counter() - started) * 1000.0)
    finally:
        if gc_was_enabled:
            gc.enable()
    return round(min(samples), 4), result


def main() -> int:
    rng = np.random.default_rng(3)
    vectors = rng.normal(size=(COUNT, DIM)).astype(np.float32)
    keys = [f"k{index:06d}" for index in range(COUNT)]
    payloads = [{"g": index % 10, "n": index} for index in range(COUNT)]
    root = tempfile.mkdtemp(prefix="mycelium-filtered-search-")
    try:
        db = MyceliumDB.open(
            os.path.join(root, "db.npz"),
            dim=DIM,
            index="flat",
            auto_flush=False,
            fsync=False,
            log=False,
        )
        try:
            db.store.put_many(keys, vectors, payloads)
            db.store.build_payload_index()
            queries = [vectors[index] for index in range(QUERIES)]
            results = []
            for name, where in CASES.items():
                db.search(queries[0], k=10, where=where)
                db.search_batch(queries, k=10, where=where)
                search_ms, single = _timed_ms(
                    db.search, queries[0], k=10, where=where
                )
                batch_ms, batch = _timed_ms(
                    db.search_batch, queries, k=10, where=where
                )
                results.append(
                    {
                        "case": name,
                        "where": where,
                        "search_ms": search_ms,
                        "search_batch_ms": batch_ms,
                        "single_digest": _digest([single]),
                        "batch_digest": _digest(batch),
                        "batch_rows": len(batch),
                        "batch_hits_per_query": len(batch[0]) if batch else 0,
                    }
                )
        finally:
            db.close()
    finally:
        shutil.rmtree(root, ignore_errors=True)
    receipt = {
        "schema": "mycelium-filtered-search@1",
        "corpus": {
            "count": COUNT,
            "dim": DIM,
            "queries": QUERIES,
            "k": 10,
            "trials": TRIALS,
        },
        "results": results,
    }
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
