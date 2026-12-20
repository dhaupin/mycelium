"""Benchmark vector ORDER BY combined with a two-table join.

The optimized path answers the driving table through the vector index and joins
only ``OFFSET + LIMIT`` rows. The baseline wraps the driving table in a
subquery, which forces the old scan-and-sort join path.

Run:
    python -m experiments.sql_vector_join
    python -m experiments.sql_vector_join --rows 50000 --dim 64
    python -m experiments.sql_vector_join --out labs/data/sql_vector_join_t259.json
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
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.errors import SQLError

INNER = (
    "SELECT d.id, t.name FROM docs d JOIN tenants t ON d.tenant = t.id "
    "ORDER BY d.embedding <-> $1 LIMIT 10"
)
INNER_SCAN = (
    "SELECT d.id, t.name FROM (SELECT * FROM docs) d "
    "JOIN tenants t ON d.tenant = t.id "
    "ORDER BY d.embedding <-> $1 LIMIT 10"
)
FILTERED = (
    "SELECT d.id, t.name FROM docs d JOIN tenants t ON d.tenant = t.id "
    "WHERE d.n < $2 ORDER BY d.embedding <-> $1 LIMIT 10"
)
FILTERED_SCAN = (
    "SELECT d.id, t.name FROM (SELECT * FROM docs) d "
    "JOIN tenants t ON d.tenant = t.id "
    "WHERE d.n < $2 ORDER BY d.embedding <-> $1 LIMIT 10"
)
LEFT = (
    "SELECT d.id, t.name FROM docs d LEFT JOIN tenants t ON d.tenant = t.id "
    "ORDER BY d.embedding <-> $1 LIMIT 10"
)
LEFT_SCAN = (
    "SELECT d.id, t.name FROM (SELECT * FROM docs) d "
    "LEFT JOIN tenants t ON d.tenant = t.id "
    "ORDER BY d.embedding <-> $1 LIMIT 10"
)


def _build(rows: int, dim: int, tenants: int, seed: int):
    rng = np.random.default_rng(seed)
    directory = tempfile.mkdtemp(prefix="mycelium-sql-vector-join-")
    docs = MyceliumDB.open(
        os.path.join(directory, "docs.npz"),
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    docs.put_many(
        [f"d{index:07d}" for index in range(rows)],
        rng.standard_normal((rows, dim)).astype(np.float32),
        [
            {"tenant": f"t{index % tenants}", "n": index}
            for index in range(rows)
        ],
    )
    groups = MyceliumDB.open(
        os.path.join(directory, "tenants.npz"),
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    groups.put_many(
        [f"t{index}" for index in range(tenants)],
        rng.standard_normal((tenants, 2)),
        [{"name": f"Tenant {index}"} for index in range(tenants)],
    )
    catalog = Catalog.from_store(docs, table="docs", key="id", vector="embedding")
    extra = Catalog.from_store(
        groups, table="tenants", key="id", vector="embedding"
    )
    catalog.add(replace(extra.table("tenants"), db=groups))
    return docs, groups, Engine(docs, catalog), directory


def _timed(engine, sql, params, repeats):
    engine.execute(sql, params)
    timings = []
    count = 0
    strategy = None
    for _ in range(repeats):
        started = time.perf_counter()
        result = engine.execute(sql, params)
        timings.append((time.perf_counter() - started) * 1000.0)
        count = len(result.rows)
        plan = engine._last_plan
        strategy = plan.get("strategy") if plan else "nested_loop"
    ordered = sorted(timings)
    return {
        "rows": count,
        "strategy": strategy,
        "best_ms": round(ordered[0], 3),
        "median_ms": round(ordered[len(ordered) // 2], 3),
        "p99_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.99))], 3),
    }


def _equivalence(rows: int, dim: int, tenants: int, seed: int) -> dict:
    """Compare the indexed join with the scan join on a size that fits the cap."""
    docs, groups, engine, directory = _build(rows, dim, tenants, seed)
    query = np.random.default_rng(seed + 1).standard_normal(dim).tolist()
    checks = {}
    try:
        for name, optimized_sql, scan_sql, params in (
            ("inner", INNER, INNER_SCAN, [query]),
            ("filtered", FILTERED, FILTERED_SCAN, [query, rows // 2]),
            ("left", LEFT, LEFT_SCAN, [query]),
        ):
            fast = engine.execute(optimized_sql, params).rows
            slow = engine.execute(scan_sql, params).rows
            checks[name] = {"equivalent": fast == slow, "rows": len(fast)}
    finally:
        groups.close()
        docs.close()
        shutil.rmtree(directory, ignore_errors=True)
    return checks


def run(rows: int = 50_000, dim: int = 64, tenants: int = 100, seed: int = 259,
        repeats: int = 5, equivalence_rows: int = 2_000):
    query = np.random.default_rng(seed + 1).standard_normal(dim).tolist()
    checks = _equivalence(min(equivalence_rows, rows), dim, tenants, seed)
    docs, groups, engine, directory = _build(rows, dim, tenants, seed)
    try:
        entries = []
        for name, sql, params in (
            ("inner", INNER, [query]),
            ("inner_scan_baseline", INNER_SCAN, [query]),
            ("filtered", FILTERED, [query, rows // 2]),
            ("filtered_scan_baseline", FILTERED_SCAN, [query, rows // 2]),
            ("left", LEFT, [query]),
        ):
            try:
                measured = _timed(engine, sql, params, repeats)
            except SQLError as error:
                measured = {"rows": 0, "error": error.code}
            measured["name"] = name
            entries.append(measured)
        return {
            "format": "mycelium-sql-vector-join@1",
            "rows": rows,
            "dim": dim,
            "tenants": tenants,
            "seed": seed,
            "repeats": repeats,
            "equivalence": checks,
            "queries": entries,
        }
    finally:
        groups.close()
        docs.close()
        shutil.rmtree(directory, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=50_000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--tenants", type=int, default=100)
    parser.add_argument("--seed", type=int, default=259)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    receipt = run(
        args.rows, args.dim, args.tenants, args.seed, args.repeats
    )
    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    if args.json:
        print(text)
    else:
        print(
            f"mycelium SQL vector join: {args.rows} rows, d{args.dim}, "
            f"{args.tenants} tenants"
        )
        for item in receipt["queries"]:
            if "error" in item:
                print(f"  {item['name']:<22} error {item['error']}")
            else:
                print(
                    f"  {item['name']:<22} {item['best_ms']:>8.2f} ms  "
                    f"{item['strategy']}"
                )
        for name, check in receipt["equivalence"].items():
            print(f"  equivalent {name}: {check}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
