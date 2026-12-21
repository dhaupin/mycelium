"""Measure how much a filter costs to plan.

The planner reports an estimated candidate count for every query. A filter it
cannot bound without materializing the candidate key set makes the plan cost
grow with the table, before any row is read.

    python -m experiments.sql_plan_cost --count 100000 --out labs/data/sql_plan_cost.json
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.planner import build_select_plan

CASES = (
    ("single-range", "SELECT id, n FROM t WHERE n >= 500 ORDER BY n LIMIT 10"),
    ("and-two-ranges", "SELECT id, n FROM t WHERE n >= 400 AND n < 600 ORDER BY n LIMIT 10"),
    ("and-two-fields", "SELECT id, n FROM t WHERE n = 3 AND s = 's3' LIMIT 5"),
    ("or-two-fields", "SELECT id, n FROM t WHERE n > 10 OR s = 's3' LIMIT 5"),
    ("no-filter", "SELECT id, n FROM t LIMIT 10"),
)


def best_of(run, repeat=5):
    best = None
    for _ in range(repeat):
        start = time.perf_counter()
        run()
        elapsed = (time.perf_counter() - start) * 1000.0
        best = elapsed if best is None else min(best, elapsed)
    return best


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100_000)
    parser.add_argument("--out", default="labs/data/sql_plan_cost.json")
    args = parser.parse_args(argv)

    directory = tempfile.mkdtemp()
    db = MyceliumDB.open(
        Path(directory) / "plan.npz",
        dim=8,
        compact=True,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    count = args.count
    db.put_many(
        [f"k{number:07d}" for number in range(count)],
        [[float(number % 7)] + [0.0] * 7 for number in range(count)],
        [{"n": (number * 7919) % 1000, "s": f"s{number % 50}"} for number in range(count)],
    )
    db.build_payload_index()
    catalog = Catalog.from_store(db, table="t", key="id", vector="v")
    engine = Engine(db, catalog, dialect="postgres")
    table = engine._table("t")
    rows = []
    for name, sql in CASES:
        statement = engine._parse_cached(sql)
        plan_ms = best_of(
            lambda: build_select_plan(
                db, statement, {}, table, 10, 0, engine.budget, engine.adapter
            )
        )
        store = db.store
        estimate = store.payload_estimate_count
        store.payload_estimate_count = lambda where: None
        try:
            materialized_ms = best_of(
                lambda: build_select_plan(
                    db, statement, {}, table, 10, 0, engine.budget, engine.adapter
                )
            )
        finally:
            store.payload_estimate_count = estimate
        query_ms = best_of(lambda: engine.execute(sql), repeat=3)
        estimated = build_select_plan(
            db, statement, {}, table, 10, 0, engine.budget, engine.adapter
        ).estimated_candidates
        rows.append(
            {
                "case": name,
                "sql": sql,
                "plan_ms": round(plan_ms, 4),
                "plan_materialized_ms": round(materialized_ms, 4),
                "query_ms": round(query_ms, 4),
                "estimated_candidates": estimated,
            }
        )
        print(
            f"{name:<16} plan {plan_ms:7.3f} ms"
            f"  materialized plan {materialized_ms:9.3f} ms"
            f"  query {query_ms:9.3f} ms  estimated {estimated}"
        )
    db.close()
    receipt = {
        "schema": "mycelium-sql-plan-cost@1",
        "count": count,
        "rows": rows,
    }
    Path(args.out).write_text(json.dumps(receipt, indent=2) + "\n")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
