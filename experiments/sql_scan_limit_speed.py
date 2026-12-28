"""Paired benchmark for simple filtered SQL SELECT LIMIT early stop (T463).

Parent mode alternates baseline and candidate worker subprocesses. Each worker
builds the same deterministic 40k-row table, warms each statement, and records
CPU-time medians plus result digests. CPU time removes shared-host scheduling
stalls from the comparison; claimed wins must have non-overlapping ranges.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import pathlib
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_OUT = "labs/data/sql_scan_limit_t463_y5d3c.json"
ROWS = 40_000
REPEATS = 7
ROUNDS = 5

SHAPES = {
    "residual_eq_limit10": (
        "SELECT id, n FROM docs WHERE n + 0 = 500 LIMIT 10"
    ),
    "residual_range_limit10": (
        "SELECT id, n FROM docs WHERE n + 0 >= 500 AND n + 0 < 900 LIMIT 10"
    ),
    "residual_range_limit100_offset50": (
        "SELECT id, n FROM docs WHERE n + 0 >= 500 AND n + 0 < 900 "
        "LIMIT 100 OFFSET 50"
    ),
    "like_prefix_limit10": (
        "SELECT id, n FROM docs WHERE s LIKE 'name05%' LIMIT 10"
    ),
    "pushed_eq_limit10_control": (
        "SELECT id, n FROM docs WHERE n = 500 LIMIT 10"
    ),
}


def _pydeps() -> str:
    return str(pathlib.Path(__file__).resolve().parent.parent.parent / ".pydeps")


def _build(workdir: pathlib.Path):
    from mycelium import MyceliumDB
    from mycelium_ext.adapters.sql.catalog import Catalog
    from mycelium_ext.adapters.sql.executor import Engine

    db = MyceliumDB.open(
        workdir / "db.npz",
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
    for start in range(0, ROWS, 1000):
        values = ", ".join(
            f"({index}, 't{index % 20}', {index % 1000}, "
            f"{round(index * 0.25, 2)}, 'name{index % 1000:04d}')"
            for index in range(start, start + 1000)
        )
        engine.execute(
            "INSERT INTO docs (id, tenant, n, price, s) VALUES " + values
        )
    return db, engine


def _run_worker() -> dict:
    import mycelium

    shapes = {}
    with tempfile.TemporaryDirectory(prefix="mycelium-t463-") as directory:
        db, engine = _build(pathlib.Path(directory))
        try:
            for name, sql in SHAPES.items():
                result = engine.execute(sql)
                digest = hashlib.sha256(
                    repr(result.rows).encode("utf-8")
                ).hexdigest()[:16]
                samples = []
                for _ in range(REPEATS):
                    enabled = gc.isenabled()
                    gc.disable()
                    try:
                        started = time.process_time()
                        repeated = engine.execute(sql)
                        elapsed = (time.process_time() - started) * 1000.0
                    finally:
                        if enabled:
                            gc.enable()
                    assert repeated.rows == result.rows
                    samples.append(round(elapsed, 4))
                shapes[name] = {
                    "median_ms": round(statistics.median(samples), 4),
                    "samples_ms": samples,
                    "rows": len(result.rows),
                    "digest": digest,
                }
        finally:
            db.close()
    return {
        "module_file": str(pathlib.Path(mycelium.__file__).resolve()),
        "shapes": shapes,
    }


def _run_subprocess(tree: pathlib.Path, script: pathlib.Path) -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(tree), _pydeps()])
    env["PYTHONHASHSEED"] = "0"
    env["MYCELIUM_NATIVE"] = "off"
    completed = subprocess.run(
        [sys.executable, str(script), "--worker"],
        cwd=str(tree),
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=240,
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--baseline", type=pathlib.Path)
    parser.add_argument("--candidate", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path)
    parser.add_argument("--rounds", type=int, default=ROUNDS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(_run_worker(), sort_keys=True))
        return 0
    baseline = (args.baseline or ROOT.parent / "base-t461").resolve()
    candidate = (args.candidate or ROOT).resolve()
    script = pathlib.Path(__file__).resolve()
    records = {"baseline": {name: [] for name in SHAPES}, "candidate": {name: [] for name in SHAPES}}
    digests = {"baseline": {name: set() for name in SHAPES}, "candidate": {name: set() for name in SHAPES}}
    modules = {}
    for round_index in range(args.rounds):
        order = [("baseline", baseline), ("candidate", candidate)]
        if round_index % 2:
            order.reverse()
        for label, tree in order:
            output = _run_subprocess(tree, script)
            modules[label] = output["module_file"]
            for name in SHAPES:
                shape = output["shapes"][name]
                records[label][name].append(shape["median_ms"])
                digests[label][name].add(shape["digest"])
    if modules.get("baseline") == modules.get("candidate"):
        raise SystemExit("baseline and candidate workers imported the same tree")
    summary = {}
    for name in SHAPES:
        base = records["baseline"][name]
        cand = records["candidate"][name]
        base_median = round(statistics.median(base), 4)
        cand_median = round(statistics.median(cand), 4)
        base_range = [min(base), max(base)]
        cand_range = [min(cand), max(cand)]
        overlap = not (
            cand_range[1] < base_range[0] or cand_range[0] > base_range[1]
        )
        summary[name] = {
            "baseline_median_ms": base_median,
            "candidate_median_ms": cand_median,
            "speedup": round(base_median / cand_median, 4)
            if cand_median
            else None,
            "baseline_range_ms": base_range,
            "candidate_range_ms": cand_range,
            "ranges_overlap": overlap,
            "digests_match": digests["baseline"][name] == digests["candidate"][name]
            and len(digests["baseline"][name]) == 1,
            "digest": sorted(digests["candidate"][name])[0],
        }
    receipt = {
        "schema": "mycelium-sql-scan-limit-speed@1",
        "task": "T463-PERF-Y5D3C",
        "baseline": str(baseline),
        "candidate": str(candidate),
        "rows": ROWS,
        "rounds": args.rounds,
        "baseline_module": modules.get("baseline"),
        "candidate_module": modules.get("candidate"),
        "all_digests_match": all(
            item["digests_match"] for item in summary.values()
        ),
        "shapes": summary,
    }
    out = args.out or pathlib.Path(DEFAULT_OUT)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
