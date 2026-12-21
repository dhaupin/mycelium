"""Measure ``SELECT DISTINCT col ... ORDER BY col`` against the row path.

The ordered index holds one entry per key, so the distinct values are its value
sequence with consecutive duplicates skipped.

Usage:

    python -m experiments.sql_distinct_values --count 100000 --out labs/data/sql_distinct_values.json
"""

import argparse
import json
import os
import tempfile
import time

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

CASES = (
    ("distinct-text", "SELECT DISTINCT s FROM t ORDER BY s"),
    ("distinct-text-page", "SELECT DISTINCT s FROM t ORDER BY s LIMIT 5"),
    ("distinct-int", "SELECT DISTINCT n FROM t ORDER BY n"),
    ("distinct-int-desc", "SELECT DISTINCT n FROM t ORDER BY n DESC LIMIT 5"),
    ("distinct-filtered", "SELECT DISTINCT n FROM t WHERE s = 's7' ORDER BY n"),
)


def build(path, count, dim=8):
    db = MyceliumDB.open(
        path, dim=dim, compact=True, auto_flush=False, log=False, fsync=False
    )
    keys = [f"k{index:07d}" for index in range(count)]
    vectors = [[float(index % 7)] + [0.0] * (dim - 1) for index in range(count)]
    payloads = [
        {"n": (index * 7919) % 1000, "s": f"s{index % 50}"} for index in range(count)
    ]
    db.put_many(keys, vectors, payloads)
    db.build_payload_index()
    return db


def timed(engine, sql, runs=5):
    best = None
    rows = ()
    for _ in range(runs):
        start = time.perf_counter()
        rows = engine.execute(sql).rows
        took = (time.perf_counter() - start) * 1000
        best = took if best is None else min(best, took)
    return best, [tuple(row) for row in rows]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100_000)
    parser.add_argument("--dim", type=int, default=8)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    root = tempfile.mkdtemp()
    db = build(os.path.join(root, "distinct_values.npz"), args.count, args.dim)
    try:
        catalog = Catalog.from_store(db, table="t", key="id", vector="v")
        fast = Engine(db, catalog, dialect="postgres")
        slow = Engine(db, catalog, dialect="postgres")
        slow._fast_distinct_values = lambda *a, **k: None
        report = {"count": args.count, "cases": []}
        for label, sql in CASES:
            fast_ms, fast_rows = timed(fast, sql)
            slow_ms, slow_rows = timed(slow, sql)
            if fast_rows != slow_rows:
                raise SystemExit(f"{label}: answers differ")
            report["cases"].append(
                {
                    "case": label,
                    "sql": sql,
                    "index_ms": round(fast_ms, 3),
                    "scan_ms": round(slow_ms, 3),
                    "rows": len(fast_rows),
                    "speedup": round(slow_ms / fast_ms, 2) if fast_ms else None,
                }
            )
            print(
                f"{label:20s} index {fast_ms:9.3f} ms  scan {slow_ms:9.3f} ms  "
                f"x{slow_ms / fast_ms:7.2f}  ({len(fast_rows)} rows)"
            )
    finally:
        db.close()
    if args.out:
        with open(args.out, "w") as handle:
            json.dump(report, handle, indent=2)
            handle.write("\n")
        print(f"wrote {args.out}")
    return report


if __name__ == "__main__":
    main()
