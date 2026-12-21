"""Measure key ``IN`` and ``NOT IN`` lists against the plain scan.

The executor answers a key ``IN`` list by probing the named keys while the list
covers at most a quarter of the table, and a key ``NOT IN`` list by scanning.
This harness checks those cut points on a text key, with the statement parsed
once so the literal list does not hide the execution cost.

Usage:

    python -m experiments.sql_key_lists --count 50000 --out labs/data/sql_key_lists.json
"""

import argparse
import json
import os
import tempfile
import time

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import parse

COVERAGES = {
    "in": (0.05, 0.10, 0.25, 0.33, 0.50, 0.75),
    "not-in": (0.30, 0.50, 0.70, 0.90, 0.97),
}


def build(path, count, dim=8):
    db = MyceliumDB.open(
        path, dim=dim, compact=True, auto_flush=False, log=False, fsync=False
    )
    keys = [f"k{index:07d}" for index in range(count)]
    vectors = [[float(index % 7)] + [0.0] * (dim - 1) for index in range(count)]
    payloads = [{"n": index % 1000, "s": "abc"[index % 3]} for index in range(count)]
    db.put_many(keys, vectors, payloads)
    return db, keys


def timed(engine, statement, runs=3):
    best = None
    rows = ()
    for _ in range(runs):
        start = time.perf_counter()
        rows = engine._run_statement(statement, {}, None).rows
        took = (time.perf_counter() - start) * 1000
        best = took if best is None else min(best, took)
    return best, [tuple(row) for row in rows]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50_000)
    parser.add_argument("--dim", type=int, default=8)
    parser.add_argument("--shape", choices=("in", "not-in", "both"), default="both")
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    shapes = ("in", "not-in") if args.shape == "both" else (args.shape,)

    root = tempfile.mkdtemp()
    db, keys = build(os.path.join(root, "key_lists.npz"), args.count, args.dim)
    try:
        catalog = Catalog.from_store(db, table="t", key="id", vector="v")
        fast = Engine(db, catalog, dialect="postgres")
        slow = Engine(db, catalog, dialect="postgres")
        slow._primary_key_rows = lambda *args, **kwargs: None
        report = {"count": args.count, "shapes": {}}
        for shape in shapes:
            cases = []
            for coverage in COVERAGES[shape]:
                taken = max(1, int(args.count * coverage))
                listing = ",".join(f"'{key}'" for key in keys[:taken])
                operator = "IN" if shape == "in" else "NOT IN"
                sql = f"SELECT id FROM t WHERE id {operator} ({listing})"
                start = time.perf_counter()
                statement = parse(sql)
                parse_ms = (time.perf_counter() - start) * 1000
                fast_ms, fast_rows = timed(fast, statement)
                slow_ms, slow_rows = timed(slow, statement)
                if fast_rows != slow_rows:
                    raise SystemExit(
                        f"{shape} {coverage}: {len(fast_rows)} != {len(slow_rows)}"
                    )
                cases.append(
                    {
                        "coverage": coverage,
                        "values": taken,
                        "parse_ms": round(parse_ms, 1),
                        "probe_ms": round(fast_ms, 3),
                        "scan_ms": round(slow_ms, 3),
                        "speedup": round(slow_ms / fast_ms, 2) if fast_ms else None,
                        "rows": len(fast_rows),
                    }
                )
                print(
                    f"{shape:6s} coverage {coverage:5.2f}  probe {fast_ms:9.3f} ms  "
                    f"scan {slow_ms:9.3f} ms  x{slow_ms / fast_ms:6.2f}"
                )
            report["shapes"][shape] = cases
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
