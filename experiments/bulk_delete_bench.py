"""Measure bulk delete_many and delete_where with a loaded payload index."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time

import numpy as np

from mycelium import MyceliumDB

COUNT = 50_000
DIM = 16
TRIALS = 5
CASES = (
    ("delete_many_half_scattered", "delete_many", 2, None),
    ("delete_many_10pct_scattered", "delete_many", 10, None),
    ("delete_where_equality", "delete_where", None, {"g": 1}),
    ("delete_where_range_tail", "delete_where", None, {"n": {"$gte": 40_000}}),
)


def _digest(rows) -> str:
    text = "\n".join(
        ",".join(f"{match.key}:{match.distance:.9f}" for match in row)
        for row in rows
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def main() -> int:
    rng = np.random.default_rng(3)
    vectors = rng.normal(size=(COUNT, DIM)).astype(np.float32)
    keys = [f"k{index:06d}" for index in range(COUNT)]
    payloads = [
        {
            "g": index % 10,
            "n": index,
            "label": f"x{index % 7}",
            "name": f"row-{index:06d}",
        }
        for index in range(COUNT)
    ]
    results = []
    for name, mode, step, where in CASES:
        samples = []
        receipt = None
        for _ in range(TRIALS):
            root = tempfile.mkdtemp(prefix="mycelium-bulk-delete-")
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
                    selected_keys = keys[::step] if step is not None else None
                    started = time.perf_counter()
                    if mode == "delete_many":
                        deleted = db.delete_many(selected_keys)
                    else:
                        deleted = db.delete_where(where)
                    samples.append((time.perf_counter() - started) * 1000.0)
                    remaining_keys = db.keys()
                    remaining_digest = hashlib.sha256(
                        "\n".join(remaining_keys).encode("utf-8")
                    ).hexdigest()
                    remaining = len(db)
                    count_all = db.count({"n": {"$gte": 0}})
                    if count_all != remaining or remaining <= 0:
                        raise RuntimeError(
                            f"{name}: count check failed: {count_all} != {remaining}"
                        )
                    search_all = db.search(
                        vectors[0], k=5, where={"n": {"$gte": 0}}
                    )
                    if len(search_all) != min(5, remaining):
                        raise RuntimeError(
                            f"{name}: search check returned {len(search_all)}"
                        )
                    receipt = {
                        "case": name,
                        "mode": mode,
                        "where": where,
                        "delete_ms": round(min(samples), 4),
                        "deleted": deleted,
                        "remaining": remaining,
                        "payload_index_keys": db.payload_index_stats().get("keys"),
                        "remaining_digest": remaining_digest,
                        "count_all": count_all,
                        "search_digest": _digest([search_all]),
                    }
                finally:
                    db.close()
            finally:
                shutil.rmtree(root, ignore_errors=True)
        results.append(receipt)
    output = {
        "schema": "mycelium-bulk-delete@1",
        "corpus": {
            "count": COUNT,
            "dim": DIM,
            "trials": TRIALS,
            "payload_fields": ["g", "n", "label", "name"],
        },
        "results": results,
    }
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
