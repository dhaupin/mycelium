"""Split the SQL write lanes into their parts.

`bulk_insert` is the row-at-a-time floor and `bulk_insert_batch` the batch API.
This probe times both and then profiles one batch, so a format change is judged
by where the time actually goes rather than by the shape of the code.
"""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import pathlib
import pstats
import shutil
import tempfile
import time

CATEGORIES = 6
NAMES = ("alpha", "beta", "gamma", "delta", "epsilon", "zeta")


def make_rows(rows: int, seed: int = 7):
    import random

    rng = random.Random(seed)
    return [
        (
            index,
            NAMES[index % CATEGORIES],
            round(1.0 + (index % 997) * 0.25, 2),
            (index * 7 + rng.randrange(11)) % 100,
            f"item-{index:07d}",
        )
        for index in range(rows)
    ]


def make_vector_rows(rows: int, dim: int):
    return [
        (
            index,
            f"item-{index:07d}",
            [((index + step) % 97) / 97.0 for step in range(dim)],
        )
        for index in range(rows)
    ]


def run(root: pathlib.Path, rows: int, batch: int, vector_dim: int = 0) -> dict:
    from mycelium_ext.connectors import get_connector

    shutil.rmtree(root, ignore_errors=True)
    session = get_connector("embedded").connect(root / "w.npz", dim=vector_dim or 4)
    try:
        if vector_dim:
            session.execute(
                "CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
                "embedding BLOB)"
            )
            payload = make_vector_rows(rows, vector_dim)
            insert = "INSERT INTO items (id, name, embedding) VALUES (?, ?, ?)"
        else:
            session.execute(
                "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
                "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
            )
            payload = make_rows(rows)
            insert = (
                "INSERT INTO items (id, category, price, qty, name) "
                "VALUES (?, ?, ?, ?, ?)"
            )
        head, _, tail = insert.partition("VALUES")
        tail = tail.strip()

        started = time.perf_counter()
        session.begin()
        for values in payload:
            session.execute(insert, values)
        session.commit()
        one_by_one = time.perf_counter() - started

        def insert_many(batch_rows):
            part = payload[batch_rows : batch_rows + batch]
            text = head + "VALUES " + ", ".join([tail] * len(part))
            session.execute(text, params=[value for row in part for value in row])

        session.execute("DELETE FROM items")
        session.commit()
        started = time.perf_counter()
        session.begin()
        for start in range(0, rows, batch):
            insert_many(start)
        session.commit()
        batched = time.perf_counter() - started

        session.execute("DELETE FROM items")
        session.commit()
        profile = cProfile.Profile()
        session.begin()
        profile.enable()
        for start in range(0, rows, batch):
            insert_many(start)
        profile.disable()
        session.commit()
        stats = io.StringIO()
        pstats.Stats(profile, stream=stats).sort_stats("tottime").print_stats(12)
        return {
            "rows": rows,
            "batch": batch,
            "vector_dim": vector_dim,
            "bulk_insert": {
                "wall_s": round(one_by_one, 3),
                "rows_per_s": round(rows / one_by_one, 1),
            },
            "bulk_insert_batch": {
                "wall_s": round(batched, 3),
                "rows_per_s": round(rows / batched, 1),
            },
            "profile": stats.getvalue(),
        }
    finally:
        session.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=20000)
    parser.add_argument("--batch", type=int, default=1000)
    parser.add_argument(
        "--vector-dim",
        type=int,
        default=0,
        help="insert rows with this many float dims instead of scalar columns",
    )
    parser.add_argument("--root", default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    root = pathlib.Path(args.root or tempfile.mkdtemp(prefix="mycelium-sql-write-"))
    report = {
        "schema": "mycelium-sql-write-lanes@1",
        **run(root, args.rows, args.batch, args.vector_dim),
    }
    if args.out:
        pathlib.Path(args.out).write_text(json.dumps(report, indent=2) + "\n")
    print(
        f"rows={report['rows']} batch={report['batch']} dim={report['vector_dim']} "
        f"bulk_insert={report['bulk_insert']['rows_per_s']} rows/s "
        f"bulk_insert_batch={report['bulk_insert_batch']['rows_per_s']} rows/s"
    )
    print(report["profile"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
