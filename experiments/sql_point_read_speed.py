"""Paired point-read benchmark for the compiled primary-key SELECT path.

Each worker builds the same 100k-row table, then times repeated parameterized
point reads. The parent alternates baseline and candidate worker processes so
both trees see the same shared-host noise.

    python -m experiments.sql_point_read_speed \
      --baseline-tree ../engine-base-152 --candidate-tree . --rounds 5 \
      --out labs/data/sql_point_read_t454_ck65x.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import statistics
import subprocess
import sys
import tempfile
import time

SQL = "SELECT id, name, price FROM items WHERE id = $1"


def build_rows(rows: int):
    return [
        (
            index,
            f"cat-{index % 20:02d}",
            index * 0.5,
            index % 7,
            f"name-{index}",
        )
        for index in range(rows)
    ]


def worker(args) -> dict:
    from mycelium_ext.connectors import get_connector

    with tempfile.TemporaryDirectory() as workdir:
        path = pathlib.Path(workdir) / "read.npz"
        session = get_connector("embedded").connect(path, dim=4)
        try:
            session.execute(
                "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
                "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
            )
            session.execute("CREATE INDEX items_price_idx ON items (price)")
            payload = build_rows(args.rows)
            for start in range(0, args.rows, 1000):
                part = payload[start : start + 1000]
                text = (
                    "INSERT INTO items (id, category, price, qty, name) VALUES "
                    + ", ".join(
                        f"({row[0]}, '{row[1]}', {row[2]}, {row[3]}, '{row[4]}')"
                        for row in part
                    )
                )
                session.execute(text)
            keys = [
                (i * 7919 + 13) % args.rows + 1 for i in range(args.queries)
            ]
            latencies = []
            samples = []
            for _ in range(args.blocks):
                block = []
                for key in keys:
                    started = time.perf_counter_ns()
                    session.query(SQL, params=(int(key),)).rows
                    block.append((time.perf_counter_ns() - started) / 1000.0)
                latencies.extend(block)
                samples.append(statistics.median(block))
            digest = hashlib.sha256()
            for key in keys:
                result = session.query(SQL, params=(int(key),))
                digest.update(repr(tuple(result.rows)).encode("utf-8"))
            median = statistics.median(latencies)
            return {
                "samples_us": [round(value, 4) for value in samples],
                "median_us_per_query": round(median, 4),
                "min_us_per_query": round(min(latencies), 4),
                "max_us_per_query": round(max(latencies), 4),
                "ops_per_s": round(1_000_000 / median, 1),
                "digest": digest.hexdigest(),
            }
        finally:
            session.close()


def _run_worker(tree: pathlib.Path, args) -> dict:
    env = dict(
        os.environ,
        PYTHONPATH=f"{tree}:{pathlib.Path(__file__).resolve().parent.parent.parent / '.pydeps'}",
    )
    completed = subprocess.run(
        [
            sys.executable,
            str(pathlib.Path(__file__).resolve()),
            "--worker",
            "--rows",
            str(args.rows),
            "--queries",
            str(args.queries),
            "--blocks",
            str(args.blocks),
        ],
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(completed.stdout)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--queries", type=int, default=400)
    parser.add_argument("--blocks", type=int, default=5)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--baseline-tree", type=pathlib.Path)
    parser.add_argument("--candidate-tree", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path)
    parser.add_argument("--worker", action="store_true")
    args = parser.parse_args(argv)
    if args.worker:
        print(json.dumps(worker(args)))
        return 0
    if args.baseline_tree is None or args.candidate_tree is None:
        parser.error("--baseline-tree and --candidate-tree are required")
    baseline = args.baseline_tree.resolve()
    candidate = args.candidate_tree.resolve()
    rounds = []
    for index in range(args.rounds):
        order = (
            [("baseline", baseline), ("candidate", candidate)]
            if index % 2 == 0
            else [("candidate", candidate), ("baseline", baseline)]
        )
        record = {"round": index + 1}
        for label, tree in order:
            record[label] = _run_worker(tree, args)
        rounds.append(record)

    def values(label, key):
        return [item[label][key] for item in rounds]

    summary = {}
    for label in ("baseline", "candidate"):
        us = values(label, "median_us_per_query")
        summary[label] = {
            "median_us_per_query": round(statistics.median(us), 4),
            "min_us_per_query": round(min(us), 4),
            "max_us_per_query": round(max(us), 4),
            "median_ops_per_s": round(
                statistics.median(values(label, "ops_per_s")), 1
            ),
        }
    digests_equal = all(
        set(values("baseline", "digest")) == set(values("candidate", "digest"))
        for _ in [0]
    )
    receipt = {
        "schema": "mycelium-sql-point-read@1",
        "sql": SQL,
        "rows": args.rows,
        "queries": args.queries,
        "blocks": args.blocks,
        "rounds": args.rounds,
        "baseline_tree": str(baseline),
        "candidate_tree": str(candidate),
        "baseline": summary["baseline"],
        "candidate": summary["candidate"],
        "speedup": round(
            summary["baseline"]["median_us_per_query"]
            / summary["candidate"]["median_us_per_query"],
            3,
        ),
        "digests_equal": digests_equal,
        "runs": rounds,
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(receipt, indent=2) + "\n")
    print(
        f"rows={args.rows} point_get median: "
        f"baseline {summary['baseline']['median_us_per_query']:.3f} us, "
        f"candidate {summary['candidate']['median_us_per_query']:.3f} us, "
        f"{receipt['speedup']:.2f}x, digests_equal={digests_equal}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
