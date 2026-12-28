"""Paired benchmark for T461 transaction small-limit scan pages.

Parent mode alternates baseline and candidate worker subprocesses so both trees
see the same host conditions. Worker mode builds one deterministic 50k-row
store with a loaded payload index and a staged transaction overlay, then times
small-limit transaction scan pages with ``time.process_time`` (with a warmup
and repeated trials) and returns per-shape medians and result digests.
"""

from __future__ import annotations

import argparse
import gc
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

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_OUT = "labs/data/transaction_scan_limit_t461_4caaa.json"
WORKER_SCHEMA = "mycelium-transaction-scan-limit-worker@1"
DRIVER_SCHEMA = "mycelium-transaction-scan-limit-paired@1"

SHAPES = (
    ("unfiltered_limit5", None, 5, False, False),
    ("unfiltered_limit10_reverse_vectors", None, 10, True, True),
    (
        "range_limit5",
        {"n": {"$gte": 500, "$lt": 8000}},
        5,
        False,
        False,
    ),
    (
        "range_limit100_reverse",
        {"n": {"$gte": 500, "$lt": 8000}},
        100,
        True,
        False,
    ),
    (
        "range_limit1000",
        {"n": {"$gte": 500, "$lt": 8000}},
        1000,
        False,
        False,
    ),
    ("equality_limit10", {"tenant": "t7"}, 10, False, False),
)


def _pydeps() -> str:
    return str(ROOT.parent / ".pydeps")


def _build(rows: int):
    import numpy as np

    from mycelium import MyceliumDB

    workdir = pathlib.Path(tempfile.mkdtemp(prefix="mycelium-t461-tx-"))
    db = MyceliumDB.open(
        workdir / "db.npz",
        dim=4,
        index="flat",
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:05d}" for index in range(rows)]
    vectors = np.zeros((rows, 4), dtype=np.float64)
    payloads = [
        {
            "tenant": f"t{index % 20}",
            "n": index,
            "s": f"s{index % 1000:04d}",
        }
        for index in range(rows)
    ]
    db.put_many(keys, vectors, payloads)
    db.build_payload_index()
    tx = db.transaction()
    tx.put(
        keys[3],
        [9.0, 0.0, 0.0, 0.0],
        {"tenant": "t9", "n": 50003, "s": "replaced"},
    )
    tx.put(
        keys[6],
        [8.0, 0.0, 0.0, 0.0],
        {"tenant": "t7", "n": 8006, "s": "moved"},
    )
    tx.delete(keys[1])
    tx.delete(keys[2])
    tx.put(
        "k99999",
        [0.0, 0.0, 0.0, 7.0],
        {"tenant": "t7", "n": 9009, "s": "new"},
    )
    return workdir, db, tx


def _digest_page(page) -> str:
    digest = hashlib.sha256()
    for item in page.items:
        digest.update(repr(item.key).encode("utf-8"))
        digest.update(repr(item.payload).encode("utf-8"))
        if item.vector is not None:
            digest.update(item.vector.tobytes())
    digest.update(repr((page.next_after, page.has_more)).encode("utf-8"))
    return digest.hexdigest()[:16]


def _run_worker(rows: int, repeats: int) -> dict:
    import mycelium

    module_file = str(pathlib.Path(mycelium.__file__).resolve())
    workdir, db, tx = _build(rows)
    try:
        shapes = {}
        for name, where, limit, reverse, include_vectors in SHAPES:
            kwargs = dict(
                where=where,
                limit=limit,
                reverse=reverse,
                include_vectors=include_vectors,
            )
            # Warm the scan path and validate its digest before timing.
            warm = tx._scan_ref_page(**kwargs)
            digest = _digest_page(warm)
            samples = []
            for _ in range(repeats):
                enabled = gc.isenabled()
                gc.disable()
                try:
                    started = time.process_time()
                    page = tx._scan_ref_page(**kwargs)
                    elapsed = (time.process_time() - started) * 1000.0
                finally:
                    if enabled:
                        gc.enable()
                assert _digest_page(page) == digest
                samples.append(round(elapsed, 4))
            shapes[name] = {
                "median_ms": round(statistics.median(samples), 4),
                "samples_ms": samples,
                "digest": digest,
            }
        return {
            "schema": WORKER_SCHEMA,
            "module_file": module_file,
            "rows": rows,
            "shapes": shapes,
        }
    finally:
        db.close()
        shutil.rmtree(workdir, ignore_errors=True)


def _worker_env(tree: pathlib.Path, pydeps: pathlib.Path | None) -> dict:
    env = os.environ.copy()
    parts = [str(tree)]
    if pydeps is not None:
        parts.append(str(pydeps))
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env["PYTHONHASHSEED"] = "0"
    env["MYCELIUM_NATIVE"] = "off"
    return env


