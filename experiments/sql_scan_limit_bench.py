"""Measure the ordered and unordered page after T294-SQL-TSXRN.

Before T294 any ``ORDER BY`` forced a full scan and a sort, and a ``LIMIT`` was
pushed into the scan even when ``DISTINCT`` decided the count afterwards. This
script builds one table, checks that every shape answers what a Python
reference says, and records the cost of each shape.

    python -m experiments.sql_scan_limit_bench --rows 50000 --out labs/data/sql_scan_limit_t294.json
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import time

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

SHAPES = (
    "SELECT id FROM documents ORDER BY id LIMIT 10",
    "SELECT id FROM documents ORDER BY id DESC LIMIT 10",
    "SELECT id FROM documents WHERE bucket <> 'b1' ORDER BY id LIMIT 10",
    "SELECT id FROM documents WHERE bucket <> 'b1' LIMIT 10",
    "SELECT id FROM documents WHERE bucket = 'b1' ORDER BY id LIMIT 10",
    "SELECT id FROM documents WHERE bucket = 'b1' ORDER BY id DESC LIMIT 10",
    "SELECT DISTINCT bucket FROM documents LIMIT 2",
    "SELECT DISTINCT bucket FROM documents WHERE bucket <> 'b1' LIMIT 3",
)


def build(root: str, count: int):
    db = MyceliumDB.open(
        os.path.join(root, "scan-limit.npz"),
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:05d}" for index in range(count)]
    payloads = [
        {
            "bucket": "b1" if index % 3 == 0 else f"b{index % 5}",
            "flag": index % 10 == 0,
        }
        for index in range(count)
    ]
    db.put_many(keys, [[1.0, 0.0]] * count, payloads)
    return db, keys, payloads


def reference(sql: str, keys, payloads):
    """Answer one shape the plain way: filter, order, project, page."""
    rows = list(zip(keys, payloads))
    if "bucket <> 'b1'" in sql:
        rows = [row for row in rows if row[1]["bucket"] != "b1"]
    elif "bucket = 'b1'" in sql:
        rows = [row for row in rows if row[1]["bucket"] == "b1"]
    if "DESC" in sql:
        rows = rows[::-1]
    limit = int(sql.rsplit("LIMIT", 1)[1].split()[0])
    if "DISTINCT" in sql:
        seen: list[str] = []
        distinct = []
        for _, payload in rows:
            if payload["bucket"] in seen:
                continue
            seen.append(payload["bucket"])
            distinct.append((payload["bucket"],))
        return distinct[:limit]
    return [(key,) for key, _ in rows[:limit]]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=50000)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--out", default="labs/data/sql_scan_limit_t294.json")
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory() as root:
        db, keys, payloads = build(root, args.rows)
        try:
            engine = Engine(
                db,
                Catalog.from_store(
                    db, table="documents", key="id", vector="embedding"
                ),
                dialect="postgres",
            )
            shapes = []
            failures = []
            for sql in SHAPES:
                expected = reference(sql, keys, payloads)
                rows = engine.execute(sql).rows
                if list(rows) != expected:
                    failures.append(
                        {
                            "sql": sql,
                            "expected": expected,
                            "rows": [list(row) for row in rows],
                        }
                    )
                times = []
                for _ in range(args.rounds):
                    started = time.perf_counter()
                    engine.execute(sql)
                    times.append((time.perf_counter() - started) * 1000.0)
                shapes.append(
                    {
                        "sql": sql,
                        "rows": len(rows),
                        "ms": round(min(times), 3),
                    }
                )
        finally:
            db.close()

    receipt = {
        "format": "mycelium-sql-scan-limit@1",
        "rows": args.rows,
        "dialect": "postgres",
        "shapes": shapes,
        "failures": failures,
    }
    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(receipt, handle, indent=2, sort_keys=True)
            handle.write("\n")
    print(
        f"scan limit bench: {len(shapes)} shapes, {len(failures)} failures, "
        f"{args.rows} rows"
    )
    for shape in shapes:
        print(f"  {shape['ms']:9.3f} ms  {shape['rows']:4d} rows  {shape['sql']}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
