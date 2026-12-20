"""Benchmark bulk ``INSERT ... VALUES`` and literal-heavy statements.

A 1,000-row ``INSERT`` builds 5,000 expression nodes. The parser ran the full
precedence ladder for each value and the cache-safety walk visited every node,
so a bulk load was dominated by parsing rather than by the store. This measures
the parse-only cost, the statement cost, and a 1,000-element ``IN`` list.

Run:
    python -m experiments.sql_bulk_insert
    python -m experiments.sql_bulk_insert --rows 200000 --chunk 1000
    python -m experiments.sql_bulk_insert --out labs/data/sql_bulk_insert_t277.json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
import time

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import parse

DDL = (
    "CREATE TABLE dims (id TEXT PRIMARY KEY, grp TEXT NOT NULL, "
    "sub TEXT NOT NULL, region TEXT NOT NULL, name TEXT)"
)


def _values(start: int, stop: int, offset: int) -> str:
    return ",".join(
        f"('t{offset + index:07d}','g{index % 6}','s{index % 5}',"
        f"'r{index % 9}','tenant {index}')"
        for index in range(start, stop)
    )


def _statement(start: int, stop: int, offset: int = 0) -> str:
    return (
        "INSERT INTO dims (id, grp, sub, region, name) VALUES "
        + _values(start, stop, offset)
    )


def _timed(call, repeats: int):
    call(0)
    timings = []
    for attempt in range(1, repeats + 1):
        started = time.perf_counter()
        call(attempt)
        timings.append((time.perf_counter() - started) * 1000.0)
    ordered = sorted(timings)
    return {
        "best_ms": round(ordered[0], 3),
        "median_ms": round(ordered[len(ordered) // 2], 3),
    }


def _build():
    directory = tempfile.mkdtemp(prefix="mycelium-sql-bulk-")
    db = MyceliumDB.open(
        os.path.join(directory, "docs.npz"),
        dim=4,
        index="flat",
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    engine = Engine(db, catalog, dialect="sqlite")
    return db, engine, directory


def run(rows: int = 12_000, chunk: int = 1_000, repeats: int = 3):
    db, engine, directory = _build()
    try:
        engine.execute(DDL)
        chunks = [
            (start, min(start + chunk, rows)) for start in range(0, rows, chunk)
        ]
        statements = [_statement(start, stop) for start, stop in chunks]

        def bulk(attempt: int):
            offset = attempt * rows
            for start, stop in chunks:
                engine.execute(_statement(start, stop, offset))

        def parse_only(attempt: int):
            for sql in statements:
                parse(sql)

        bulk_entry = _timed(bulk, repeats)
        bulk_entry["name"] = "bulk_insert"
        bulk_entry["statements"] = len(statements)
        bulk_entry["rows"] = rows
        parse_entry = _timed(parse_only, repeats)
        parse_entry["name"] = "parse_only"
        parse_entry["statements"] = len(statements)

        engine.execute(DDL.replace("CREATE TABLE dims", "CREATE TABLE single"))
        single_entry = _timed(
            lambda attempt: [
                engine.execute(
                    "INSERT INTO single (id, grp, sub, region, name) VALUES "
                    f"('s{attempt * 1_000 + index:07d}','g0','s0','r0',"
                    f"'row {index}')"
                )
                for index in range(min(rows, 1_000))
            ],
            max(1, repeats - 1),
        )
        single_entry["name"] = "single_insert"
        single_entry["rows"] = min(rows, 1_000)

        in_list = ",".join(f"'t{index:07d}'" for index in range(min(rows, 1_000)))
        sql = f"SELECT count(*) FROM dims WHERE id IN ({in_list})"
        in_entry = _timed(lambda attempt: engine.execute(sql), repeats)
        in_entry["name"] = "in_list_select"
        in_entry["literals"] = min(rows, 1_000)
        in_entry["rows"] = engine.execute(sql).rows[0][0]

        total = engine.execute("SELECT count(*) FROM dims").rows[0][0]
        return {
            "format": "mycelium-sql-bulk-insert@1",
            "rows": rows,
            "chunk": chunk,
            "repeats": repeats,
            "inserted": total,
            "queries": [bulk_entry, parse_entry, single_entry, in_entry],
        }
    finally:
        db.close()
        shutil.rmtree(directory, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=12_000)
    parser.add_argument("--chunk", type=int, default=1_000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    receipt = run(args.rows, args.chunk, args.repeats)
    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    if args.json:
        print(text)
    else:
        for entry in receipt["queries"]:
            extra = entry.get("rows", "")
            print(
                f"{entry['name']:16s} {entry['median_ms']:9.3f} ms  "
                f"best={entry['best_ms']:9.3f} ms  rows={extra}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
