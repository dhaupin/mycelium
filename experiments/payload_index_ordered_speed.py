"""Paired benchmark for deferred payload-index ordered replacement (T453).

Parent mode alternates baseline and candidate worker processes so both trees
see the same host noise. Worker mode runs one workload in one tree and prints
one JSON object. Workloads:

- ``direct``: 100k-row PayloadIndex, five 100-row scattered price updates,
  timing writes, first ordered read (materialization), and the total.
- ``sql``: 100k-row SQL table, 20 transactions of 100 point UPDATEs, then an
  ordered read. Reports transaction median, ordered-read time, and their sum.

Write-only and write+read numbers are both reported: a deferred ordered view
must not just move work outside a timer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

TRIALS_DIRECT = 5
TRIALS_SQL = 3
DIRECT_ROWS = 100_000
DIRECT_BLOCKS = 5
DIRECT_BATCH = 100
SQL_ROWS = 100_000
SQL_TXNS = 20
SQL_OPS = 100


def _pydeps() -> str:
    return str(
        pathlib.Path(__file__).resolve().parent.parent.parent / ".pydeps"
    )


def _digest_state(index) -> str:
    values_state = {
        field: sorted(
            (repr(value), tuple(sorted(keys)))
            for value, keys in values.items()
        )
        for field, values in sorted(index._values.items())
    }
    exists_state = {
        field: sorted(keys) for field, keys in sorted(index._exists.items())
    }
    ordered_state = {
        field: {kind: list(entries) for kind, entries in sorted(kinds.items())}
        for field, kinds in sorted(index._ordered.items())
    }
    payload = repr(
        (
            index.stats(),
            sorted(index._keys),
            values_state,
            exists_state,
            ordered_state,
        )
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def _make_payloads(rows: int):
    keys = [f"k{index:05d}" for index in range(rows)]
    payloads = [
        {
            "n": index % 97,
            "s": f"s{index % 29}",
            "price": round(index * 0.25, 2),
        }
        for index in range(rows)
    ]
    return keys, payloads


def _direct_worker() -> dict:
    from mycelium.payload_index import PayloadIndex

    keys, payloads = _make_payloads(DIRECT_ROWS)
    current = [dict(payload) for payload in payloads]
    index = PayloadIndex(keys, [dict(payload) for payload in payloads])
    batches = []
    for block in range(DIRECT_BLOCKS):
        items = []
        for step in range(DIRECT_BATCH):
            row = block * DIRECT_BATCH + step
            old = current[row]
            new = dict(old)
            new["price"] = round(old["price"] + 1.0 + block * 0.25, 2)
            current[row] = new
            items.append((keys[row], old, new))
        batches.append(items)
    started = time.process_time()
    for items in batches:
        index.replace_many_delta(
            ((key, old, new, ("price",)) for key, old, new in items)
        )
    write_ms = (time.process_time() - started) * 1000.0
    started = time.process_time()
    ordered = index._ordered
    materialize_ms = (time.process_time() - started) * 1000.0
    digest = hashlib.sha256(repr(ordered["price"]["number"]).encode()).hexdigest()[:16]
    rebuilt = PayloadIndex(keys, current)
    equivalent = (
        index.stats() == rebuilt.stats()
        and index._values == rebuilt._values
        and index._exists == rebuilt._exists
        and ordered == rebuilt._ordered
    )
    return {
        "write_ms": round(write_ms, 3),
        "materialize_ms": round(materialize_ms, 3),
        "total_ms": round(write_ms + materialize_ms, 3),
        "ordered_digest": digest,
        "equivalent": equivalent,
        "state_digest": _digest_state(index),
    }


def _sql_worker() -> dict:
    from mycelium_ext.connectors import get_connector

    workdir = pathlib.Path(tempfile.mkdtemp(prefix="mycelium-t453-sql-"))
    try:
        session = get_connector("embedded").connect(workdir / "db.npz", dim=4)
        try:
            session.execute(
                "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
                "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
            )
            session.execute("CREATE INDEX items_price_idx ON items (price)")
            for start in range(0, SQL_ROWS, 1000):
                values = ", ".join(
                    f"({index}, 'cat-{index % 20:02d}', {index * 0.5}, "
                    f"{index % 7}, 'name-{index}')"
                    for index in range(start, start + 1000)
                )
                session.execute(
                    "INSERT INTO items (id, category, price, qty, name) VALUES "
                    + values
                )
            update_sql = "UPDATE items SET price = price + 1.0 WHERE id = ?"
            latencies = []
            for txn in range(SQL_TXNS):
                started = time.perf_counter()
                session.execute("BEGIN")
                for offset in range(SQL_OPS):
                    key = (txn * SQL_OPS + offset) % SQL_ROWS
                    session.execute(update_sql, [key])
                session.execute("COMMIT")
                latencies.append((time.perf_counter() - started) * 1000.0)
            started = time.perf_counter()
            ordered_rows = session.query(
                "SELECT id, price FROM items ORDER BY price LIMIT 20"
            ).rows
            read_ms = (time.perf_counter() - started) * 1000.0
            summary = session.query("SELECT count(*), sum(price) FROM items").rows
            revisit = session.query(
                "SELECT id, price FROM items ORDER BY price LIMIT 20"
            ).rows
            digest = hashlib.sha256(
                repr((ordered_rows, summary, revisit)).encode()
            ).hexdigest()[:16]
        finally:
            session.close()
        return {
            "txn_median_ms": round(statistics.median(latencies), 3),
            "txn_total_ms": round(sum(latencies), 3),
            "ordered_read_ms": round(read_ms, 3),
            "total_ms": round(sum(latencies) + read_ms, 3),
            "digest": digest,
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _worker(mode: str) -> dict:
    if mode == "direct":
        return _direct_worker()
    if mode == "sql":
        return _sql_worker()
    raise SystemExit(f"unknown worker mode: {mode}")


def _run_worker(tree: pathlib.Path, mode: str) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{tree}:{_pydeps()}"
    completed = subprocess.run(
        [sys.executable, str(pathlib.Path(__file__).resolve()), "--worker", mode],
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=180,
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


def _paired(
    baseline: pathlib.Path,
    candidate: pathlib.Path,
    mode: str,
    trials: int,
    metrics: tuple[str, ...],
) -> dict:
    records = []
    for trial in range(trials):
        order = (
            [("baseline", baseline), ("candidate", candidate)]
            if trial % 2 == 0
            else [("candidate", candidate), ("baseline", baseline)]
        )
        record = {"trial": trial}
        for label, tree in order:
            record[label] = _run_worker(tree, mode)
        records.append(record)
    base_runs = [record["baseline"] for record in records]
    cand_runs = [record["candidate"] for record in records]
    summary = {}
    for metric in metrics:
        base_values = [run[metric] for run in base_runs]
        cand_values = [run[metric] for run in cand_runs]
        base_median = statistics.median(base_values)
        cand_median = statistics.median(cand_values)
        summary[metric] = {
            "baseline_samples": base_values,
            "candidate_samples": cand_values,
            "baseline_median": round(base_median, 3),
            "candidate_median": round(cand_median, 3),
            "speedup": round(base_median / cand_median, 3)
            if cand_median
            else None,
            "baseline_range": [min(base_values), max(base_values)],
            "candidate_range": [min(cand_values), max(cand_values)],
        }
    digests = {
        metric: sorted({run.get(metric) for run in base_runs + cand_runs})
        for metric in ("ordered_digest", "state_digest", "digest", "equivalent")
        if any(metric in run for run in base_runs + cand_runs)
    }
    return {
        "trials": trials,
        "records": records,
        "summary": summary,
        "checks": digests,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", choices=("direct", "sql"), default=None)
    parser.add_argument("--baseline", type=pathlib.Path, default=None)
    parser.add_argument("--candidate", type=pathlib.Path, default=None)
    parser.add_argument("--out", type=pathlib.Path, default=None)
    parser.add_argument("--trials-direct", type=int, default=TRIALS_DIRECT)
    parser.add_argument("--trials-sql", type=int, default=TRIALS_SQL)
    args = parser.parse_args()
    if args.worker is not None:
        print(json.dumps(_worker(args.worker), sort_keys=True))
        return 0
    baseline = args.baseline or pathlib.Path(
        "/workspace/chats/082a3af6c60337dfb75df414/engine-base-152"
    )
    candidate = args.candidate or pathlib.Path(__file__).resolve().parent.parent
    direct = _paired(
        baseline.resolve(),
        candidate.resolve(),
        "direct",
        args.trials_direct,
        ("write_ms", "materialize_ms", "total_ms"),
    )
    sql = _paired(
        baseline.resolve(),
        candidate.resolve(),
        "sql",
        args.trials_sql,
        ("txn_median_ms", "txn_total_ms", "ordered_read_ms", "total_ms"),
    )
    report = {
        "schema": "mycelium-payload-index-ordered-speed@1",
        "baseline": str(baseline.resolve()),
        "candidate": str(candidate.resolve()),
        "direct": direct,
        "sql": sql,
    }
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(json.dumps({"direct": direct["summary"], "sql": sql["summary"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