def _run_subprocess(
    tree: pathlib.Path,
    script: pathlib.Path,
    label: str,
    rows: int,
    repeats: int,
    pydeps: pathlib.Path | None,
) -> dict:
    completed = subprocess.run(
        [
            sys.executable,
            str(script),
            "--worker",
            "--rows",
            str(rows),
            "--repeats",
            str(repeats),
        ],
        cwd=str(tree),
        env=_worker_env(tree, pydeps),
        capture_output=True,
        text=True,
        check=True,
    )
    try:
        return json.loads(completed.stdout.strip().splitlines()[-1])
    except json.JSONDecodeError as error:
        raise SystemExit(
            f"{label} worker returned invalid JSON: {error}\n{completed.stdout}\n"
            f"{completed.stderr}"
        ) from error


def _paired(args) -> dict:
    baseline = pathlib.Path(args.baseline).resolve()
    candidate = pathlib.Path(args.candidate).resolve()
    pydeps = (
        pathlib.Path(args.pydeps).resolve()
        if args.pydeps
        else pathlib.Path(_pydeps()).resolve()
    )
    script = pathlib.Path(__file__).resolve()
    records = {
        label: {name: [] for name, *_ in SHAPES}
        for label in ("baseline", "candidate")
    }
    modules = {}
    digests = {
        label: {name: set() for name, *_ in SHAPES}
        for label in ("baseline", "candidate")
    }
    for round_index in range(args.rounds):
        order = [("baseline", baseline), ("candidate", candidate)]
        if round_index % 2:
            order.reverse()
        for label, tree in order:
            output = _run_subprocess(
                tree, script, label, args.rows, args.repeats, pydeps
            )
            modules[label] = output["module_file"]
            for name, *_ in SHAPES:
                item = output["shapes"][name]
                records[label][name].append(item["median_ms"])
                digests[label][name].add(item["digest"])

    if modules.get("baseline") == modules.get("candidate"):
        raise SystemExit("baseline and candidate imported the same tree")

    shapes = {}
    all_digests_match = True
    for name, *_ in SHAPES:
        base = records["baseline"][name]
        cand = records["candidate"][name]
        base_median = round(statistics.median(base), 4)
        cand_median = round(statistics.median(cand), 4)
        base_range = [min(base), max(base)]
        cand_range = [min(cand), max(cand)]
        overlap = not (
            cand_range[1] < base_range[0] or cand_range[0] > base_range[1]
        )
        digest_match = (
            digests["baseline"][name] == digests["candidate"][name]
            and len(digests["baseline"][name]) == 1
        )
        all_digests_match = all_digests_match and digest_match
        shapes[name] = {
            "baseline_median_ms": base_median,
            "candidate_median_ms": cand_median,
            "speedup": round(base_median / cand_median, 4)
            if cand_median
            else None,
            "baseline_samples_ms": base,
            "candidate_samples_ms": cand,
            "baseline_range_ms": base_range,
            "candidate_range_ms": cand_range,
            "ranges_overlap": overlap,
            "digest": sorted(digests["baseline"][name])[0]
            if digest_match
            else None,
            "digest_match": digest_match,
        }
    return {
        "schema": DRIVER_SCHEMA,
        "task": "T461-PERF-4CAAA",
        "baseline": str(baseline),
        "candidate": str(candidate),
        "rows": args.rows,
        "rounds": args.rounds,
        "repeats": args.repeats,
        "modules": modules,
        "digest_match": all_digests_match,
        "shapes": shapes,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--rows", type=int, default=50_000)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--rounds", type=int, default=9)
    parser.add_argument("--baseline", default=str(ROOT.parent / "base-t461"))
    parser.add_argument("--candidate", default=str(ROOT))
    parser.add_argument("--pydeps", default=None)
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(_run_worker(args.rows, args.repeats), sort_keys=True))
        return 0
    result = _paired(args)
    out = pathlib.Path(args.out)
    if not out.is_absolute():
        out = pathlib.Path(args.candidate) / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    summary = {
        "digest_match": result["digest_match"],
        "shapes": {
            name: {
                "baseline_median_ms": item["baseline_median_ms"],
                "candidate_median_ms": item["candidate_median_ms"],
                "speedup": item["speedup"],
                "baseline_range_ms": item["baseline_range_ms"],
                "candidate_range_ms": item["candidate_range_ms"],
                "ranges_overlap": item["ranges_overlap"],
                "digest_match": item["digest_match"],
            }
            for name, item in result["shapes"].items()
        },
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
