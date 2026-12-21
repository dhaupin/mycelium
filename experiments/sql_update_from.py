"""``UPDATE ... FROM`` and ``DELETE ... USING`` before and after the key index.

Both statements merged the target with every source row. The harness measures
the shipped key-bucketed path and, for the same statement, the cartesian path
with the index disabled, so the receipt carries both numbers.

    python -m experiments.sql_update_from --rows 5000
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def build(root: Path, rows: int) -> tuple[MyceliumDB, Engine]:
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    db = MyceliumDB.open(
        root / "from.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(
        db,
        table="records",
        key="id",
        vector=None,
        schema_path=root / "schema.json",
    )
    engine = Engine(db, catalog, dialect="postgres")
    engine.execute(
        "CREATE TABLE t (id TEXT PRIMARY KEY, a TEXT, b INTEGER, n INTEGER)"
    )
    engine.execute(
        "CREATE TABLE s (id TEXT PRIMARY KEY, a TEXT, b INTEGER, n INTEGER)"
    )
    for number in range(rows):
        engine.execute(
            "INSERT INTO t (id, a, b, n) VALUES ($1, $2, $3, $4)",
            [f"k{number:06d}", f"a{number % 97}", number, 0],
        )
        engine.execute(
            "INSERT INTO s (id, a, b, n) VALUES ($1, $2, $3, $4)",
            [f"k{number:06d}", f"a{number % 97}", number, number],
        )
    db.flush()
    return db, engine


def time_it(engine, sql: str) -> dict:
    started = time.perf_counter()
    result = engine.execute(sql)
    elapsed = time.perf_counter() - started
    return {
        "seconds": round(elapsed, 4),
        "tag": result.tag,
    }


def measure(rows: int, cartesian_rows: int) -> dict:
    root = Path(".agent_tmp/sql-update-from") / f"r{rows}"
    db, engine = build(root, rows)
    update = "UPDATE t SET n = s.n FROM s WHERE t.id = s.id AND s.n < 100"
    delete = "DELETE FROM t USING s WHERE t.id = s.id AND s.n >= 0"
    try:
        indexed = {
            "update": time_it(engine, update),
            "delete": time_it(engine, delete),
        }
    finally:
        db.close()

    db, engine = build(root / "cartesian", cartesian_rows)
    try:
        # The shipped path before this change: every target row met every
        # source row.
        engine._source_equality_pairs = lambda *args, **kwargs: None
        cartesian = {
            "rows": cartesian_rows,
            "update": time_it(
                engine, "UPDATE t SET n = s.n FROM s WHERE t.id = s.id AND s.n < 100"
            ),
            "delete": time_it(
                engine, "DELETE FROM t USING s WHERE t.id = s.id AND s.n >= 0"
            ),
        }
    finally:
        db.close()
    return {"rows": rows, "indexed": indexed, "cartesian": cartesian}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=5000)
    parser.add_argument("--cartesian-rows", type=int, default=1000)
    parser.add_argument("--out", default="labs/data/sql_update_from.json")
    args = parser.parse_args(argv)

    result = measure(args.rows, args.cartesian_rows)
    receipt = {
        "tool": "mycelium-sql-update-from@1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "result": result,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    indexed = result["indexed"]
    cartesian = result["cartesian"]
    print(
        f"{result['rows']} x {result['rows']} indexed: "
        f"update {indexed['update']['seconds']}s, delete {indexed['delete']['seconds']}s"
    )
    print(
        f"{cartesian['rows']} x {cartesian['rows']} cartesian: "
        f"update {cartesian['update']['seconds']}s, delete {cartesian['delete']['seconds']}s"
    )
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
