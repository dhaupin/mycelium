"""Point-UPDATE fast path against the general path, measured in one process.

The 1v1 harness runs 200 updates per pass, which is too few to resolve a
ten-microsecond difference. This probe builds one table, copies it per variant,
and alternates blocks of updates so both paths see identical data and the same
host conditions.

    python -m experiments.sql_point_update --rows 100000 --ops 1000 --blocks 5
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import shutil
import statistics
import tempfile
import time

RECEIPT = pathlib.Path("labs/data/sql_point_update_t394.json")
SQL = "UPDATE items SET price = price + 1.0 WHERE id = $1"


def build(path: pathlib.Path, rows: int) -> None:
    from mycelium_ext.connectors import get_connector

    path.parent.mkdir(parents=True, exist_ok=True)
    session = get_connector("embedded").connect(path, dim=4)
    try:
        session.execute(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
            "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
        )
        session.execute("CREATE INDEX items_price_idx ON items (price)")
        step = 1000
        for start in range(0, rows, step):
            values = ", ".join(
                f"({index}, 'cat-{index % 20:02d}', {index * 0.5}, "
                f"{index % 7}, 'name-{index}')"
                for index in range(start, min(start + step, rows))
            )
            session.execute(
                "INSERT INTO items (id, category, price, qty, name) VALUES " + values
            )
    finally:
        session.close()


def measure(path: pathlib.Path, ops: int, blocks: int, fast: bool) -> dict:
    from mycelium_ext.connectors import get_connector

    session = get_connector("embedded").connect(path, dim=4)
    try:
        if not fast:
            session.engine._point_key_row = lambda *args, **options: None
        samples = []
        for block in range(blocks):
            keys = [(block * 7 + index * 13) % (ops * 4) + 1 for index in range(ops)]
            session.execute("BEGIN")
            started = time.perf_counter()
            for key in keys:
                session.execute(SQL, params=[int(key)])
            session.execute("COMMIT")
            samples.append((time.perf_counter() - started) / ops * 1e6)
        digest = hashlib.sha256()
        for row in session.query(
            "SELECT id, price, name FROM items ORDER BY id"
        ).rows:
            digest.update(repr(row).encode("utf-8"))
    finally:
        session.close()
    return {
        "fast_path": fast,
        "ops_per_block": ops,
        "blocks": blocks,
        "us_per_op_min": min(samples),
        "us_per_op_median": statistics.median(samples),
        "us_per_op_max": max(samples),
        "samples_us": samples,
        "digest": digest.hexdigest(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--ops", type=int, default=1000)
    parser.add_argument("--blocks", type=int, default=5)
    parser.add_argument("--out", type=pathlib.Path, default=RECEIPT)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as workdir:
        root = pathlib.Path(workdir)
        base = root / "base.npz"
        build(base, args.rows)
        results = {}
        for name, fast in (("fast", True), ("general", False)):
            candidate = root / f"{name}.npz"
            for source in root.glob(base.name + "*"):
                suffix = source.name[len(base.name) :]
                shutil.copyfile(source, candidate.with_name(candidate.name + suffix))
            results[name] = measure(candidate, args.ops, args.blocks, fast)
        rows = args.rows
    baseline = results["general"]["us_per_op_median"]
    receipt = {
        "schema": "mycelium-sql-point-update@1",
        "sql": SQL,
        "rows": rows,
        "fast": results["fast"],
        "general": results["general"],
        "speedup": baseline / results["fast"]["us_per_op_median"],
        "digests_agree": results["fast"]["digest"] == results["general"]["digest"],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(
        f"rows {rows}: fast {results['fast']['us_per_op_median']:.2f} us/op, "
        f"general {baseline:.2f} us/op, "
        f"{receipt['speedup']:.2f}x, digests_agree={receipt['digests_agree']}"
    )
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
