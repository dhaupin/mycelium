"""Paired transaction commit benchmark for the write lanes.

Runs the same bulk-insert and point-update transactions in two source trees
(baseline and candidate) in alternating order, so a shared-host timing drift
cannot favour one tree. Only standard library code runs in the parent; each
worker imports ``mycelium`` from its own tree.

Usage:
    python -m experiments.txn_commit_speed \
      --baseline-root ../engine-base-152 --candidate-root . \
      --rounds 5 --out labs/data/txn_commit_t452_gcfv8.json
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

SCHEMA = "mycelium-txn-commit-speed@1"


def _rows(rows: int):
    categories = 6
    names = ("alpha", "beta", "gamma", "delta", "epsilon", "zeta")
    return [
        (
            index,
            names[index % categories],
            round(1.0 + (index % 997) * 0.25, 2),
            (index * 7 + index % 11) % 100,
            f"item-{index:07d}",
        )
        for index in range(rows)
    ]


def _digest(session, sql: str) -> str:
    digest = hashlib.sha256()
    for row in session.query(sql).rows:
        digest.update(repr(row).encode("utf-8"))
    return digest.hexdigest()


def _bulk(session, rows, insert: str, batch: int, batched: bool) -> dict:
    session.execute("BEGIN")
    started = time.perf_counter()
    if batched:
        head, _, tail = insert.partition("VALUES")
        tail = tail.strip()
        text = head + "VALUES " + ", ".join([tail] * batch)
        for start in range(0, len(rows), batch):
            part = rows[start : start + batch]
            session.execute(text, params=[value for row in part for value in row])
    else:
        for row in rows:
            session.execute(insert, row)
    staged = time.perf_counter()
    session.execute("COMMIT")
    committed = time.perf_counter()
    return {
        "stage_ms": round((staged - started) * 1000.0, 3),
        "commit_ms": round((committed - staged) * 1000.0, 3),
        "total_ms": round((committed - started) * 1000.0, 3),
        "rows_per_s": round(len(rows) / (committed - started), 1),
        "digest": _digest(
            session,
            "SELECT id, category, price, qty, name FROM items ORDER BY id",
        ),
    }


def _txn100(session, rows: int, updates: int, blocks: int, data) -> dict:
    session.execute("BEGIN")
    for start in range(0, rows, 1000):
        part = data[start : start + 1000]
        text = (
            "INSERT INTO items (id, category, price, qty, name) VALUES "
            + ", ".join(["(?, ?, ?, ?, ?)"] * len(part))
        )
        session.execute(text, params=[value for row in part for value in row])
    session.execute("COMMIT")
    session.execute("CREATE INDEX items_price_idx ON items (price)")
    session.execute("CREATE INDEX items_category_idx ON items (category)")
    samples = []
    commits = []
    sql = "UPDATE items SET price = price + 1.0 WHERE id = $1"
    for block in range(blocks):
        session.execute("BEGIN")
        started = time.perf_counter()
        for offset in range(updates):
            key = (block * updates + offset * 13) % rows + 1
            session.execute(sql, params=[key])
        staged = time.perf_counter()
        session.execute("COMMIT")
        committed = time.perf_counter()
        samples.append((committed - started) * 1000.0)
        commits.append((committed - staged) * 1000.0)
    return {
        "txn_ms": [round(value, 3) for value in samples],
        "commit_ms": [round(value, 3) for value in commits],
        "median_txn_ms": round(statistics.median(samples), 3),
        "median_commit_ms": round(statistics.median(commits), 3),
        "digest": _digest(
            session,
            "SELECT id, price, name FROM items ORDER BY id",
        ),
    }


def _worker(rows: int, batch: int, updates: int, blocks: int) -> dict:
    from mycelium_ext.connectors import get_connector

    results = {}
    data = _rows(rows)
    with tempfile.TemporaryDirectory(prefix="mycelium-txn-speed-") as td:
        root = pathlib.Path(td)
        schema = (
            "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
            "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
        )
        insert = (
            "INSERT INTO items (id, category, price, qty, name) "
            "VALUES (?, ?, ?, ?, ?)"
        )
        for name, batched in (("bulk_insert", False), ("bulk_insert_batch", True)):
            session = get_connector("embedded").connect(root / f"{name}.npz", dim=4)
            try:
                session.execute(schema)
                results[name] = _bulk(session, data, insert, batch, batched)
            finally:
                session.close()
        session = get_connector("embedded").connect(root / "txn_100.npz", dim=4)
        try:
            session.execute(schema)
            results["txn_100"] = _txn100(session, rows, updates, blocks, data)
        finally:
            session.close()
    return results


def _run_worker(root: pathlib.Path, rows: int, batch: int, updates: int, blocks: int) -> dict:
    script = pathlib.Path(__file__).resolve()
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        str(root) if not existing else str(root) + os.pathsep + existing
    )
    completed = subprocess.run(
        [
            sys.executable,
            str(script),
            "--worker",
            "--rows",
            str(rows),
            "--batch",
            str(batch),
            "--updates",
            str(updates),
            "--blocks",
            str(blocks),
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    for line in reversed(completed.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise RuntimeError(completed.stdout + completed.stderr)


def _summary(values: list[float]) -> dict:
    return {
        "median": round(statistics.median(values), 3),
        "min": round(min(values), 3),
        "max": round(max(values), 3),
        "values": [round(value, 3) for value in values],
    }


def _worker_cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--rows", type=int, required=True)
    parser.add_argument("--batch", type=int, required=True)
    parser.add_argument("--updates", type=int, required=True)
    parser.add_argument("--blocks", type=int, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(_worker(args.rows, args.batch, args.updates, args.blocks)))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--worker" in argv:
        return _worker_cli(argv)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", type=pathlib.Path, required=True)
    parser.add_argument("--candidate-root", type=pathlib.Path, required=True)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--batch", type=int, default=1000)
    parser.add_argument("--updates", type=int, default=100)
    parser.add_argument("--blocks", type=int, default=20)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--out", type=pathlib.Path, default=None)
    args = parser.parse_args(argv)
    baseline = args.baseline_root.resolve()
    candidate = args.candidate_root.resolve()
    rounds = []
    for index in range(args.rounds):
        order = (("baseline", baseline), ("candidate", candidate))
        if index % 2:
            order = tuple(reversed(order))
        record = {"round": index + 1, "order": [name for name, _ in order]}
        for name, root in order:
            record[name] = _run_worker(
                root, args.rows, args.batch, args.updates, args.blocks
            )
        rounds.append(record)
        print(
            f"round {index + 1}: "
            + ", ".join(
                f"{name}="
                + "/".join(
                    f"{item:.2f}"
                    for item in (
                        record[name]["bulk_insert"]["commit_ms"],
                        record[name]["bulk_insert_batch"]["commit_ms"],
                        record[name]["txn_100"]["median_txn_ms"],
                    )
                )
                for name in ("baseline", "candidate")
            )
        )
    metrics = {}
    for workload in ("bulk_insert", "bulk_insert_batch", "txn_100"):
        keys = (
            ("stage_ms", "commit_ms", "total_ms", "rows_per_s")
            if workload.startswith("bulk_insert")
            else ("median_txn_ms", "median_commit_ms")
        )
        metrics[workload] = {}
        for name in ("baseline", "candidate"):
            metrics[workload][name] = {
                key: _summary([record[name][workload][key] for record in rounds])
                for key in keys
            }
        for key in keys:
            base = metrics[workload]["baseline"][key]["median"]
            cand = metrics[workload]["candidate"][key]["median"]
            if key == "rows_per_s":
                metrics[workload][f"speedup_{key}"] = (
                    round(cand / base, 3) if base else None
                )
            else:
                metrics[workload][f"speedup_{key}"] = (
                    round(base / cand, 3) if cand else None
                )
        metrics[workload]["digests_agree"] = all(
            record["baseline"][workload]["digest"]
            == record["candidate"][workload]["digest"]
            for record in rounds
        )
    receipt = {
        "schema": SCHEMA,
        "baseline_root": str(baseline),
        "candidate_root": str(candidate),
        "rows": args.rows,
        "batch": args.batch,
        "updates": args.updates,
        "blocks": args.blocks,
        "rounds": rounds,
        "metrics": metrics,
        "notes": (
            "Shared host: use the alternating-round medians and ranges, not a "
            "single run. Digests are checked per round."
        ),
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(metrics, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
