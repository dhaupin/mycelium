"""Benchmark join-key probes for a wide filtered side.

A join whose driving side is filtered to many rows with many distinct join keys
used to materialize the whole other side. The executor now chunks the distinct
keys and scans the other side once per chunk through the payload index. The
baseline wraps the driving table in a subquery, which disables the probe.

Run:
    python -m experiments.sql_join_wide
    python -m experiments.sql_join_wide --rows 200000 --keys 5000
    python -m experiments.sql_join_wide --out labs/data/sql_join_wide_t274.json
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
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine

JOIN = (
    "SELECT d.id, t.name FROM docs d JOIN tenants t ON d.tenant = t.id "
    "WHERE d.n < {bound} LIMIT 1000"
)
# The extra right-side predicate keeps every tenant row but disables the
# join-key probe, so it is a same-shape baseline for the probe itself.
JOIN_FALLBACK = (
    "SELECT d.id, t.name FROM docs d JOIN tenants t ON d.tenant = t.id "
    "WHERE d.n < {bound} AND t.name LIKE '%' LIMIT 1000"
)
COUNT = (
    "SELECT count(*) FROM docs d JOIN tenants t ON d.tenant = t.id "
    "WHERE d.n < {bound}"
)
COUNT_FALLBACK = (
    "SELECT count(*) FROM docs d JOIN tenants t ON d.tenant = t.id "
    "WHERE d.n < {bound} AND t.name LIKE '%'"
)


def _build(rows: int, keys: int, dimension: int, dim: int, seed: int):
    rng = np.random.default_rng(seed)
    directory = tempfile.mkdtemp(prefix="mycelium-sql-join-wide-")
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
        [{"tenant": f"t{index % keys}", "n": index} for index in range(rows)],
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
        [
            f"t{index}" if index < keys else f"x{index}"
            for index in range(dimension)
        ],
        rng.standard_normal((dimension, 2)),
        [
            {"name": f"Tenant {index}"}
            if index < keys
            else {"name": f"Other {index}"}
            for index in range(dimension)
        ],
    )
    catalog = Catalog.from_store(docs, table="docs", key="id", vector="embedding")
    extra = Catalog.from_store(
        groups, table="tenants", key="id", vector="embedding"
    )
    catalog.add(replace(extra.table("tenants"), db=groups))
    return docs, groups, Engine(docs, catalog), directory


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
    rows: int = 100_000,
    keys: int = 5_000,
    dimension: int = 200_000,
    dim: int = 8,
    seed: int = 274,
    repeats: int = 3,
):
    docs, groups, engine, directory = _build(rows, keys, dimension, dim, seed)
    half = rows // 2
    try:
        entries = []
        equivalence = {}
        cases = (
            ("wide_join", JOIN, half),
            ("wide_join_fallback", JOIN_FALLBACK, half),
            ("wide_join_count", COUNT, half),
            ("wide_join_count_fallback", COUNT_FALLBACK, half),
            ("narrow_join", JOIN, 100),
            ("narrow_join_fallback", JOIN_FALLBACK, 100),
            ("narrow_join_count", COUNT, 100),
            ("narrow_join_count_fallback", COUNT_FALLBACK, 100),
        )
        for name, template, bound in cases:
            sql = template.format(bound=bound)
            try:
                measured = _timed(engine, sql, repeats)
            except SQLError as error:
                measured = {"rows": 0, "error": error.code}
            measured["name"] = name
            measured["sql"] = sql
            entries.append(measured)
        for name, template, fallback, bound in (
            ("join", JOIN, JOIN_FALLBACK, half),
            ("join_narrow", JOIN, JOIN_FALLBACK, 100),
            ("count", COUNT, COUNT_FALLBACK, half),
            ("count_narrow", COUNT, COUNT_FALLBACK, 100),
        ):
            fast = engine.execute(template.format(bound=bound)).rows
            slow = engine.execute(fallback.format(bound=bound)).rows
            equivalence[name] = {
                "equivalent": fast == slow,
                "rows": len(fast),
            }
        return {
            "format": "mycelium-sql-join-wide@1",
            "rows": rows,
            "keys": keys,
            "dimension": dimension,
            "dim": dim,
            "seed": seed,
            "repeats": repeats,
            "equivalence": equivalence,
            "queries": entries,
        }
    finally:
        groups.close()
        docs.close()
        shutil.rmtree(directory, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--keys", type=int, default=5_000)
    parser.add_argument("--dimension", type=int, default=200_000)
    parser.add_argument("--dim", type=int, default=8)
    parser.add_argument("--seed", type=int, default=274)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    receipt = run(
        args.rows,
        args.keys,
        args.dimension,
        args.dim,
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
        print(
            f"mycelium SQL join wide: {args.rows} rows, {args.keys} join keys, "
            f"{args.dimension} tenant rows, d{args.dim}"
        )
        for item in receipt["queries"]:
            if "error" in item:
                print(f"  {item['name']:<26} error {item['error']}")
            else:
                print(
                    f"  {item['name']:<26} {item['best_ms']:>9.2f} ms  "
                    f"{item['rows']} rows"
                )
        for name, check in receipt["equivalence"].items():
            print(f"  equivalent {name}: {check}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
