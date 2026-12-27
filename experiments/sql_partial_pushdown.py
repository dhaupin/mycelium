"""Measure SQL partial AND pushdown against a tree without it (T437).

A predicate whose conjuncts do not all translate used to run as a full scan. A
partial plan narrows that scan to the payload-index candidates of the conjuncts
that do translate, and the compiled predicate still guards every row. This
harness builds one deterministic corpus per worker, times the cases below, and
compares the candidate tree with a baseline worktree by alternating their order
each round. Every case carries a result digest, so matching digests prove the
answers did not change.

    PYTHONPATH=. python3 experiments/sql_partial_pushdown.py \\
        --count 50000 --rounds 3 --trials 3 \\
        --baseline-source ../sql-partial-base --candidate-source . \\
        --out labs/data/sql_partial_pushdown_t437.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-sql-partial-pushdown@1"
TENANTS = 50

CASES = (
    # A pushable conjunct beside one that cannot translate: the T437 case.
    (
        "partial_scan_page",
        "SELECT id, n, s FROM docs WHERE tenant = 't7' AND upper(s) <> '' "
        "ORDER BY id LIMIT 20",
    ),
    (
        "partial_count",
        "SELECT count(*) FROM docs WHERE tenant = 't7' AND upper(s) <> ''",
    ),
    (
        "partial_order_page",
        "SELECT id, n FROM docs WHERE tenant = 't7' AND n + 0 >= 0 "
        "ORDER BY n DESC, id LIMIT 10 OFFSET 5",
    ),
    # `n >= 10` keeps almost every row, so the selectivity rule drops the
    # partial filter and this stays a control on the plain ordered scan.
    (
        "wide_partial_order_page",
        "SELECT id, n FROM docs WHERE n >= 10 AND n + 0 >= 0 "
        "ORDER BY n DESC, id LIMIT 10 OFFSET 5",
    ),
    (
        "partial_distinct",
        "SELECT DISTINCT s FROM docs WHERE tenant = 't7' AND n * 1 >= 0 "
        "ORDER BY s LIMIT 3",
    ),
    # Controls: nothing to push down, or everything pushes down already.
    (
        "full_scan_count",
        "SELECT count(*) FROM docs WHERE upper(s) <> ''",
    ),
    (
        "pushed_count",
        "SELECT count(*) FROM docs WHERE tenant = 't7'",
    ),
)


def build(count: int, dim: int, root: Path):
    from mycelium import MyceliumDB
    from mycelium_ext.adapters.sql.catalog import Catalog
    from mycelium_ext.adapters.sql.executor import Engine

    db = MyceliumDB.open(
        root / "partial.npz",
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{number:06d}" for number in range(count)]
    vectors = [[1.0] * dim] * count
    payloads = [
        {"tenant": f"t{number % TENANTS}", "n": number, "s": f"s{number % 7}"}
        for number in range(count)
    ]
    db.put_many(keys, vectors, payloads)
    db.build_payload_index()
    catalog = Catalog.from_store(db, table="docs", key="id", vector="v")
    return db, Engine(db, catalog, dialect="postgres")


def digest(result) -> str:
    payload = json.dumps(
        {"tag": result.tag, "rows": [list(row) for row in result.rows]},
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def run_worker(count: int, dim: int, trials: int, repeats: int) -> dict:
    root = Path(tempfile.mkdtemp(prefix="sql-partial-"))
    try:
        db, engine = build(count, dim, root)
        results = {}
        for case, sql in CASES:
            samples = []
            result = None
            for _ in range(trials):
                started = time.perf_counter()
                for _ in range(repeats):
                    result = engine.execute(sql)
                samples.append((time.perf_counter() - started) * 1000.0 / repeats)
            plan = engine._last_plan or {}
            results[case] = {
                "sql": sql,
                "median_ms": round(statistics.median(samples), 3),
                "min_ms": round(min(samples), 3),
                "digest": digest(result),
                "rows": len(result.rows),
                "where_pushdown": plan.get("where_pushdown"),
                "where_partial": plan.get("where_partial"),
            }
        return {
            "commit": subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=str(Path(__file__).resolve().parent.parent),
                capture_output=True,
                text=True,
                check=False,
            ).stdout.strip(),
            "count": count,
            "dim": dim,
            "trials": trials,
            "repeats": repeats,
            "results": results,
        }
    finally:
        db.readonly = True
        db.close()
        shutil.rmtree(root, ignore_errors=True)


def run_source(source: Path, args) -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(source)
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--worker",
        "--count",
        str(args.count),
        "--dim",
        str(args.dim),
        "--trials",
        str(args.trials),
        "--repeats",
        str(args.repeats),
    ]
    completed = subprocess.run(
        command, env=env, capture_output=True, text=True, check=False
    )
    if completed.returncode != 0:
        raise RuntimeError(f"worker failed ({source}): {completed.stderr[-2000:]}")
    return json.loads(completed.stdout)


def alternating(args) -> dict:
    baseline = Path(args.baseline_source).resolve()
    candidate = (
        Path(args.candidate_source).resolve() if args.candidate_source else ROOT
    )
    rounds = []
    for index in range(args.rounds):
        order = [("baseline", baseline), ("candidate", candidate)]
        if index % 2:
            order.reverse()
        record = {"round": index + 1, "order": [label for label, _ in order]}
        for label, source in order:
            record[label] = run_source(source, args)
        rounds.append(record)
    cases = {}
    for case, sql in CASES:
        baseline_ms = statistics.median(
            item["baseline"]["results"][case]["median_ms"] for item in rounds
        )
        candidate_ms = statistics.median(
            item["candidate"]["results"][case]["median_ms"] for item in rounds
        )
        digests = {
            item[label]["results"][case]["digest"]
            for item in rounds
            for label in ("baseline", "candidate")
        }
        cases[case] = {
            "sql": sql,
            "baseline_ms": round(baseline_ms, 3),
            "candidate_ms": round(candidate_ms, 3),
            "speedup": round(baseline_ms / candidate_ms, 3) if candidate_ms else None,
            "digests": sorted(digests),
            "same_answer": len(digests) == 1,
        }
    return {
        "format": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": args.count,
        "dim": args.dim,
        "rounds": args.rounds,
        "trials": args.trials,
        "repeats": args.repeats,
        "baseline_commit": rounds[0]["baseline"]["commit"],
        "candidate_commit": rounds[0]["candidate"]["commit"],
        "cases": cases,
        "rounds_detail": rounds,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50000)
    parser.add_argument("--dim", type=int, default=8)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--baseline-source")
    parser.add_argument("--candidate-source")
    parser.add_argument("--out")
    parser.add_argument("--worker", action="store_true")
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(run_worker(args.count, args.dim, args.trials, args.repeats)))
        return 0
    if not args.baseline_source:
        parser.error("--baseline-source is required")
    receipt = alternating(args)
    text = json.dumps(receipt, indent=1, sort_keys=True)
    if args.out:
        Path(args.out).write_text(text + "\n")
    same = all(case["same_answer"] for case in receipt["cases"].values())
    for case, row in receipt["cases"].items():
        print(
            f"{case}: {row['baseline_ms']} -> {row['candidate_ms']} ms "
            f"({row['speedup']}x) same_answer={row['same_answer']}"
        )
    print(f"identical answers: {same}")
    return 0 if same else 1


if __name__ == "__main__":
    raise SystemExit(main())
