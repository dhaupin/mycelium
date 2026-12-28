"""Paired benchmark for integrated T458+T459+T460 engine wins.

The worker builds one deterministic 20k-row SQL table with a payload index,
then times transaction UPDATE/DELETE/SELECT shapes with ROLLBACK so each trial
starts from the same state. The driver alternates baseline (6f2b742f) and
candidate worker subprocesses, records per-round medians and ranges, and checks
result tags/rows plus the final table digest.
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
DEFAULT_OUT = "labs/data/sql_engine_integrated_t458_t460.json"
WORKER_SCHEMA = "mycelium-sql-engine-integrated-worker@1"
DRIVER_SCHEMA = "mycelium-sql-engine-integrated-paired@1"

SHAPES = (
    (
        "tx_update_eq_and",
        "UPDATE docs SET price = price + 1.0 WHERE tenant = ? AND n = ?",
        ("__warm__", -1),
        (("t3", 123), ("t5", 200), ("t7", 300)),
    ),
    (
        "tx_update_range",
        "UPDATE docs SET price = price + 1.0 WHERE price >= ? AND price < ?",
        (-2.0, -1.0),
        ((2500.0, 2500.25), (3000.0, 3000.25), (3500.0, 3500.25)),
    ),
    (
        "tx_delete_eq",
        "DELETE FROM docs WHERE price = ?",
        (-1.0,),
        ((31.0,), (41.0,), (51.0,)),
    ),
    (
        "tx_delete_range",
        "DELETE FROM docs WHERE price >= ? AND price < ?",
        (-2.0, -1.0),
        ((2000.0, 2000.25), (3000.0, 3000.25), (3500.0, 3500.25)),
    ),
    (
        "tx_select_eq_and",
        "SELECT id, n FROM docs WHERE tenant = ? AND n = ? LIMIT 10",
        ("__warm__", -1),
        (("t3", 123), ("t5", 200), ("t7", 300)),
    ),
    (
        "tx_select_range",
        "SELECT id, n FROM docs WHERE n >= ? AND n < ? LIMIT 100",
        (-2, -1),
        ((500, 520), (300, 320), (700, 720)),
    ),
)


def _build(path: Path, rows: int):
    from mycelium import MyceliumDB
    from mycelium_ext.adapters.sql.catalog import Catalog
    from mycelium_ext.adapters.sql.executor import Engine

    db = MyceliumDB.open(
        path,
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog(), dialect="sqlite")
    engine.execute(
        "CREATE TABLE docs ("
        "id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, n INTEGER NOT NULL, "
        "price REAL NOT NULL, s TEXT NOT NULL)"
    )
    for start in range(0, rows, 1000):
        values = ", ".join(
            f"({index}, 't{index % 20}', {index % 1000}, "
            f"{round(index * 0.25, 2)}, 'name{index % 1000:04d}')"
            for index in range(start, min(start + 1000, rows))
        )
        engine.execute(
            "INSERT INTO docs (id, tenant, n, price, s) VALUES " + values
        )
    db.build_payload_index()
    return db, engine


def _digest_result(result) -> str:
    digest = hashlib.sha256()
    digest.update(result.tag.encode("utf-8"))
    for row in result.rows:
        digest.update(repr(row).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _state_digest(engine) -> str:
    digest = hashlib.sha256()
    for row in engine.execute("SELECT * FROM docs ORDER BY id").rows:
        digest.update(repr(row).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _run_worker(rows: int) -> dict:
    import mycelium

    module_file = str(Path(mycelium.__file__).resolve())
    shapes = {}
    with tempfile.TemporaryDirectory(prefix="mycelium-integrated-w6-") as directory:
        db, engine = _build(Path(directory) / "db.npz", rows)
        try:
            for name, sql, warm_params, timed_params in SHAPES:
                engine.execute("BEGIN")
                engine.execute(sql, warm_params)
                engine.execute("ROLLBACK")
                samples = []
                digests = []
                for params in timed_params:
                    engine.execute("BEGIN")
                    enabled = gc.isenabled()
                    gc.disable()
                    try:
                        started = time.perf_counter()
                        result = engine.execute(sql, params)
                        elapsed = (time.perf_counter() - started) * 1000.0
                    finally:
                        if enabled:
                            gc.enable()
                        engine.execute("ROLLBACK")
                    samples.append(round(elapsed, 4))
                    digests.append(_digest_result(result))
                shapes[name] = {
                    "median_ms": round(statistics.median(samples), 4),
                    "samples_ms": samples,
                    "result_digests": digests,
                    "same_result": len(set(digests)) == 1,
                }
            state_digest = _state_digest(engine)
        finally:
            db.close()
    return {
        "schema": WORKER_SCHEMA,
        "module_file": module_file,
        "rows": rows,
        "shapes": shapes,
        "state_digest": state_digest,
    }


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


def _run_subprocess(tree: Path, script: Path, label: str, rows: int, pydeps):
    completed = subprocess.run(
        [
            sys.executable,
            str(script),
            "--worker",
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
            f"{label} worker failed ({completed.returncode}):\n"
            f"{completed.stdout}\n{completed.stderr}"
        )
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise SystemExit(
            f"{label} worker returned invalid JSON: {error}\n{completed.stdout}"
        ) from error


def _paired(args) -> dict:
    baseline = Path(args.baseline).resolve()
    candidate = Path(args.candidate).resolve()
    pydeps = Path(args.pydeps).resolve() if args.pydeps else None
    script = Path(__file__).resolve()
    records = {
        "baseline": {name: [] for name, *_ in SHAPES},
        "candidate": {name: [] for name, *_ in SHAPES},
    }
    modules = {}
    state_digests = {"baseline": set(), "candidate": set()}
    result_digests = {
        "baseline": {name: [] for name, *_ in SHAPES},
        "candidate": {name: [] for name, *_ in SHAPES},
    }
    for round_index in range(args.rounds):
        order = [("baseline", baseline), ("candidate", candidate)]
        if round_index % 2:
            order.reverse()
        for label, tree in order:
            output = _run_subprocess(tree, script, label, args.rows, pydeps)
            modules[label] = output["module_file"]
            state_digests[label].add(output["state_digest"])
            for name, *_ in SHAPES:
                records[label][name].append(output["shapes"][name]["median_ms"])
                result_digests[label][name].append(
                    tuple(output["shapes"][name]["result_digests"])
                )
    result_digests_match = all(
        set(result_digests["baseline"][name]) == set(result_digests["candidate"][name])
        for name, *_ in SHAPES
    )
    result = {
        "schema": DRIVER_SCHEMA,
        "baseline": str(baseline),
        "candidate": str(candidate),
        "rows": args.rows,
        "rounds": args.rounds,
        "modules": modules,
        "state_digests": {
            "baseline": sorted(state_digests["baseline"]),
            "candidate": sorted(state_digests["candidate"]),
        },
        "state_digest_match": (
            state_digests["baseline"] == state_digests["candidate"]
            and len(state_digests["baseline"]) == 1
        ),
        "result_digests_match": result_digests_match,
        "shapes": {},
    }
    for name, *_ in SHAPES:
        base = records["baseline"][name]
        cand = records["candidate"][name]
        base_median = round(statistics.median(base), 4)
        cand_median = round(statistics.median(cand), 4)
        base_range = [min(base), max(base)]
        cand_range = [min(cand), max(cand)]
        overlap = not (cand_range[1] < base_range[0] or cand_range[0] > base_range[1])
        result["shapes"][name] = {
            "baseline_median_ms": base_median,
            "candidate_median_ms": cand_median,
            "speedup": round(base_median / cand_median, 4) if cand_median else None,
            "baseline_samples_ms": base,
            "candidate_samples_ms": cand,
            "baseline_range_ms": base_range,
            "candidate_range_ms": cand_range,
            "ranges_overlap": overlap,
        }
    result["digests_match"] = (
        result["state_digest_match"] and result["result_digests_match"]
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--rows", type=int, default=20_000)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--tree-label", default="")
    parser.add_argument("--baseline", default=str(ROOT.parent / "base-t458"))
    parser.add_argument("--candidate", default=str(ROOT))
    parser.add_argument("--pydeps", default=None)
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(_run_worker(args.rows)))
        return
    result = _paired(args)
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n")
    summary = {
        "state_digest_match": result["state_digest_match"],
        "result_digests_match": result["result_digests_match"],
        "digests_match": result["digests_match"],
        "shapes": {
            name: {
                "baseline_median_ms": item["baseline_median_ms"],
                "candidate_median_ms": item["candidate_median_ms"],
                "speedup": item["speedup"],
                "baseline_range_ms": item["baseline_range_ms"],
                "candidate_range_ms": item["candidate_range_ms"],
                "ranges_overlap": item["ranges_overlap"],
            }
            for name, item in result["shapes"].items()
        },
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
