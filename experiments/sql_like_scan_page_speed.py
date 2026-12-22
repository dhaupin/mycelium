"""Measure wide literal-prefix LIKE scan pages.

The table has 50 distinct ``name<number>`` strings, so ``name1%`` names 11
values and 22% of the rows. Run the same script with ``PYTHONPATH`` pointing at
a baseline tree and at this tree to compare. Each case is warmed once, then
timed over ``--repeats`` CPU trials; every result is hashed.

    PYTHONPATH=/tmp/like-scan-base python3 experiments/sql_like_scan_page_speed.py \
        --count 50000 --repeats 7 --out /tmp/like-scan-base.json
    PYTHONPATH=. python3 experiments/sql_like_scan_page_speed.py \
        --count 50000 --repeats 7 --out /tmp/like-scan-candidate.json
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import shutil
import statistics
import tempfile
import time
from pathlib import Path

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

SQL_CASES = (
    (
        "like_scan_page",
        "SELECT id, s FROM t WHERE s LIKE 'name1%' LIMIT 3",
    ),
    (
        "like_scan_page_offset",
        "SELECT id, s FROM t WHERE s LIKE 'name1%' LIMIT 3 OFFSET 2",
    ),
    (
        "like_scan_page_limit_50",
        "SELECT id, s FROM t WHERE s LIKE 'name1%' LIMIT 50",
    ),
)


def digest(value) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), default=list)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build(path: Path, count: int) -> MyceliumDB:
    db = MyceliumDB.open(
        path,
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:05d}" for index in range(count)]
    vectors = [[0.0, 0.0]] * count
    payloads = [
        {"s": f"name{index % 50}", "n": index % 1000}
        for index in range(count)
    ]
    db.put_many(keys, vectors, payloads)
    db.build_payload_index()
    return db


def timed(function, repeats: int):
    function()
    samples = []
    result = None
    enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(repeats):
            started = time.process_time()
            result = function()
            samples.append((time.process_time() - started) * 1000.0)
    finally:
        if enabled:
            gc.enable()
    return round(min(samples), 4), round(statistics.median(samples), 4), result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50_000)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    root = Path(tempfile.mkdtemp(prefix="sql-like-scan-page-speed-"))
    try:
        db = build(root / "db.npz", args.count)
        try:
            engine = Engine(
                db,
                Catalog.from_store(db, table="t", key="id", vector=None),
                dialect="postgres",
            )
            where = {"s": {"$gte": "name1", "$lt": "name2"}}
            cases = []
            for name, sql in SQL_CASES:
                best_ms, median_ms, rows = timed(
                    lambda sql=sql: [list(row) for row in engine.execute(sql).rows],
                    args.repeats,
                )
                cases.append(
                    {
                        "case": name,
                        "kind": "sql",
                        "limit": len(rows),
                        "best_ms": best_ms,
                        "median_ms": median_ms,
                        "digest": digest(rows),
                    }
                )
                print(
                    f"{name:24s} best {best_ms:9.4f} ms  "
                    f"median {median_ms:9.4f} ms  rows {len(rows)}"
                )
            best_ms, median_ms, items = timed(
                lambda: [
                    (item.key, item.payload)
                    for item in db.scan(where=where, limit=3, reverse=True).items
                ],
                args.repeats,
            )
            rows = [[key, payload] for key, payload in items]
            cases.append(
                {
                    "case": "db_scan_reverse_limit",
                    "kind": "db_scan",
                    "limit": len(rows),
                    "best_ms": best_ms,
                    "median_ms": median_ms,
                    "digest": digest(rows),
                }
            )
            print(
                f"{'db_scan_reverse_limit':24s} best {best_ms:9.4f} ms  "
                f"median {median_ms:9.4f} ms  rows {len(rows)}"
            )
        finally:
            db.close()
    finally:
        shutil.rmtree(root, ignore_errors=True)
    report = {
        "schema": "mycelium-sql-like-scan-page-speed@1",
        "corpus": {"count": args.count, "repeats": args.repeats},
        "results": cases,
    }
    if args.out:
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
