"""Paired benchmark for compiled payload-filter specialization (T460).

Parent mode alternates baseline and candidate worker processes so both trees
see the same shared-host noise. Worker mode runs one workload in one tree and
prints one JSON object.

- ``direct``: deterministic 20k payloads, predicate throughput for scalar
  equality, multi-operator ranges, membership, combined fields, and OR.
- ``sql``: deterministic 40k-row embedded SQL table, pushed-filter scan shapes
  that pass through ``compile_where``, with result digests.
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

DIRECT_ROWS = 20_000
DIRECT_REPEATS = 5
SQL_ROWS = 40_000
SQL_REPEATS = 4
ROUNDS = 6

DIRECT_SHAPES = {
    "range_n": {"n": {"$gte": 500, "$lt": 900}},
    "range_tenant_n": {"tenant": "t7", "n": {"$gte": 500, "$lt": 900}},
    "eq_n": {"n": 500},
    "in_n": {"n": {"$in": [0, 1, 2, 3, 4, 5]}},
    "range_ne": {"score": {"$gte": 20, "$lt": 80, "$ne": 50}},
    "or_range": {
        "$or": [
            {"n": {"$gte": 500, "$lt": 600}},
            {"tenant": "t7"},
        ]
    },
}

SQL_QUERIES = {
    "scan_range": "SELECT id, n FROM docs WHERE n >= 500 AND n < 900",
    "scan_tenant_range": "SELECT id, n FROM docs WHERE n < 500 AND tenant = 't7'",
    "scan_like_prefix": "SELECT id, n FROM docs WHERE s LIKE 'name01%'",
    "count_range": "SELECT count(*) FROM docs WHERE n >= 500 AND n < 900",
    "count_tenant_range": "SELECT count(*) FROM docs WHERE n < 500 AND tenant = 't7'",
}


def _pydeps() -> str:
    return str(pathlib.Path(__file__).resolve().parent.parent.parent / ".pydeps")


def _payloads():
    return [
        {
            "tenant": f"t{index % 20}",
            "n": index % 1000,
            "score": index % 100,
            "s": f"name{index % 1000:04d}",
        }
        for index in range(DIRECT_ROWS)
    ]


def _direct_worker() -> dict:
    from mycelium.filters import compile_where

    payloads = _payloads()
    metrics = {}
    counts = {}
    for name, where in DIRECT_SHAPES.items():
        predicate = compile_where(where)
        count = sum(1 for payload in payloads if predicate(payload))
        counts[name] = count
        samples = []
        for _ in range(DIRECT_REPEATS):
            started = time.process_time()
            total = 0
            for payload in payloads:
                if predicate(payload):
                    total += 1
            samples.append((time.process_time() - started) * 1000.0)
            assert total == count
        metrics[name + "_ms"] = round(statistics.median(samples), 4)
    digest = hashlib.sha256(repr(counts).encode("utf-8")).hexdigest()[:16]
    return {**metrics, "counts_digest": digest}


def _sql_worker() -> dict:
    from mycelium_ext.connectors import get_connector

    workdir = pathlib.Path(tempfile.mkdtemp(prefix="mycelium-t460-sql-"))
    try:
        session = get_connector("embedded").connect(workdir / "db.npz", dim=2)
        try:
            session.execute(
                "CREATE TABLE docs (id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, "
                "n INTEGER NOT NULL, price REAL NOT NULL, s TEXT NOT NULL)"
            )
            session.execute("CREATE INDEX docs_n_idx ON docs (n)")
            for start in range(0, SQL_ROWS, 1000):
                values = ", ".join(
                    f"({index}, 't{index % 20}', {index % 1000}, "
                    f"{index * 0.25}, 'name{index % 1000:04d}')"
                    for index in range(start, start + 1000)
                )
                session.execute(
                    "INSERT INTO docs (id, tenant, n, price, s) VALUES " + values
                )
            metrics = {}
            results = {}
            for name, sql in SQL_QUERIES.items():
                rows = session.query(sql).rows
                results[name] = hashlib.sha256(repr(rows).encode("utf-8")).hexdigest()[:16]
                samples = []
                for _ in range(SQL_REPEATS):
                    started = time.perf_counter()
                    repeated = session.query(sql).rows
                    samples.append((time.perf_counter() - started) * 1000.0)
                    assert repeated == rows
                metrics[name + "_ms"] = round(statistics.median(samples), 4)
            digest = hashlib.sha256(repr(results).encode("utf-8")).hexdigest()[:16]
            return {**metrics, "query_digest": digest}
        finally:
            session.close()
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
    rounds: int,
) -> dict:
    records = []
    for trial in range(rounds):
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
    metric_names = [
        key
        for key in base_runs[0]
        if key.endswith("_ms")
    ]
    summary = {}
    for metric in metric_names:
        base_values = [run[metric] for run in base_runs]
        cand_values = [run[metric] for run in cand_runs]
        base_median = statistics.median(base_values)
        cand_median = statistics.median(cand_values)
        summary[metric] = {
            "baseline_samples": base_values,
            "candidate_samples": cand_values,
            "baseline_median": round(base_median, 4),
            "candidate_median": round(cand_median, 4),
            "speedup": round(base_median / cand_median, 3)
            if cand_median
            else None,
            "baseline_range": [min(base_values), max(base_values)],
            "candidate_range": [min(cand_values), max(cand_values)],
        }
    checks = {}
    for key in ("counts_digest", "query_digest"):
        values = {run.get(key) for run in base_runs + cand_runs if key in run}
        if values:
            checks[key] = sorted(values)
    return {
        "rounds": rounds,
        "records": records,
        "summary": summary,
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", choices=("direct", "sql"))
    parser.add_argument("--baseline-source", type=pathlib.Path)
    parser.add_argument("--candidate-source", type=pathlib.Path)
    parser.add_argument("--rounds", type=int, default=ROUNDS)
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(_worker(args.worker)))
        return 0
    if args.baseline_source is None or args.candidate_source is None:
        raise SystemExit("--baseline-source and --candidate-source are required")
    baseline = args.baseline_source.resolve()
    candidate = args.candidate_source.resolve()
    receipt = {
        "schema": "mycelium-filter-compile-speed@1",
        "task": "T460-PERF-0PBFP",
        "baseline": str(baseline),
        "candidate": str(candidate),
        "direct": _paired(baseline, candidate, "direct", args.rounds),
        "sql": _paired(baseline, candidate, "sql", args.rounds),
    }
    text = json.dumps(receipt, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
