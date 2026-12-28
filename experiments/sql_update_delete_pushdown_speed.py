"""Paired UPDATE/DELETE payload-pushdown benchmark.

Each worker builds a deterministic SQL table, warms the statement shape, then
times UPDATE/DELETE statements with matching result tags and a final table
digest. The driver alternates the baseline tree and the candidate tree in
separate subprocesses and reports medians, ranges, and digest agreement.

Run from the candidate tree:

    PYTHONPATH="$PWD:../.pydeps" python3 -m experiments.sql_update_delete_pushdown_speed \
        --baseline ../base-t458 --candidate . --rounds 5 --rows 30000 \
        --out labs/data/sql_update_delete_pushdown_t458_fb6d3.json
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
DEFAULT_OUT = "labs/data/sql_update_delete_pushdown_t458_fb6d3.json"
WORKER_SCHEMA = "mycelium-sql-update-delete-pushdown-worker@1"
DRIVER_SCHEMA = "mycelium-sql-update-delete-pushdown-paired@1"

# name, SQL, warm params, timed param sets
SHAPES = (
    (
        "update_eq_and",
        "UPDATE docs SET price = price + 1.0 "
        "WHERE tenant = ? AND n = ?",
        ("__warm__", -1),
        (("t3", 123), ("t3", 123), ("t3", 123)),
    ),
    (
        "update_or",
        "UPDATE docs SET price = price + 1.0 WHERE n = ? OR n = ?",
        (-999, -998),
        ((100, 200), (100, 200), (100, 200)),
    ),
    (
        "update_range",
        "UPDATE docs SET price = price + 1.0 "
        "WHERE price >= ? AND price < ?",
        (-2.0, -1.0),
        (
            (2500.0, 2500.25),
            (3000.0, 3000.25),
            (3500.0, 3500.25),
        ),
    ),
    (
        "update_residual_control",
        "UPDATE docs SET price = price + 1.0 WHERE n + 0 = ?",
        (-1,),
        ((123,), (123,), (123,)),
    ),
    (
        "delete_eq",
        "DELETE FROM docs WHERE price = ?",
        (-1.0,),
        ((31.0,), (31.25,), (31.5,)),
    ),
    (
        "delete_range",
        "DELETE FROM docs WHERE price >= ? AND price < ?",
        (-2.0, -1.0),
        (
            (2500.0, 2500.25),
            (3000.0, 3000.25),
            (3500.0, 3500.25),
        ),
    ),
)


def _engine_for(path: Path, rows: int):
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
            f"({i}, 't{i % 20}', {i % 1000}, {round(i * 0.25, 2)}, "
            f"'name{i % 1000:04d}')"
            for i in range(start, min(start + 1000, rows))
        )
        engine.execute(
            "INSERT INTO docs (id, tenant, n, price, s) VALUES " + values
        )
    db.build_payload_index()
    return db, engine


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
    with tempfile.TemporaryDirectory(prefix="mycelium-t458-bench-") as directory:
        root = Path(directory)
        for name, sql, warm_params, timed_params in SHAPES:
            db, engine = _engine_for(root / f"{name}.npz", rows)
            try:
                engine.execute(sql, warm_params)
                samples = []
                tags = []
                for params in timed_params:
                    enabled = gc.isenabled()
                    gc.disable()
                    try:
                        started = time.perf_counter()
                        result = engine.execute(sql, params)
                        elapsed = (time.perf_counter() - started) * 1000.0
                    finally:
                        if enabled:
                            gc.enable()
                    samples.append(round(elapsed, 4))
                    tags.append(result.tag)
                shapes[name] = {
                    "samples_ms": samples,
                    "median_ms": round(statistics.median(samples), 4),
                    "tags": tags,
                    "digest": _state_digest(engine),
                    "helper": hasattr(engine, "_write_pushdown_filter"),
                }
            finally:
                db.close()
    return {
        "schema": WORKER_SCHEMA,
        "module_file": module_file,
        "rows": rows,
        "shapes": shapes,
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


def _run_subprocess(
    tree: Path, script: Path, label: str, rows: int, pydeps: Path | None
) -> dict:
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


def _median_range(samples):
    return round(statistics.median(samples), 4), [min(samples), max(samples)]


def _paired(args) -> dict:
    baseline = Path(args.baseline).resolve()
    candidate = Path(args.candidate).resolve()
    pydeps = Path(args.pydeps).resolve() if args.pydeps else None
    script = Path(__file__).resolve()

    records = {
        "baseline": {name: [] for name, *_ in SHAPES},
        "candidate": {name: [] for name, *_ in SHAPES},
    }
    raw = {
        "baseline": {name: [] for name, *_ in SHAPES},
        "candidate": {name: [] for name, *_ in SHAPES},
    }
    modules = {}
    for round_index in range(args.rounds):
        order = [
            ("baseline", baseline),
            ("candidate", candidate),
        ]
        if round_index % 2:
            order.reverse()
        for label, tree in order:
            output = _run_subprocess(tree, script, label, args.rows, pydeps)
            modules[label] = output["module_file"]
            for name, *_ in SHAPES:
                record = output["shapes"][name]
                records[label][name].append(record)
                raw[label][name].append(record["samples_ms"])

    if modules.get("baseline") == modules.get("candidate"):
        raise SystemExit(
            "baseline and candidate workers imported the same tree: "
            + str(modules.get("baseline"))
        )

    summary = {}
    all_match = True
    for name, sql, warm_params, timed_params in SHAPES:
        baseline_records = records["baseline"][name]
        candidate_records = records["candidate"][name]
        baseline_samples = [item["median_ms"] for item in baseline_records]
        candidate_samples = [item["median_ms"] for item in candidate_records]
        baseline_median, baseline_range = _median_range(baseline_samples)
        candidate_median, candidate_range = _median_range(candidate_samples)
        baseline_tags = [item["tags"] for item in baseline_records]
        candidate_tags = [item["tags"] for item in candidate_records]
        digests = {item["digest"] for item in baseline_records + candidate_records}
        tags_match = all(
            baseline_tags[0] == tags for tags in baseline_tags + candidate_tags
        )
        digest_match = len(digests) == 1
        all_match = all_match and tags_match and digest_match
        summary[name] = {
            "sql": sql,
            "warm_params": list(warm_params),
            "timed_params": [list(item) for item in timed_params],
            "baseline_samples_ms": baseline_samples,
            "candidate_samples_ms": candidate_samples,
            "baseline_median_ms": baseline_median,
            "candidate_median_ms": candidate_median,
            "baseline_range_ms": baseline_range,
            "candidate_range_ms": candidate_range,
            "speedup": round(baseline_median / candidate_median, 3)
            if candidate_median
            else None,
            "baseline_worker_samples_ms": raw["baseline"][name],
            "candidate_worker_samples_ms": raw["candidate"][name],
            "tags": baseline_tags[0] if tags_match else baseline_tags[0],
            "tags_match": tags_match,
            "digest": next(iter(digests)) if digest_match else None,
            "digest_match": digest_match,
            "baseline_helper": baseline_records[0]["helper"],
            "candidate_helper": candidate_records[0]["helper"],
            "ranges_overlap": not (
                candidate_range[1] < baseline_range[0]
                or baseline_range[1] < candidate_range[0]
            ),
        }
    if not all_match:
        raise SystemExit("tag or digest mismatch between baseline and candidate")

    receipt = {
        "schema": DRIVER_SCHEMA,
        "task": "T458-PERF-FB6D3",
        "command": " ".join(sys.argv),
        "rows": args.rows,
        "rounds": args.rounds,
        "baseline_root": str(baseline),
        "candidate_root": str(candidate),
        "baseline_module": modules.get("baseline"),
        "candidate_module": modules.get("candidate"),
        "digest_match": all_match,
        "shapes": summary,
    }
    out = Path(args.out)
    if not out.is_absolute():
        out = candidate / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--tree-label", default="candidate")
    parser.add_argument("--rows", type=int, default=30000)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--baseline", default=str(ROOT.parent / "base-t458"))
    parser.add_argument("--candidate", default=str(ROOT))
    parser.add_argument("--pydeps", default=str(ROOT.parent / ".pydeps"))
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(_run_worker(args.rows)))
        return 0
    if args.rounds < 1 or args.rows < 100:
        parser.error("rounds must be >= 1 and rows >= 100")
    receipt = _paired(args)
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
