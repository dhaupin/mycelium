"""Measure index-backed ``GROUP BY`` counts and ``count(DISTINCT col)``.

Usage:

    python -m experiments.sql_index_counts --count 100000 --out labs/data/sql_index_counts.json

Every case runs with the payload index loaded and again with the shortcut
disabled, asserts the two answers match, and keeps the best of ``--runs``.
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
    "SELECT s, count(*) FROM t GROUP BY s",
    "SELECT n, count(*) FROM t GROUP BY n",
    "SELECT count(DISTINCT s) FROM t",
    "SELECT count(DISTINCT n) FROM t",
    "SELECT count(s) FROM t",
    "SELECT count(*), sum(n), avg(n), min(n), max(n) FROM t",
    "SELECT sum(n) FROM t",
    "SELECT avg(n) FROM t",
    "SELECT sum(n) FROM t WHERE s = 's7'",
    "SELECT count(*) FROM t",
    "SELECT s, count(*) FROM t WHERE s = 's7' GROUP BY s",
    "SELECT s, sum(n) FROM t GROUP BY s",
    "SELECT s, avg(n) FROM t GROUP BY s",
    "SELECT s, min(n), max(n) FROM t GROUP BY s",
    "SELECT s, count(*), sum(n), avg(n), min(n), max(n) FROM t GROUP BY s",
    "SELECT s, count(*) FROM t GROUP BY s HAVING count(*) > 1900",
    "SELECT s, count(*) FROM t GROUP BY s ORDER BY count(*) DESC, s LIMIT 5",
    "SELECT s, count(DISTINCT n) FROM t GROUP BY s",
    "SELECT s, sum(n), avg(n), min(n), max(n), count(DISTINCT n) FROM t WHERE n > 500 GROUP BY s HAVING count(*) > 5 ORDER BY sum(n) DESC LIMIT 5",
    "SELECT s, count(*) FROM t WHERE n > 500 GROUP BY s ORDER BY s LIMIT 5",
)


def build(path, count, dim=8):
    db = MyceliumDB.open(
        path, dim=dim, compact=True, auto_flush=False, log=False, fsync=False
    )
    keys = [f"k{index:06d}" for index in range(count)]
    vectors = [[float(index % 7)] + [0.0] * (dim - 1) for index in range(count)]
    payloads = [
        {"n": (index * 37) % 1000, "s": f"s{index % 50}"} for index in range(count)
    ]
    start = time.perf_counter()
    db.put_many(keys, vectors, payloads)
    build_s = time.perf_counter() - start
    start = time.perf_counter()
    db.build_payload_index()
    return db, build_s, time.perf_counter() - start


def timed(engine, sql, runs):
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
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--dialect", default="postgres")
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    root = tempfile.mkdtemp()
    db, build_s, index_s = build(
        os.path.join(root, "counts.npz"), args.count, args.dim
    )
    try:
        catalog = Catalog.from_store(db, table="t", key="id", vector="v")
        fast = Engine(db, catalog, dialect=args.dialect)
        slow = Engine(db, catalog, dialect=args.dialect)
        slow._fast_group_counts = lambda *args, **kwargs: None
        slow._fast_group_aggregate = lambda *args, **kwargs: None
        slow._fast_aggregates = lambda *args, **kwargs: None
        slow._column_group_aggregate = lambda *args, **kwargs: None
        report = {
            "count": args.count,
            "dim": args.dim,
            "dialect": args.dialect,
            "build_s": round(build_s, 3),
            "index_s": round(index_s, 3),
            "cases": [],
        }
        for sql in CASES:
            fast_ms, fast_rows = timed(fast, sql, args.runs)
            slow_ms, slow_rows = timed(slow, sql, args.runs)
            if fast_rows != slow_rows:
                raise SystemExit(f"{sql}: {fast_rows} != {slow_rows}")
            report["cases"].append(
                {
                    "sql": sql,
                    "fast_ms": round(fast_ms, 3),
                    "fallback_ms": round(slow_ms, 3),
                    "speedup": round(slow_ms / fast_ms, 2) if fast_ms else None,
                    "groups": len(fast_rows),
                }
            )
            print(
                f"{sql:52s} {fast_ms:9.3f} ms  fallback {slow_ms:9.3f} ms  "
                f"x{slow_ms / fast_ms:7.2f}"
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
