"""Ordered-page cost, measured interleaved so host noise cannot pick the winner.

    python -m experiments.sql_order_page_cost --out labs/data/sql_order_page_cost.json

Builds one 100k-row table, then runs every query shape in round-robin order and
reports the median and p10 of each shape's wall time.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import tempfile
import time

RECEIPT = pathlib.Path("labs/data/sql_order_page_cost.json")
ROWS = 100_000
SHAPES = {
    "range_page": (
        "SELECT id, price, name FROM items WHERE price >= ? "
        "ORDER BY price DESC, id ASC LIMIT 10",
        [100.0],
    ),
    "range_page_1": (
        "SELECT id, price, name FROM items WHERE price >= ? "
        "ORDER BY price DESC, id ASC LIMIT 1",
        [100.0],
    ),
    "no_where_page": (
        "SELECT id, price, name FROM items ORDER BY price DESC, id ASC LIMIT 10",
        None,
    ),
    "between_page": (
        "SELECT id, price, name FROM items WHERE price >= ? AND price < ? "
        "ORDER BY price ASC, id ASC LIMIT 10",
        [100.0, 400.0],
    ),
    "offset_page": (
        "SELECT id, price, name FROM items WHERE price >= ? "
        "ORDER BY price DESC, id ASC LIMIT 10 OFFSET 100",
        [100.0],
    ),
    "residual_page": (
        "SELECT id, price, name FROM items WHERE price >= ? AND qty = 3 "
        "ORDER BY price DESC, id ASC LIMIT 10",
        [100.0],
    ),
    "key_tie_page": (
        "SELECT id, category, name FROM items WHERE qty >= ? "
        "ORDER BY qty DESC, id ASC LIMIT 10",
        [1],
    ),
}


def build(root: pathlib.Path) -> pathlib.Path:
    from mycelium_ext.connectors import get_connector

    path = root / "store.npz"
    session = get_connector("embedded").connect(path, dim=4)
    try:
        session.execute(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
            "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
        )
        session.execute("CREATE INDEX items_price_idx ON items (price)")
        for start in range(0, ROWS, 1000):
            values = ", ".join(
                f"({index}, 'cat-{index % 20:02d}', {index * 0.5}, {index % 7}, "
                f"'name-{index}')"
                for index in range(start, start + 1000)
            )
            session.execute(
                "INSERT INTO items (id, category, price, qty, name) VALUES " + values
            )
    finally:
        session.close()
    return path


def measure(path: pathlib.Path, rounds: int) -> dict:
    from mycelium_ext.connectors import get_connector

    session = get_connector("embedded").connect(path, dim=4)
    samples = {name: [] for name in SHAPES}
    try:
        for name, (sql, params) in SHAPES.items():
            for _ in range(5):
                list(session.query(sql, params=params).rows)
        for _ in range(rounds):
            for name, (sql, params) in SHAPES.items():
                started = time.perf_counter()
                rows = list(session.query(sql, params=params).rows)
                samples[name].append((time.perf_counter() - started) * 1e6)
                if not rows:
                    raise SystemExit(f"{name} returned no rows")
    finally:
        session.close()
    report = {}
    for name, values in samples.items():
        values.sort()
        report[name] = {
            "median_us": statistics.median(values),
            "p10_us": values[len(values) // 10],
            "min_us": values[0],
        }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=40)
    parser.add_argument("--out", type=pathlib.Path, default=RECEIPT)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as workdir:
        path = build(pathlib.Path(workdir))
        shapes = measure(path, args.rounds)
    receipt = {
        "schema": "mycelium-sql-order-page-cost@1",
        "rows": ROWS,
        "rounds": args.rounds,
        "shapes": {
            name: {"sql": SHAPES[name][0], **values}
            for name, values in shapes.items()
        },
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    for name, values in shapes.items():
        print(f"{name:16s} median {values['median_us']:7.1f} us  p10 {values['p10_us']:7.1f}")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
