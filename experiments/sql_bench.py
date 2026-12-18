"""Deterministic SQL executor benchmark for the shared dialect surface.

Run:
    python -m experiments.sql_bench
    python -m experiments.sql_bench --json
    python -m experiments.sql_bench --rows 100000 --out labs/data/sql_bench.json
"""

from __future__ import annotations

import argparse
import json
import os
import random
import tempfile
import time

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

QUERIES = (
    ("count_all", "SELECT count(*) FROM docs"),
    ("filter_eq", "SELECT count(*) FROM docs WHERE tenant = 't3'"),
    ("filter_range", "SELECT count(*) FROM docs WHERE n >= 500"),
    ("like_prefix", "SELECT count(*) FROM docs WHERE s LIKE 'name1%'"),
    ("group", "SELECT tenant, count(*), avg(n) FROM docs GROUP BY tenant"),
    ("order_top10", "SELECT id FROM docs ORDER BY score DESC LIMIT 10"),
    ("join_count", "SELECT count(*) FROM docs a JOIN docs b ON a.tenant = b.tenant"),
    (
        "join_filter",
        "SELECT a.id, b.id FROM docs a JOIN docs b ON a.tenant = b.tenant "
        "WHERE b.n = 123 LIMIT 100",
    ),
    (
        "join_filter_count",
        "SELECT count(*) FROM docs a JOIN docs b ON a.tenant = b.tenant "
        "WHERE b.n = 123",
    ),
    (
        "join_left_filter",
        "SELECT a.id, b.id FROM docs a JOIN docs b ON a.tenant = b.tenant "
        "WHERE a.n = 123 LIMIT 100",
    ),
    (
        "join_left_filter_count",
        "SELECT count(*) FROM docs a JOIN docs b ON a.tenant = b.tenant "
        "WHERE a.n = 123",
    ),
    (
        "join_composite",
        "SELECT a.id, b.id FROM docs a JOIN docs b "
        "ON a.tenant = b.tenant AND a.n = b.n WHERE a.n = 123 LIMIT 100",
    ),
    (
        "join_composite_count",
        "SELECT count(*) FROM docs a JOIN docs b "
        "ON a.tenant = b.tenant AND a.n = b.n WHERE a.n = 123",
    ),
    (
        "join_composite_using",
        "SELECT a.id, b.id FROM docs a JOIN docs b USING (tenant, n) "
        "WHERE a.n = 123 LIMIT 100",
    ),
    ("project_100", "SELECT id, n, s FROM docs LIMIT 100"),
    ("expression", "SELECT count(*) FROM docs WHERE n * 2 + 1 > 1000"),
    ("concat_unordered", "SELECT string_agg(s, ',') FROM docs"),
    ("concat_ordered", "SELECT string_agg(s, ',' ORDER BY score DESC) FROM docs"),
)


def _build(rows: int, dim: int, seed: int):
    rng = random.Random(seed)
    directory = tempfile.mkdtemp(prefix="mycelium-sql-bench-")
    db = MyceliumDB.open(
        os.path.join(directory, "bench.npz"),
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = []
    vectors = []
    payloads = []
    for index in range(rows):
        keys.append(f"k{index:06d}")
        vectors.append([rng.random() for _ in range(dim)])
        payloads.append(
            {
                "tenant": f"t{index % 20}",
                "n": index % 1000,
                "s": f"name{index % 1000:04d}",
                "score": float(index % 100),
            }
        )
    db.put_many(keys, vectors, payloads)
    engine = Engine(
        db,
        Catalog.from_store(db, table="docs", key="id", vector="embedding"),
    )
    return db, engine


def run(rows: int = 50_000, dim: int = 8, seed: int = 1, repeats: int = 3):
    db, engine = _build(rows, dim, seed)
    try:
        results = []
        for name, sql in QUERIES:
            engine.execute(sql)
            timings = []
            count = 0
            for _ in range(repeats):
                started = time.perf_counter()
                result = engine.execute(sql)
                timings.append((time.perf_counter() - started) * 1000.0)
                count = len(result.rows)
            results.append(
                {
                    "name": name,
                    "sql": sql,
                    "rows": count,
                    "best_ms": round(min(timings), 2),
                    "median_ms": round(sorted(timings)[len(timings) // 2], 2),
                }
            )
        return {
            "format": "mycelium-sql-bench@1",
            "dialect": "postgres",
            "rows": rows,
            "dim": dim,
            "repeats": repeats,
            "queries": results,
        }
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=50_000)
    parser.add_argument("--dim", type=int, default=8)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    receipt = run(args.rows, args.dim, args.seed, args.repeats)
    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    if args.json:
        print(text)
    else:
        print(f"mycelium SQL bench: {args.rows} rows, d{args.dim}")
        for item in receipt["queries"]:
            print(f"  {item['name']:<12} {item['best_ms']:>8.1f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
