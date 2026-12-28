"""Paired benchmark for T462 compound exact payload counts.

The driver alternates baseline and candidate worker subprocesses. Workers use
``time.process_time`` so shared-host scheduling spikes do not dominate the
comparison, warm each shape once, and report the median of repeated scans.
Direct MyceliumDB.count and embedded SQL COUNT(*) shapes cover equality+range,
$and equality+range, equality+equality, and key-bounded counts.

Run from the candidate worktree:

    PYTHONPATH="$PWD:../.pydeps" python3 -m experiments.payload_count_speed \
        --baseline ../base-t461 --candidate . --rounds 5 --rows 30000 \
        --out labs/data/payload_count_t462_56d3a.json
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = "labs/data/payload_count_t462_56d3a.json"
WORKER_SCHEMA = "mycelium-payload-count-worker@1"
DRIVER_SCHEMA = "mycelium-payload-count-paired@1"

DIRECT_SHAPES = (
    (
        "direct_eq_range",
        {"tenant": "t7", "n": {"$gte": 500, "$lt": 900}},
        None,
    ),
    (
        "direct_and_range",
        {
            "$and": [
                {"tenant": "t7"},
                {"n": {"$gte": 500}},
                {"n": {"$lt": 900}},
            ]
        },
        None,
    ),
    (
        "direct_eq_eq",
        {"tenant": "t7", "n": 500},
        None,
    ),
    (
        "direct_range_bounded",
        {"tenant": "t7", "n": {"$gte": 500, "$lt": 900}},
        ("k00200", "k02800"),
    ),
    (
        "direct_wide_range",
        {"tenant": "t7", "n": {"$gte": 100, "$lt": 1000}},
        None,
    ),
)

SQL_SHAPES = (
    (
        "sql_count_eq_range",
        "SELECT count(*) FROM docs WHERE tenant = 't7' AND n >= 500 AND n < 900",
    ),
    (
        "sql_count_and_range",
        "SELECT count(*) FROM docs WHERE n >= 500 AND n < 900 AND tenant = 't7'",
    ),
    (
        "sql_count_eq_eq",
        "SELECT count(*) FROM docs WHERE tenant = 't7' AND n = 500",
    ),
    (
        "sql_count_wide_range",
        "SELECT count(*) FROM docs WHERE tenant = 't7' AND n >= 100 AND n < 1000",
    ),
)


def _pydeps() -> str:
    return str(Path(__file__).resolve().parent.parent.parent / ".pydeps")


def _payloads(rows: int):
    keys = [f"k{index:05d}" for index in range(rows)]
    payloads = [
        {
            "tenant": f"t{index % 20}",
            "n": index % 1000,
            "score": index % 7,
        }
        for index in range(rows)
    ]
    return keys, payloads


def _direct_worker(rows: int) -> dict:
    from mycelium import MyceliumDB

    keys, payloads = _payloads(rows)
    with tempfile.TemporaryDirectory(prefix="mycelium-t462-direct-") as directory:
        db = MyceliumDB.open(
            Path(directory) / "db.npz",
            dim=2,
            compact=False,
            auto_flush=False,
            log=False,
            fsync=False,
        )
        try:
            db.put_many(keys, [[0.0, 0.0] for _ in keys], payloads)
            db.build_payload_index()
            metrics = {}
            digests = {}
            for name, where, bounds in DIRECT_SHAPES:
                kwargs = {}
                if bounds is not None:
                    kwargs = {"start": bounds[0], "end": bounds[1]}
                value = db.count(where=where, **kwargs)
                digests[name] = value
                samples = []
                for _ in range(7):
                    enabled = gc.isenabled()
                    gc.disable()
                    try:
                        # Average a short batch so host scheduling spikes do
                        # not dominate one sample; clear the repeated-query
                        # cache before every counted call.
                        started = time.process_time()
                        for _repeat in range(5):
                            db.store._exact_count_cache = None
                            repeated = db.count(where=where, **kwargs)
                            assert repeated == value
                        elapsed = (time.process_time() - started) * 1000.0 / 5
                    finally:
                        if enabled:
                            gc.enable()
                    samples.append(elapsed)
                metrics[name + "_ms"] = round(statistics.median(samples), 4)
            digest = hashlib.sha256(repr(sorted(digests.items())).encode()).hexdigest()[:16]
            return {
                **metrics,
                "counts_digest": digest,
                "counts": digests,
            }
        finally:
            db.close()


def _sql_worker(rows: int) -> dict:
    from mycelium_ext.connectors import get_connector

    with tempfile.TemporaryDirectory(prefix="mycelium-t462-sql-") as directory:
        session = get_connector("embedded").connect(
            Path(directory) / "db.npz", dim=2
        )
        try:
            session.execute(
                "CREATE TABLE docs (id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, "
                "n INTEGER NOT NULL, score INTEGER NOT NULL)"
            )
            for start in range(0, rows, 1000):
                values = ", ".join(
                    f"({index}, 't{index % 20}', {index % 1000}, {index % 7})"
                    for index in range(start, min(start + 1000, rows))
                )
                session.execute(
                    "INSERT INTO docs (id, tenant, n, score) VALUES " + values
                )
            session.execute("CREATE INDEX docs_n_idx ON docs (n)")
            session.db.build_payload_index()
            metrics = {}
            digests = {}
            for name, sql in SQL_SHAPES:
                rows_result = session.query(sql).rows
                assert len(rows_result) == 1 and len(rows_result[0]) == 1
                value = rows_result[0][0]
                digests[name] = value
                samples = []
                for _ in range(7):
                    enabled = gc.isenabled()
                    gc.disable()
                    try:
                        # Average a short batch; each SQL execution starts with
                        # a cold count cache while its planner and executor
                        # within one query still share the cache.
                        started = time.process_time()
                        for _repeat in range(3):
                            session.db.store._exact_count_cache = None
                            repeated = session.query(sql).rows
                            assert repeated == rows_result
                        elapsed = (time.process_time() - started) * 1000.0 / 3
                    finally:
                        if enabled:
                            gc.enable()
                    samples.append(elapsed)
                metrics[name + "_ms"] = round(statistics.median(samples), 4)
            digest = hashlib.sha256(repr(sorted(digests.items())).encode()).hexdigest()[:16]
            return {
                **metrics,
                "counts_digest": digest,
                "counts": digests,
            }
        finally:
            session.close()


def _worker(mode: str, rows: int) -> dict:
    if mode == "direct":
        return _direct_worker(rows)
    if mode == "sql":
        return _sql_worker(rows)
    raise SystemExit(f"unknown worker mode: {mode}")


def _worker_env(tree: Path, pydeps: Path | None) -> dict:
    parts = [str(tree)]
    if pydeps is not None:
        parts.append(str(pydeps))
    existing = os.environ.get("PYTHONPATH")
    if existing:
        parts.append(existing)
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env["PYTHONHASHSEED"] = "0"
    env["MYCELIUM_NATIVE"] = "off"
    return env


def _run_subprocess(
    tree: Path, script: Path, label: str, mode: str, rows: int, pydeps
) -> dict:
    completed = subprocess.run(
        [
            sys.executable,
            str(script),
            "--worker",
            "--mode",
            mode,
            "--rows",
            str(rows),
            "--tree-label",
            label,
        ],
        cwd=str(tree),
        env=_worker_env(tree, pydeps),
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        raise SystemExit(
            f"{label} {mode} worker failed ({completed.returncode}):\n"
            f"{completed.stdout}\n{completed.stderr}"
        )
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise SystemExit(
            f"{label} {mode} worker returned invalid JSON: {error}\n"
            f"{completed.stdout}"
        ) from error


def _paired(args) -> dict:
    baseline = Path(args.baseline).resolve()
    candidate = Path(args.candidate).resolve()
    pydeps = Path(args.pydeps).resolve() if args.pydeps else None
    script = Path(__file__).resolve()
    result = {
        "schema": DRIVER_SCHEMA,
        "task": "T462-PERF-56D3A",
        "baseline": str(baseline),
        "candidate": str(candidate),
        "rows": args.rows,
        "rounds": args.rounds,
        "modules": {},
        "modes": {},
    }
    for mode, shapes in (("direct", DIRECT_SHAPES), ("sql", SQL_SHAPES)):
        metric_names = [name + "_ms" for name, *_ in shapes]
        records = {"baseline": {name: [] for name in metric_names}, "candidate": {name: [] for name in metric_names}}
        modules = {}
        digests = {"baseline": set(), "candidate": set()}
        counts = {"baseline": {}, "candidate": {}}
        for round_index in range(args.rounds):
            order = [("baseline", baseline), ("candidate", candidate)]
            if round_index % 2:
                order.reverse()
            for label, tree in order:
                output = _run_subprocess(
                    tree, script, label, mode, args.rows, pydeps
                )
                modules[label] = str(tree)
                digests[label].add(output["counts_digest"])
                counts[label] = output["counts"]
                for metric in metric_names:
                    records[label][metric].append(output[metric])
        summary = {}
        for metric in metric_names:
            base_values = records["baseline"][metric]
            cand_values = records["candidate"][metric]
            base_median = statistics.median(base_values)
            cand_median = statistics.median(cand_values)
            base_range = [min(base_values), max(base_values)]
            cand_range = [min(cand_values), max(cand_values)]
            overlap = not (
                cand_range[1] < base_range[0] or cand_range[0] > base_range[1]
            )
            summary[metric] = {
                "baseline_median_ms": round(base_median, 4),
                "candidate_median_ms": round(cand_median, 4),
                "speedup": round(base_median / cand_median, 3)
                if cand_median
                else None,
                "baseline_range_ms": [round(item, 4) for item in base_range],
                "candidate_range_ms": [round(item, 4) for item in cand_range],
                "ranges_overlap": overlap,
                "baseline_samples_ms": [round(item, 4) for item in base_values],
                "candidate_samples_ms": [round(item, 4) for item in cand_values],
            }
        result["modes"][mode] = {
            "summary": summary,
            "digests_match": (
                digests["baseline"] == digests["candidate"]
                and len(digests["baseline"]) == 1
            ),
            "baseline_counts": counts["baseline"],
            "candidate_counts": counts["candidate"],
            "worker_trees": modules,
        }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--mode", choices=("direct", "sql"))
    parser.add_argument("--rows", type=int, default=50_000)
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--baseline", default=str(ROOT.parent / "base-t461"))
    parser.add_argument("--candidate", default=str(ROOT))
    parser.add_argument("--pydeps", default=str(ROOT.parent / ".pydeps"))
    parser.add_argument("--tree-label", default="")
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(_worker(args.mode, args.rows), sort_keys=True))
        return 0
    if args.rounds < 1 or args.rows < 100:
        parser.error("rounds must be >= 1 and rows >= 100")
    receipt = _paired(args)
    out = Path(args.out)
    if not out.is_absolute():
        out = Path(args.candidate) / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                mode: {
                    "digests_match": data["digests_match"],
                    "summary": data["summary"],
                }
                for mode, data in receipt["modes"].items()
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
