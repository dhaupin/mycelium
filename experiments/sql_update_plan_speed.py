"""Compiled point-UPDATE plan against the general executor path, in one process.

Two identical copies of a large table are opened at the same time. Each block
sends the same point updates to both, alternating their order, and records the
whole transaction, the UPDATE loop, and the commit separately. Disabling
``Engine._point_update_plan`` keeps the earlier fast key lookup (T394) and the
general UPDATE machinery, so the comparison isolates the compiled plan.

    python -m experiments.sql_update_plan_speed --rows 100000 --ops 1000 --blocks 5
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

RECEIPT = pathlib.Path("labs/data/sql_point_update_t449_h3p8p.json")
SQL = "UPDATE items SET price = price + 1.0 WHERE id = ?"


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
        for start in range(0, rows, 2000):
            values = ", ".join(
                f"({index}, 'cat-{index % 20:02d}', {index * 0.5}, {index % 7}, "
                f"'name-{index}')"
                for index in range(start, min(start + 2000, rows))
            )
            session.execute(
                "INSERT INTO items (id, category, price, qty, name) VALUES " + values
            )
    finally:
        session.close()


def _copy_store(base: pathlib.Path, target: pathlib.Path) -> None:
    for source in base.parent.glob(base.name + "*"):
        suffix = source.name[len(base.name) :]
        shutil.copyfile(source, target.with_name(target.name + suffix))


def _digest(session) -> str:
    digest = hashlib.sha256()
    for row in session.query(
        "SELECT id, price, name FROM items ORDER BY id"
    ).rows:
        digest.update(repr(row).encode("utf-8"))
    return digest.hexdigest()


def measure(root: pathlib.Path, rows: int, ops: int, blocks: int) -> dict:
    from mycelium_ext.connectors import get_connector

    base = root / "base.npz"
    build(base, rows)
    general_path = root / "general.npz"
    fast_path = root / "fast.npz"
    _copy_store(base, general_path)
    _copy_store(base, fast_path)
    general = get_connector("embedded").connect(general_path, dim=4)
    fast = get_connector("embedded").connect(fast_path, dim=4)
    general.engine._point_update_plan = lambda *args, **options: None

    samples = {
        "general": {"total_ms": [], "execute_ms": [], "commit_ms": []},
        "fast": {"total_ms": [], "execute_ms": [], "commit_ms": []},
    }
    try:
        # Equal warmup on both copies keeps their final rows identical without
        # charging the first-plan compile or cold caches to the measured set.
        for session in (general, fast):
            session.execute("BEGIN")
            for offset in range(100):
                session.execute(SQL, params=[(offset * 13) % rows + 1])
            session.execute("COMMIT")
        for block in range(blocks):
            keys = [
                ((block * 7 + index * 13) % (ops * 4)) % rows + 1
                for index in range(ops)
            ]
            order = (
                (("general", general), ("fast", fast))
                if block % 2 == 0
                else (("fast", fast), ("general", general))
            )
            for name, session in order:
                started = time.perf_counter()
                session.execute("BEGIN")
                execute_started = time.perf_counter()
                for key in keys:
                    session.execute(SQL, params=[int(key)])
                execute_ended = time.perf_counter()
                session.execute("COMMIT")
                ended = time.perf_counter()
                samples[name]["total_ms"].append((ended - started) * 1000.0)
                samples[name]["execute_ms"].append(
                    (execute_ended - execute_started) * 1000.0
                )
                samples[name]["commit_ms"].append((ended - execute_ended) * 1000.0)
        digests = {"general": _digest(general), "fast": _digest(fast)}
    finally:
        general.close()
        fast.close()

    summary = {}
    for name, values in samples.items():
        summary[name] = {
            "us_per_op_median": round(
                statistics.median(values["total_ms"]) * 1000.0 / ops, 2
            ),
            "us_per_op_min": round(min(values["total_ms"]) * 1000.0 / ops, 2),
            "execute_us_per_op_median": round(
                statistics.median(values["execute_ms"]) * 1000.0 / ops, 2
            ),
            "commit_us_per_op_median": round(
                statistics.median(values["commit_ms"]) * 1000.0 / ops, 2
            ),
            "samples": {
                key: [round(value, 3) for value in series]
                for key, series in values.items()
            },
        }
    return {
        "rows": rows,
        "ops_per_block": ops,
        "blocks": blocks,
        "sql": SQL,
        "results": summary,
        "digests": digests,
        "digests_agree": digests["general"] == digests["fast"],
        "execute_speedup_median": round(
            summary["general"]["execute_us_per_op_median"]
            / summary["fast"]["execute_us_per_op_median"],
            2,
        ),
        "total_speedup_median": round(
            summary["general"]["us_per_op_median"]
            / summary["fast"]["us_per_op_median"],
            2,
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--ops", type=int, default=1000)
    parser.add_argument("--blocks", type=int, default=5)
    parser.add_argument("--out", type=pathlib.Path, default=RECEIPT)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as workdir:
        receipt = {
            "schema": "mycelium-sql-update-plan@1",
            **measure(pathlib.Path(workdir), args.rows, args.ops, args.blocks),
        }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    fast = receipt["results"]["fast"]
    general = receipt["results"]["general"]
    print(
        f"rows {receipt['rows']}: execute {general['execute_us_per_op_median']:.2f} "
        f"-> {fast['execute_us_per_op_median']:.2f} us/op "
        f"({receipt['execute_speedup_median']:.2f}x), total "
        f"{general['us_per_op_median']:.2f} -> {fast['us_per_op_median']:.2f} us/op "
        f"({receipt['total_speedup_median']:.2f}x), "
        f"digests_agree={receipt['digests_agree']}"
    )
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
