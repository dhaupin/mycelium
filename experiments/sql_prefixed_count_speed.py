"""Measure exact range counts on declared, prefixed SQL tables.

The table is declared through the SQL engine, so its keys carry the
``items\\x1f`` table prefix. Run this script against a baseline tree and this
tree to compare. Each case is warmed once and timed over ``--repeats`` CPU
trials; every answer is hashed.

    PYTHONPATH=/tmp/prefixed-count-base python3 experiments/sql_prefixed_count_speed.py \
        --count 50000 --repeats 7 --out /tmp/prefixed-count-base.json
    PYTHONPATH=. python3 experiments/sql_prefixed_count_speed.py \
        --count 50000 --repeats 7 --out /tmp/prefixed-count-candidate.json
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


def cases():
    return (
        (
            "prefixed_range_between",
            "SELECT count(*) FROM items WHERE price BETWEEN 100 AND 200",
        ),
        (
            "prefixed_range_and",
            "SELECT count(*) FROM items WHERE price >= 100 AND price < 200",
        ),
        (
            "prefixed_range_between_ne",
            "SELECT count(*) FROM items WHERE price BETWEEN 100 AND 200 "
            "AND price <> 150",
        ),
        (
            "prefixed_equality",
            "SELECT count(*) FROM items WHERE bucket = 'b1'",
        ),
    )


def digest(rows) -> str:
    text = json.dumps(rows, sort_keys=True, separators=(",", ":"), default=list)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build(path: Path, count: int) -> tuple[MyceliumDB, Engine]:
    db = MyceliumDB.open(
        path,
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(
        db,
        Catalog.from_store(db, table="docs", key="id", vector=None),
        dialect="postgres",
    )
    engine.execute(
        "CREATE TABLE items (id TEXT PRIMARY KEY, price REAL, bucket TEXT)"
    )
    keys = [f"items\x1fitem{index:06d}" for index in range(count)]
    payloads = [
        {
            "id": f"item{index:06d}",
            "price": round(index * 0.01, 2),
            "bucket": f"b{index % 10}",
        }
        for index in range(count)
    ]
    db.put_many(keys, [[0.0, 0.0]] * count, payloads)
    db.build_payload_index()
    return db, engine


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
    root = Path(tempfile.mkdtemp(prefix="sql-prefixed-count-"))
    rows = []
    try:
        db, engine = build(root / "db.npz", args.count)
        try:
            for name, sql in cases():
                best_ms, median_ms, fetched = timed(
                    lambda sql=sql: [
                        [value for value in row]
                        for row in engine.execute(sql).rows
                    ],
                    args.repeats,
                )
                rows.append(
                    {
                        "case": name,
                        "sql": sql,
                        "rows": len(fetched),
                        "best_ms": best_ms,
                        "median_ms": median_ms,
                        "digest": digest(fetched),
                    }
                )
                print(
                    f"{name:28s} best {best_ms:9.4f} ms  "
                    f"median {median_ms:9.4f} ms  rows {len(fetched)}"
                )
        finally:
            db.close()
    finally:
        shutil.rmtree(root, ignore_errors=True)
    report = {
        "schema": "mycelium-sql-prefixed-count-speed@1",
        "corpus": {"count": args.count, "repeats": args.repeats},
        "results": rows,
    }
    if args.out:
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
