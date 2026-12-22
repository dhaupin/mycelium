"""Where a bulk SQL UPDATE spends its time.

Synmergia's benchmark measured 8.2 UPDATE statements/s against SQLite's 2,271
and blamed the per-row payload-index replace for a third of it. This harness
reproduces the shape and profiles the rest.

    python -m experiments.sql_bulk_update --rows 5000 --statements 10
"""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import pstats
import time
from datetime import datetime, timezone
from pathlib import Path

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def open_engine(root: Path, rows: int, *, payload_index: bool, fsync: bool, dialect: str):
    root.mkdir(parents=True, exist_ok=True)
    db = MyceliumDB.open(
        root / "bulk.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=fsync,
    )
    catalog = Catalog.from_store(
        db,
        table="records",
        key="id",
        vector=None,
        schema_path=root / "schema.json",
    )
    engine = Engine(db, catalog, dialect=dialect)
    try:
        engine.execute("SELECT id FROM notes LIMIT 1")
    except SQLError:
        engine.execute("CREATE TABLE notes (id TEXT PRIMARY KEY, n INTEGER, s TEXT)")
        for number in range(rows):
            engine.execute(
                "INSERT INTO notes (id, n, s) VALUES (?, ?, ?)",
                [f"k{number:05d}", number, f"s{number % 97}"],
            )
        db.flush()
        if payload_index:
            db.build_payload_index()
            db.flush()
    return db, engine


def time_statements(engine, statements: list[str], params: list[list]) -> dict:
    started = time.perf_counter()
    for sql, values in zip(statements, params):
        engine.execute(sql, values)
    elapsed = time.perf_counter() - started
    return {
        "statements": len(statements),
        "seconds": round(elapsed, 3),
        "per_statement_ms": round(1000 * elapsed / len(statements), 3),
        "statements_per_second": round(len(statements) / elapsed, 1),
    }


def run(root: Path, rows: int, statements: int, *, fsync: bool, dialect: str) -> dict:
    db, engine = open_engine(root, rows, payload_index=True, fsync=fsync, dialect=dialect)
    try:
        bulk = time_statements(
            engine,
            ["UPDATE notes SET n = n + 1"] * statements,
            [[] for _ in range(statements)],
        )
        single = time_statements(
            engine,
            ["UPDATE notes SET n = ? WHERE id = ?"] * statements,
            [[number, f"k{number % rows:05d}"] for number in range(statements)],
        )
        # Same bulk statement with the payload index held out of the write path.
        index = db.store._payload_index
        db.store._payload_index = None
        try:
            no_index = time_statements(
                engine,
                ["UPDATE notes SET n = n + 1"] * statements,
                [[] for _ in range(statements)],
            )
        finally:
            db.store._payload_index = index
        profiler = cProfile.Profile()
        profiler.enable()
        engine.execute("UPDATE notes SET n = n + 1")
        profiler.disable()
        stream = io.StringIO()
        pstats.Stats(profiler, stream=stream).sort_stats("cumulative").print_stats(14)
        profile = stream.getvalue().splitlines()
        return {
            "rows": rows,
            "dialect": dialect,
            "fsync": fsync,
            "bulk_update": bulk,
            "single_row_update": single,
            "bulk_update_without_payload_index": no_index,
            "profile": profile[4:24],
        }
    finally:
        db.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=5000)
    parser.add_argument("--statements", type=int, default=10)
    parser.add_argument("--dialect", default="sqlite")
    parser.add_argument("--fsync", action="store_true")
    parser.add_argument("--root", default=None)
    parser.add_argument("--out", default="labs/data/sql_bulk_update.json")
    args = parser.parse_args(argv)

    root = Path(args.root) if args.root else Path(".agent_tmp/sql-bulk-update")
    result = run(root, args.rows, args.statements, fsync=args.fsync, dialect=args.dialect)
    receipt = {
        "tool": "mycelium-sql-bulk-update@1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "result": result,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    for name in ("bulk_update", "single_row_update", "bulk_update_without_payload_index"):
        row = result[name]
        print(
            f"{name}: {row['per_statement_ms']} ms/statement, "
            f"{row['statements_per_second']} statements/s"
        )
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
