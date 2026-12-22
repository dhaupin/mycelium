"""Benchmark transactional single-row AUTOINCREMENT inserts.

An explicit-id insert gives ``_next_key`` nothing to do. An insert that omits
the integer primary key asks it for the next id. Before this fix, each request
inside a transaction walked and cloned every staged row, so a transaction of
N single-row inserts did quadratic work. This measures the auto-id path against
the same workload with explicit ids.

Run from the repository root:
    python -m experiments.sql_autoincrement_insert
    python -m experiments.sql_autoincrement_insert --rows 4000 --repeats 3 \
        --out labs/data/sql_autoincrement_insert.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import time

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

DDL = (
    "CREATE TABLE items ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL, "
    "price REAL, qty INTEGER, name TEXT)"
)


def _values(index: int, batch: int) -> list:
    return [
        f"c{index % 7:02d}",
        (index % 11) * 1.5,
        index % 5,
        f"n{batch}-{index}",
    ]


def _digest(rows) -> str:
    text = repr(rows).encode("utf-8")
    return hashlib.sha256(text).hexdigest()[:16]


def _run_once(mode: str, rows: int, batch: int):
    directory = tempfile.mkdtemp(prefix="mycelium-sql-autoincrement-")
    db = MyceliumDB.open(
        os.path.join(directory, "auto.npz"),
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(
        db,
        Catalog.from_store(
            db, table="documents", key="id", vector="embedding"
        ),
        dialect="sqlite",
    )
    try:
        engine.execute(DDL)
        started = time.perf_counter()
        engine.execute("BEGIN")
        if mode == "auto":
            sql = (
                "INSERT INTO items (category, price, qty, name) "
                "VALUES (?, ?, ?, ?)"
            )
            for index in range(rows):
                engine.execute(sql, _values(index, batch))
        else:
            sql = (
                "INSERT INTO items (id, category, price, qty, name) "
                "VALUES (?, ?, ?, ?, ?)"
            )
            for index in range(rows):
                engine.execute(sql, [index + 1, *_values(index, batch)])
        engine.execute("COMMIT")
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        rows_out = engine.execute(
            "SELECT id, category, price, qty, name FROM items ORDER BY id"
        ).rows
        return elapsed_ms, rows_out
    finally:
        engine.close_transaction()
        db.close()
        shutil.rmtree(directory, ignore_errors=True)


def _run_case(mode: str, rows: int, repeats: int) -> dict:
    timings = []
    digest = ""
    observed = ()
    for attempt in range(repeats + 1):
        elapsed_ms, rows_out = _run_once(mode, rows, attempt)
        if attempt == 0:
            continue
        timings.append(elapsed_ms)
        digest = _digest(rows_out)
        observed = (
            len(rows_out),
            rows_out[0][0] if rows_out else None,
            rows_out[-1][0] if rows_out else None,
        )
    ordered = sorted(timings)
    best_ms = ordered[0]
    median_ms = ordered[len(ordered) // 2]
    name = (
        "txn_autoincrement_insert"
        if mode == "auto"
        else "txn_explicit_id_insert"
    )
    return {
        "name": name,
        "mode": mode,
        "rows": rows,
        "repeats": repeats,
        "count": observed[0],
        "first_id": observed[1],
        "last_id": observed[2],
        "digest": digest,
        "best_ms": round(best_ms, 3),
        "median_ms": round(median_ms, 3),
        "best_rows_per_s": round(rows / (best_ms / 1000.0)),
        "median_rows_per_s": round(rows / (median_ms / 1000.0)),
    }


def run(rows: int = 2_000, repeats: int = 3):
    auto = _run_case("auto", rows, repeats)
    explicit = _run_case("explicit", rows, repeats)
    return {
        "format": "mycelium-sql-autoincrement-insert@1",
        "rows": rows,
        "repeats": repeats,
        "digest_match": auto["digest"] == explicit["digest"],
        "cases": [auto, explicit],
        "explicit_time_ratio_median": round(
            explicit["median_ms"] / auto["median_ms"], 2
        ),
        "explicit_time_ratio_best": round(
            explicit["best_ms"] / auto["best_ms"], 2
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=2_000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--out")
    args = parser.parse_args()
    receipt = run(args.rows, args.repeats)
    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    for entry in receipt["cases"]:
        print(
            f"{entry['name']:28s} {entry['median_ms']:9.2f} ms  "
            f"best={entry['best_ms']:9.2f} ms  "
            f"{entry['median_rows_per_s']:8d} rows/s  "
            f"ids={entry['first_id']}..{entry['last_id']} "
            f"digest={entry['digest']}"
        )
    print(
        f"digest_match={receipt['digest_match']} "
        f"explicit/auto time={receipt['explicit_time_ratio_median']}x median"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
