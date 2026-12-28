"""Paired write-lane benchmark for the compiled INSERT fast path.

Each worker builds the same 100k-row scalar table and times the row-at-a-time
INSERT and the multi-row batch INSERT. The parent alternates baseline and
candidate processes in one round so host noise affects both trees.

    python -m experiments.sql_insert_fast_speed \
      --baseline-tree ../engine-base-152 --candidate-tree . --rounds 7 \
      --out labs/data/sql_insert_fast_t451_s5fcq.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import statistics
import subprocess
import sys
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


def _digest(session) -> str:
    digest = hashlib.sha256()
    for row in session.query(
        "SELECT id, category, price, qty, name FROM items ORDER BY id"
    ).rows:
        digest.update(repr(tuple(row)).encode("utf-8"))
    return digest.hexdigest()


def worker(args) -> dict:
    from mycelium_ext.connectors import get_connector

    with tempfile.TemporaryDirectory() as workdir:
        root = pathlib.Path(workdir) / "w.npz"
        session = get_connector("embedded").connect(root, dim=4)
        try:
            session.execute(
                "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
                "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
            )
            payload = make_rows(args.rows)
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
            single_digest = _digest(session)
            single_count = session.query("SELECT count(*) FROM items").rows[0][0]

            session.execute("DELETE FROM items")
            session.commit()

            def insert_many(start):
                part = payload[start : start + args.batch]
                text = head + "VALUES " + ", ".join([tail] * len(part))
                session.execute(
                    text, params=[value for row in part for value in row]
                )

            started = time.perf_counter()
            session.begin()
            for start in range(0, args.rows, args.batch):
                insert_many(start)
            session.commit()
            batched = time.perf_counter() - started
            batch_digest = _digest(session)
            batch_count = session.query("SELECT count(*) FROM items").rows[0][0]
            return {
                "rows": args.rows,
                "batch": args.batch,
                "bulk_insert": {
                    "wall_s": round(one_by_one, 6),
                    "rows_per_s": round(args.rows / one_by_one, 1),
                    "digest": single_digest,
                    "count": single_count,
                },
                "bulk_insert_batch": {
                    "wall_s": round(batched, 6),
                    "rows_per_s": round(args.rows / batched, 1),
                    "digest": batch_digest,
                    "count": batch_count,
                },
            }
        finally:
            session.close()


def _run_worker(tree: pathlib.Path, args) -> dict:
    env = dict(
        __import__("os").environ,
        PYTHONPATH=f"{tree}:/workspace/chats/082a3af6c60337dfb75df414/.pydeps",
    )
    completed = subprocess.run(
        [
            sys.executable,
            str(pathlib.Path(__file__).resolve()),
            "--worker",
            "--rows",
            str(args.rows),
            "--batch",
            str(args.batch),
        ],
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(completed.stdout)


def _summary(values):
    return {
        "median": round(statistics.median(values), 1),
        "min": round(min(values), 1),
        "max": round(max(values), 1),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--batch", type=int, default=1_000)
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--baseline-tree", type=pathlib.Path)
    parser.add_argument("--candidate-tree", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args)))
        return 0
    if args.baseline_tree is None or args.candidate_tree is None:
        parser.error("--baseline-tree and --candidate-tree are required")
    baseline_tree = args.baseline_tree.resolve()
    candidate_tree = args.candidate_tree.resolve()
    runs = {"baseline": [], "candidate": []}
    for round_index in range(args.rounds):
        order = (
            ("baseline", baseline_tree),
            ("candidate", candidate_tree),
        )
        if round_index % 2:
            order = order[::-1]
        for label, tree in order:
            result = _run_worker(tree, args)
            result["round"] = round_index
            runs[label].append(result)
    receipt = {
        "schema": "mycelium-sql-insert-fast-paired@1",
        "rows": args.rows,
        "batch": args.batch,
        "rounds": args.rounds,
        "order": "alternating baseline/candidate",
        "runs": runs,
        "medians": {
            label: {
                lane: _summary([run[lane]["rows_per_s"] for run in items])
                for lane in ("bulk_insert", "bulk_insert_batch")
            }
            for label, items in runs.items()
        },
        "speedup_median": {
            lane: round(
                statistics.median(
                    [run[lane]["rows_per_s"] for run in runs["candidate"]]
                )
                / statistics.median(
                    [run[lane]["rows_per_s"] for run in runs["baseline"]]
                ),
                3,
            )
            for lane in ("bulk_insert", "bulk_insert_batch")
        },
        "digests_match": {
            lane: all(
                run[lane]["digest"] == runs["baseline"][0][lane]["digest"]
                and run[lane]["count"] == args.rows
                for label in ("baseline", "candidate")
                for run in runs[label]
            )
            for lane in ("bulk_insert", "bulk_insert_batch")
        },
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(json.dumps(receipt["medians"], sort_keys=True))
    print(json.dumps(receipt["speedup_median"], sort_keys=True))
    print(json.dumps(receipt["digests_match"], sort_keys=True))
    return 0 if all(receipt["digests_match"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
