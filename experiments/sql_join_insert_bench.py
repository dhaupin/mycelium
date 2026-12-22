"""Benchmark join materialization/streaming and bulk insert throughput.

Run from the repository root:
    python -m experiments.sql_join_insert_bench
    python -m experiments.sql_join_insert_bench --out labs/data/sql_join_insert.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import tempfile
import time

import numpy as np

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

QUERIES = (
    (
        "join_limit_narrow",
        "SELECT a.id, b.id FROM docs a JOIN docs b ON a.tenant = b.tenant LIMIT 100",
    ),
    (
        "join_limit_star",
        "SELECT * FROM docs a JOIN docs b ON a.tenant = b.tenant LIMIT 100",
    ),
    (
        "join_limit_offset",
        "SELECT a.id, b.id FROM docs a JOIN docs b ON a.tenant = b.tenant "
        "LIMIT 100 OFFSET 10000",
    ),
    (
        "join_limit_left",
        "SELECT a.id, b.id FROM docs a LEFT JOIN docs b ON a.tenant = b.tenant "
        "LIMIT 100",
    ),
    (
        "join_both_filtered_limit",
        "SELECT a.id, b.id FROM docs a JOIN docs b ON a.tenant = b.tenant "
        "WHERE a.n >= 0 AND b.n >= 0 LIMIT 100",
    ),
    (
        "join_both_filtered_target",
        "SELECT a.id, b.id FROM docs a JOIN docs b ON a.tenant = b.tenant "
        "WHERE a.tenant = 't3' AND a.n < 5 AND b.s LIKE 'name000%'",
    ),
    (
        "join_group_eq",
        "SELECT a.tenant, b.tenant, count(*), sum(a.n), sum(a.score * b.score) "
        "FROM docs a JOIN docs b ON a.tenant = b.tenant "
        "WHERE a.tenant = 't3' AND a.n < 10 AND b.n = 3 "
        "GROUP BY a.tenant, b.tenant",
    ),
    (
        "join_composite_limit",
        "SELECT a.id, b.id FROM docs a JOIN docs b "
        "ON a.tenant = b.tenant AND a.n = b.n WHERE a.n = 123 LIMIT 100",
    ),
)

BULK_DDL = (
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


def _plain(rows):
    result = []
    for row in rows:
        values = []
        for value in row:
            if isinstance(value, np.ndarray):
                values.append(tuple(value.round(6).tolist()))
            elif isinstance(value, float):
                values.append(round(value, 6))
            else:
                values.append(value)
        result.append(tuple(values))
    return result


def _digest(rows) -> str:
    text = repr(_plain(rows)).encode("utf-8")
    return hashlib.sha256(text).hexdigest()[:16]


def _timed(call, repeats: int):
    call()
    timings = []
    for _ in range(repeats):
        started = time.perf_counter()
        call()
        timings.append((time.perf_counter() - started) * 1000.0)
    ordered = sorted(timings)
    return {
        "best_ms": round(ordered[0], 3),
        "median_ms": round(ordered[len(ordered) // 2], 3),
    }


def _build_docs(rows: int, dim: int, seed: int):
    rng = random.Random(seed)
    directory = tempfile.mkdtemp(prefix="mycelium-sql-wins3-")
    db = MyceliumDB.open(
        os.path.join(directory, "docs.npz"),
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:06d}" for index in range(rows)]
    vectors = [[rng.random() for _ in range(dim)] for _ in range(rows)]
    payloads = [
        {
            "tenant": f"t{index % 20}",
            "n": index % 1000,
            "s": f"name{index % 1000:04d}",
            "score": float(index % 100),
        }
        for index in range(rows)
    ]
    db.put_many(keys, vectors, payloads)
    engine = Engine(
        db,
        Catalog.from_store(db, table="docs", key="id", vector="embedding"),
    )
    return db, engine, directory


def _run_joins(rows: int, dim: int, repeats: int):
    db, engine, directory = _build_docs(rows, dim, 1)
    try:
        results = []
        for name, sql in QUERIES:
            engine.execute(sql)
            timings = []
            result_rows = ()
            for _ in range(repeats):
                started = time.perf_counter()
                result_rows = engine.execute(sql).rows
                timings.append((time.perf_counter() - started) * 1000.0)
            ordered = sorted(timings)
            results.append(
                {
                    "name": name,
                    "sql": sql,
                    "rows": len(result_rows),
                    "digest": _digest(result_rows),
                    "best_ms": round(ordered[0], 2),
                    "median_ms": round(ordered[len(ordered) // 2], 2),
                }
            )
        return results
    finally:
        db.close()
        shutil.rmtree(directory, ignore_errors=True)


def _run_bulk(rows: int, chunk: int, repeats: int):
    directory = tempfile.mkdtemp(prefix="mycelium-sql-bulk-wins3-")
    db = MyceliumDB.open(
        os.path.join(directory, "bulk.npz"),
        dim=4,
        index="flat",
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
        engine.execute(BULK_DDL)
        chunks = [
            (start, min(start + chunk, rows)) for start in range(0, rows, chunk)
        ]
        counter = {"batch": 0}

        def bulk():
            offset = counter["batch"] * rows
            counter["batch"] += 1
            for start, stop in chunks:
                engine.execute(_statement(start, stop, offset))

        receipt = _timed(bulk, repeats)
        count = engine.execute("SELECT count(*) FROM dims").rows[0][0]
        return {
            "name": "bulk_literal_insert",
            "rows_per_pass": rows,
            "chunk": chunk,
            "total_rows": count,
            "best_ms": receipt["best_ms"],
            "median_ms": receipt["median_ms"],
            "best_rows_per_s": round(rows / (receipt["best_ms"] / 1000.0)),
        }
    finally:
        db.close()
        shutil.rmtree(directory, ignore_errors=True)


def _run_transactional(rows: int, repeats: int):
    directory = tempfile.mkdtemp(prefix="mycelium-sql-txn-wins3-")
    db = MyceliumDB.open(
        os.path.join(directory, "txn.npz"),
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
        engine.execute(
            "CREATE TABLE items ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL, "
            "price REAL, qty INTEGER, name TEXT)"
        )

        def transaction(batch: int):
            engine.execute("BEGIN")
            start_id = batch * rows + 1
            for index in range(rows):
                engine.execute(
                    "INSERT INTO items (id, category, price, qty, name) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [
                        start_id + index,
                        f"c{index % 7:02d}",
                        (index % 11) * 1.5,
                        index % 5,
                        f"n{batch}-{index}",
                    ],
                )
            engine.execute("COMMIT")

        call_count = {"batch": 0}

        def repeat():
            transaction(call_count["batch"])
            call_count["batch"] += 1

        receipt = _timed(repeat, repeats)
        count = engine.execute("SELECT count(*) FROM items").rows[0][0]
        return {
            "name": "transactional_parameterized_insert",
            "rows_per_pass": rows,
            "total_rows": count,
            "best_ms": receipt["best_ms"],
            "median_ms": receipt["median_ms"],
            "best_rows_per_s": round(rows / (receipt["best_ms"] / 1000.0)),
        }
    finally:
        db.close()
        shutil.rmtree(directory, ignore_errors=True)


def run(
    rows: int = 50_000,
    dim: int = 8,
    repeats: int = 3,
    bulk_rows: int = 12_000,
    bulk_chunk: int = 1_000,
    txn_rows: int = 20_000,
):
    return {
        "format": "mycelium-sql-join-insert@1",
        "rows": rows,
        "dim": dim,
        "repeats": repeats,
        "joins": _run_joins(rows, dim, repeats),
        "bulk": _run_bulk(bulk_rows, bulk_chunk, repeats),
        "transactional": _run_transactional(txn_rows, repeats),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=50_000)
    parser.add_argument("--dim", type=int, default=8)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--bulk-rows", type=int, default=12_000)
    parser.add_argument("--bulk-chunk", type=int, default=1_000)
    parser.add_argument("--txn-rows", type=int, default=20_000)
    parser.add_argument("--out")
    args = parser.parse_args()
    receipt = run(
        args.rows,
        args.dim,
        args.repeats,
        args.bulk_rows,
        args.bulk_chunk,
        args.txn_rows,
    )
    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    for entry in receipt["joins"]:
        print(
            f"{entry['name']:28s} {entry['median_ms']:9.2f} ms  "
            f"rows={entry['rows']} digest={entry['digest']}"
        )
    for entry in (receipt["bulk"], receipt["transactional"]):
        print(
            f"{entry['name']:28s} {entry['median_ms']:9.2f} ms  "
            f"{entry['best_rows_per_s']:8d} rows/s  total={entry['total_rows']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
