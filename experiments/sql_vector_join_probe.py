"""Benchmark the vector join's right side: probe vs materialize.

A vector ``ORDER BY`` join used to build every row dict of the other side before
it could join. The executor now probes the other side with the driving rows'
join keys, so only the rows that can match are built. The fallback arm raises
``MAX_JOIN_INDEX_ROWS`` above the target size, which restores the materializing
path in the same process and on the same data.

Run:
    python -m experiments.sql_vector_join_probe
    python -m experiments.sql_vector_join_probe --rows 200000 --dimension 500000
    python -m experiments.sql_vector_join_probe --out labs/data/sql_vector_join_t276.json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
import time
from dataclasses import replace

import numpy as np

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql import executor
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

QUERY_VECTOR = None

JOIN = (
    "SELECT d.id, t.name FROM documents d JOIN tenants t "
    "ON d.tenant = t.id ORDER BY d.embedding <-> '{vector}' LIMIT {k}"
)
LEFT_JOIN = JOIN.replace("JOIN tenants", "LEFT JOIN tenants")
COMPOSITE = (
    "SELECT d.id, t.name FROM documents d JOIN regions t "
    "ON d.region = t.region AND d.bucket = t.bucket "
    "ORDER BY d.embedding <-> '{vector}' LIMIT {k}"
)
PLAIN = (
    "SELECT d.id FROM documents d ORDER BY d.embedding <-> '{vector}' LIMIT {k}"
)


def _vector_text(vector) -> str:
    return "[" + ",".join(f"{value:.6f}" for value in vector) + "]"


def _build(rows: int, dimension: int, dim: int, regions: int, seed: int):
    rng = np.random.default_rng(seed)
    directory = tempfile.mkdtemp(prefix="mycelium-sql-vector-join-")
    docs = MyceliumDB.open(
        os.path.join(directory, "docs.npz"),
        dim=dim,
        index="e8ivf",
        nlist=32,
        nprobe=8,
        candidates=200,
        compact=True,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    tenants = MyceliumDB.open(
        os.path.join(directory, "tenants.npz"),
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    vectors = rng.standard_normal((rows, dim)).astype(np.float32)
    docs.put_many(
        [f"d{index:07d}" for index in range(rows)],
        vectors,
        [
            {
                "tenant": f"t{index % dimension:07d}",
                "region": f"r{index % regions}",
                "bucket": f"b{index % 5}",
                "n": index,
            }
            for index in range(rows)
        ],
    )
    tenants.put_many(
        [f"t{index:07d}" for index in range(dimension)],
        np.zeros((dimension, dim), dtype=np.float32),
        [{"name": f"tenant {index}", "tier": index % 4} for index in range(dimension)],
    )
    catalog = Catalog.from_store(docs, table="documents", key="id", vector="embedding")
    extra = Catalog.from_store(tenants, table="tenants", key="id", vector="embedding")
    catalog.add(replace(extra.table("tenants"), db=tenants))
    engine = Engine(docs, catalog, dialect="sqlite")
    engine.execute(
        "CREATE TABLE regions (region TEXT NOT NULL, bucket TEXT NOT NULL, "
        "name TEXT, PRIMARY KEY (region, bucket))"
    )
    values = [
        (f"r{region}", f"b{bucket}", f"region {region} bucket {bucket}")
        for region in range(regions)
        for bucket in range(5)
    ]
    for start in range(0, len(values), 500):
        chunk = values[start : start + 500]
        engine.execute(
            "INSERT INTO regions (region, bucket, name) VALUES "
            + ",".join(f"('{a}','{b}','{c}')" for a, b, c in chunk)
        )
    return docs, tenants, engine, directory


def _timed(engine, sql, repeats):
    engine.execute(sql)
    timings = []
    rows = 0
    for _ in range(repeats):
        started = time.perf_counter()
        result = engine.execute(sql)
        timings.append((time.perf_counter() - started) * 1000.0)
        rows = len(result.rows)
    ordered = sorted(timings)
    return {
        "rows": rows,
        "best_ms": round(ordered[0], 3),
        "median_ms": round(ordered[len(ordered) // 2], 3),
        "p99_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.99))], 3),
    }


def run(
    rows: int = 50_000,
    dimension: int = 200_000,
    dim: int = 64,
    regions: int = 2_000,
    k: int = 10,
    seed: int = 276,
    repeats: int = 3,
):
    docs, tenants, engine, directory = _build(rows, dimension, dim, regions, seed)
    rng = np.random.default_rng(seed + 1)
    vector = _vector_text(rng.standard_normal(dim))
    previous = executor.MAX_JOIN_INDEX_ROWS
    try:
        cases = (
            ("vector_join", JOIN),
            ("vector_join_left", LEFT_JOIN),
            ("vector_join_composite", COMPOSITE),
            ("plain_search", PLAIN),
        )
        probes = {}
        for name, template in cases:
            sql = template.format(vector=vector, k=k)
            probes[name] = _timed(engine, sql, repeats)
            probes[name]["name"] = name
            probes[name]["sql"] = sql
        materialized = {}
        executor.MAX_JOIN_INDEX_ROWS = 10**9
        try:
            for name in ("vector_join", "vector_join_left", "vector_join_composite"):
                sql = dict(cases)[name].format(vector=vector, k=k)
                materialized[name] = _timed(engine, sql, repeats)
                materialized[name]["name"] = name
        finally:
            executor.MAX_JOIN_INDEX_ROWS = previous
        equivalence = {}
        for name in ("vector_join", "vector_join_left", "vector_join_composite"):
            sql = dict(cases)[name].format(vector=vector, k=k)
            executor.MAX_JOIN_INDEX_ROWS = 10**9
            try:
                slow = engine.execute(sql).rows
            finally:
                executor.MAX_JOIN_INDEX_ROWS = previous
            fast = engine.execute(sql).rows
            equivalence[name] = {
                "equivalent": fast == slow,
                "rows": len(fast),
            }
        return {
            "format": "mycelium-sql-vector-join@1",
            "rows": rows,
            "dimension": dimension,
            "dim": dim,
            "regions": regions,
            "k": k,
            "seed": seed,
            "repeats": repeats,
            "equivalence": equivalence,
            "probe": [probes[name] for name, _ in cases],
            "materialized": [
                materialized[name]
                for name in ("vector_join", "vector_join_left", "vector_join_composite")
            ],
        }
    finally:
        executor.MAX_JOIN_INDEX_ROWS = previous
        tenants.close()
        docs.close()
        shutil.rmtree(directory, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=50_000)
    parser.add_argument("--dimension", type=int, default=200_000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--regions", type=int, default=2_000)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=276)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    receipt = run(
        args.rows,
        args.dimension,
        args.dim,
        args.regions,
        args.k,
        args.seed,
        args.repeats,
    )
    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    if args.json:
        print(text)
    else:
        for arm, entries in (("probe", receipt["probe"]), ("materialized", receipt["materialized"])):
            for entry in entries:
                print(
                    f"{arm:13s} {entry['name']:24s} "
                    f"{entry['median_ms']:9.3f} ms  rows={entry['rows']}"
                )
        for name, item in receipt["equivalence"].items():
            print(f"{name:24s} equivalent={item['equivalent']} rows={item['rows']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
