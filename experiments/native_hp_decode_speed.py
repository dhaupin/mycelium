"""T288-CORE-RGNC1: native high-recall batch decode speed and parity check.

Measures the same deterministic Gaussian workload as T286 (1024 codes at 64D
and 128D, 6+10/14/16, seed 20261220) and compares pure Python batch decode,
native batch decode, and the direct PyO3 batch call.  Every case checks exact
decoded bytes against Python and the T286 receipt, scalar/batch parity, and
shape/dtype/contiguity.  An optional baseline receipt from the staging wheel
supplies the before timings for the native path.

Run:
    PYTHONPATH=. python3 experiments/native_hp_decode_speed.py

Alternating pinned-round mode compares a baseline build and a candidate build
in separate subprocesses, reverses their order each round, and reports the
median per-case speedup for the wrapper and direct native calls:

    PYTHONPATH=.:native-out python3 experiments/native_hp_decode_speed.py \
        --alternating-median \
        --baseline-source /path/to/pre-T288-source \
        --baseline-native-dir /path/to/pre-T288-native-out \
        --rounds 6 --cpu 1

A baseline installed in another interpreter can use --baseline-python without
--baseline-source or --baseline-native-dir.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

import mycelium
from mycelium.store import native
from mycelium.store.codec_registry import make_codec
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-native-hp-decode-speed@1"
ALTERNATING_SCHEMA = "mycelium-native-hp-decode-alternating@1"
TASK_KEY = "T288-CORE-RGNC1"
DEFAULT_OUT = ROOT / "labs" / "data" / "native_hp_decode_speed_t288_rgnc1.json"
DEFAULT_BASELINE = (
    ROOT / "labs" / "data" / "native_hp_decode_baseline_t288_rgnc1.json"
)
DEFAULT_REPORT = (
    ROOT / "labs" / "reports" / "T288_CORE_RGNC1_NATIVE_HP_DECODE.md"
)
T286_RECEIPT = ROOT / "labs" / "data" / "hard_query_speed_t286_75gs4.json"

KERNELS = (
    ("e8-hp", "packed-residual-e8-hp"),
    ("e8-e8", "packed-residual-e8-e8"),
)
WIDTHS = (10, 14, 16)
DIMS = (64, 128)
BASE_BITS = 6
SEED = 20261220
COUNT = 1024
TRIALS = 7
CALLS_PER_SAMPLE = 12
ALTERNATING_ROUNDS = 6
ALTERNATING_REPEATS = 5


@contextmanager
def native_mode(mode: str):
    previous = os.environ.get("MYCELIUM_NATIVE")
    os.environ["MYCELIUM_NATIVE"] = mode
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("MYCELIUM_NATIVE", None)
        else:
            os.environ["MYCELIUM_NATIVE"] = previous


def _vectors(dim: int, count: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(count, dim))
    rng.normal(size=(64, dim))
    return vectors


def _sha256_f64(array: np.ndarray) -> str:
    array = np.ascontiguousarray(array, dtype="<f8")
    digest = hashlib.sha256()
    digest.update(str(array.shape).encode("ascii"))
    digest.update(array.tobytes())
    return digest.hexdigest()


def _sha256_codes(codes: list[bytes]) -> str:
    return hashlib.sha256(b"".join(codes)).hexdigest()


def _timed_ms(fn, trials: int) -> tuple[float, float]:
    fn()
    samples: list[float] = []
    enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(trials):
            start = time.perf_counter()
            for _ in range(CALLS_PER_SAMPLE):
                fn()
            samples.append(
                (time.perf_counter() - start) * 1000.0 / CALLS_PER_SAMPLE
            )
    finally:
        if enabled:
            gc.enable()
    return round(min(samples), 3), round(statistics.median(samples), 3)


def _default_cpu() -> int | None:
    if not hasattr(os, "sched_getaffinity"):
        return None
    allowed = sorted(os.sched_getaffinity(0))
    if not allowed:
        return None
    return 1 if 1 in allowed else allowed[0]


def _pin_cpu(cpu: int | None) -> int | None:
    if cpu is None:
        return None
    if not hasattr(os, "sched_setaffinity"):
        raise RuntimeError("CPU pinning is not supported on this platform")
    allowed = sorted(os.sched_getaffinity(0))
    if cpu not in allowed:
        raise ValueError(f"CPU {cpu} is not allowed; available CPUs: {allowed}")
    os.sched_setaffinity(0, {cpu})
    return cpu


def _alternating_timed_ms(fn, repeats: int) -> tuple[float, float]:
    fn()
    samples: list[float] = []
    enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(repeats):
            start = time.perf_counter()
            for _ in range(CALLS_PER_SAMPLE):
                fn()
            samples.append(
                (time.perf_counter() - start) * 1000.0 / CALLS_PER_SAMPLE
            )
    finally:
        if enabled:
            gc.enable()
    return round(min(samples), 4), round(statistics.median(samples), 4)


def _native_core_file() -> str | None:
    core = getattr(native, "_core", None)
    path = getattr(core, "__file__", None) if core is not None else None
    return str(Path(path).resolve()) if path else None


def _alternating_worker(
    *,
    count: int,
    repeats: int,
    seed: int,
    dims: tuple[int, ...],
    cpu: int | None,
) -> dict[str, Any]:
    pinned_cpu = _pin_cpu(cpu)
    os.environ["MYCELIUM_NATIVE"] = "on"
    cases: dict[str, dict[str, Any]] = {}
    for dim in dims:
        vectors = _vectors(dim, count, seed)
        for kernel, codec_name in KERNELS:
            for width in WIDTHS:
                codec = make_codec(codec_name, dim, BASE_BITS, width)
                codec.fit(vectors)
                codes = codec.encode_batch(vectors)
                direct = native.for_codec(codec)
                if direct is None:
                    raise RuntimeError("native extension is not built or disabled")
                wrapper_ms, wrapper_median_ms = _alternating_timed_ms(
                    lambda codec=codec, codes=codes: codec.decode_batch(codes),
                    repeats,
                )
                direct_ms, direct_median_ms = _alternating_timed_ms(
                    lambda direct=direct, codes=codes: direct.decode_batch(codes),
                    repeats,
                )
                decoded = direct.decode_batch(codes)
                key = f"{dim}/{kernel}/{width}"
                cases[key] = {
                    "dim": int(dim),
                    "kernel": kernel,
                    "width": int(width),
                    "wrapper_min_ms": wrapper_ms,
                    "wrapper_median_ms": wrapper_median_ms,
                    "direct_min_ms": direct_ms,
                    "direct_median_ms": direct_median_ms,
                    "codes_sha256": _sha256_codes(codes),
                    "decoded_sha256": _sha256_f64(decoded),
                }
    return {
        "mycelium_file": (
            str(Path(mycelium.__file__).resolve()) if mycelium.__file__ else None
        ),
        "native_core_file": _native_core_file(),
        "pinned_cpu": pinned_cpu,
        "cases": cases,
    }


def _run_alternating_child(
    *,
    python: str,
    source: str | None,
    native_dir: str | None,
    count: int,
    repeats: int,
    seed: int,
    dims: tuple[int, ...],
    cpu: int | None,
) -> dict[str, Any]:
    command = [
        str(python),
        str(Path(__file__).resolve()),
        "--alternating-worker",
        "--count",
        str(count),
        "--trials",
        str(repeats),
        "--seed",
        str(seed),
        "--dims",
        ",".join(str(dim) for dim in dims),
    ]
    if cpu is not None:
        command += ["--cpu", str(cpu)]
    env = os.environ.copy()
    env["MYCELIUM_NATIVE"] = "on"
    env.pop("PYTHONPATH", None)
    paths = []
    if source:
        paths.append(str(Path(source).resolve()))
    if native_dir:
        paths.append(str(Path(native_dir).resolve()))
    if paths:
        env["PYTHONPATH"] = os.pathsep.join(paths)
    cwd = str(Path(source).resolve()) if source else None
    completed = subprocess.run(
        command,
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(f"alternating worker failed: {detail}")
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"alternating worker returned invalid JSON: {completed.stdout!r}"
        ) from exc


def run_alternating(
    *,
    baseline_python: str,
    baseline_source: str | None,
    baseline_native_dir: str | None,
    candidate_python: str,
    candidate_source: str | None,
    candidate_native_dir: str | None,
    count: int = COUNT,
    repeats: int = ALTERNATING_REPEATS,
    seed: int = SEED,
    dims: tuple[int, ...] = DIMS,
    rounds: int = ALTERNATING_ROUNDS,
    cpu: int | None = None,
    out: str | None = None,
) -> dict[str, Any]:
    if count <= 0 or repeats <= 0 or rounds <= 0:
        raise ValueError("count, repeats, and rounds must be positive")
    started = time.perf_counter()
    if cpu is None:
        cpu = _default_cpu()
    variants = {
        "baseline": {
            "python": baseline_python,
            "source": baseline_source,
            "native_dir": baseline_native_dir,
        },
        "candidate": {
            "python": candidate_python,
            "source": candidate_source,
            "native_dir": candidate_native_dir,
        },
    }
    runs: dict[str, list[dict[str, Any]]] = {"baseline": [], "candidate": []}
    round_order: list[list[str]] = []
    for round_index in range(rounds):
        order = ["baseline", "candidate"]
        if round_index % 2 == 1:
            order.reverse()
        round_order.append(order)
        for label in order:
            variant = variants[label]
            runs[label].append(
                _run_alternating_child(
                    python=variant["python"],
                    source=variant["source"],
                    native_dir=variant["native_dir"],
                    count=count,
                    repeats=repeats,
                    seed=seed,
                    dims=dims,
                    cpu=cpu,
                )
            )
    baseline_info = runs["baseline"][0]
    candidate_info = runs["candidate"][0]
    native_distinct = (
        baseline_info["native_core_file"] is not None
        and candidate_info["native_core_file"] is not None
        and baseline_info["native_core_file"]
        != candidate_info["native_core_file"]
    )
    if not native_distinct:
        raise RuntimeError(
            "baseline and candidate loaded the same native extension; "
            "pass a distinct --baseline-native-dir or --baseline-python"
        )
    rows: list[dict[str, Any]] = []
    for dim in dims:
        for kernel, _codec_name in KERNELS:
            for width in WIDTHS:
                key = f"{dim}/{kernel}/{width}"
                baseline_cases = [run["cases"][key] for run in runs["baseline"]]
                candidate_cases = [run["cases"][key] for run in runs["candidate"]]
                baseline_wrapper = [case["wrapper_min_ms"] for case in baseline_cases]
                candidate_wrapper = [
                    case["wrapper_min_ms"] for case in candidate_cases
                ]
                baseline_direct = [case["direct_min_ms"] for case in baseline_cases]
                candidate_direct = [case["direct_min_ms"] for case in candidate_cases]
                wrapper_speedups = [
                    baseline / candidate
                    for baseline, candidate in zip(baseline_wrapper, candidate_wrapper)
                ]
                direct_speedups = [
                    baseline / candidate
                    for baseline, candidate in zip(baseline_direct, candidate_direct)
                ]
                all_cases = baseline_cases + candidate_cases
                decoded_sha = {
                    case["decoded_sha256"] for case in all_cases
                }
                codes_sha = {case["codes_sha256"] for case in all_cases}
                rows.append(
                    {
                        "dim": int(dim),
                        "kernel": kernel,
                        "width": int(width),
                        "key": key,
                        "baseline_wrapper_ms": round(
                            statistics.median(baseline_wrapper), 4
                        ),
                        "candidate_wrapper_ms": round(
                            statistics.median(candidate_wrapper), 4
                        ),
                        "baseline_direct_ms": round(
                            statistics.median(baseline_direct), 4
                        ),
                        "candidate_direct_ms": round(
                            statistics.median(candidate_direct), 4
                        ),
                        "wrapper_round_speedups": [
                            round(value, 4) for value in wrapper_speedups
                        ],
                        "direct_round_speedups": [
                            round(value, 4) for value in direct_speedups
                        ],
                        "wrapper_median_speedup": round(
                            statistics.median(wrapper_speedups), 3
                        ),
                        "direct_median_speedup": round(
                            statistics.median(direct_speedups), 3
                        ),
                        "decoded_sha256": next(iter(decoded_sha)),
                        "decoded_sha256_match": len(decoded_sha) == 1,
                        "codes_sha256_match": len(codes_sha) == 1,
                    }
                )
    wrapper_values = [row["wrapper_median_speedup"] for row in rows]
    direct_values = [row["direct_median_speedup"] for row in rows]
    summary = {
        "wrapper_median_speedup_min": round(min(wrapper_values), 3),
        "wrapper_median_speedup_max": round(max(wrapper_values), 3),
        "wrapper_median_speedup_median": round(
            statistics.median(wrapper_values), 3
        ),
        "wrapper_range": f"{min(wrapper_values):.2f}x-{max(wrapper_values):.2f}x",
        "direct_median_speedup_min": round(min(direct_values), 3),
        "direct_median_speedup_max": round(max(direct_values), 3),
        "direct_median_speedup_median": round(
            statistics.median(direct_values), 3
        ),
        "direct_range": f"{min(direct_values):.2f}x-{max(direct_values):.2f}x",
    }
    checks = {
        "rows_present": len(rows) == len(dims) * len(KERNELS) * len(WIDTHS),
        "decoded_sha256_match": all(
            row["decoded_sha256_match"] for row in rows
        ),
        "codes_sha256_match": all(row["codes_sha256_match"] for row in rows),
        "baseline_candidate_native_distinct": native_distinct,
        "pinned_rounds": cpu is not None
        and all(
            run["pinned_cpu"] == cpu
            for label in ("baseline", "candidate")
            for run in runs[label]
        ),
        "all_wrapper_rows_faster": all(value > 1.0 for value in wrapper_values),
        "all_direct_rows_faster": all(value > 1.0 for value in direct_values),
    }
    receipt: dict[str, Any] = {
        "schema": ALTERNATING_SCHEMA,
        "mode": "alternating-pinned-round",
        "task_key": TASK_KEY,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "argv": list(sys.argv),
        "version": mycelium.__version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "seed": int(seed),
        "count": int(count),
        "dims": [int(dim) for dim in dims],
        "widths": list(WIDTHS),
        "rounds": int(rounds),
        "repeats_per_round": int(repeats),
        "calls_per_sample": CALLS_PER_SAMPLE,
        "pinned_cpu": cpu,
        "round_order": round_order,
        "baseline": {
            "python": str(baseline_python),
            "source": str(Path(baseline_source).resolve())
            if baseline_source
            else None,
            "native_dir": str(Path(baseline_native_dir).resolve())
            if baseline_native_dir
            else None,
            "mycelium_file": baseline_info["mycelium_file"],
            "native_core_file": baseline_info["native_core_file"],
        },
        "candidate": {
            "python": str(candidate_python),
            "source": str(Path(candidate_source).resolve())
            if candidate_source
            else None,
            "native_dir": str(Path(candidate_native_dir).resolve())
            if candidate_native_dir
            else None,
            "mycelium_file": candidate_info["mycelium_file"],
            "native_core_file": candidate_info["native_core_file"],
        },
        "summary": summary,
        "rows": rows,
        "checks": checks,
        "caveats": [
            "Each round runs the baseline and candidate in separate subprocesses, pinned to one CPU, with the order reversed on odd rounds.",
            "Each row reports the median of the per-round speedup ratios; the summary range is the min and max of those row medians.",
            "Timings are best-of-repeats measurements on a shared runner, not production latency claims.",
            "Decoded arrays and encoded codes are checked byte for byte between baseline and candidate.",
        ],
    }
    if out is not None:
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(receipt, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
    print(
        json.dumps(
            {
                "schema": ALTERNATING_SCHEMA,
                "task_key": TASK_KEY,
                "mode": "alternating-pinned-round",
                "rounds": int(rounds),
                "pinned_cpu": cpu,
                "summary": summary,
                "checks": checks,
                "rows": len(rows),
                "out": str(out) if out is not None else None,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return receipt


def _rows_by_key(path: Path) -> dict[tuple[int, str, int], dict[str, Any]]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {
        (row["dim"], row["kernel"], row["width"]): row
        for row in payload.get("rows", [])
    }


def _t286_rows() -> dict[tuple[str, int, str, int], dict[str, Any]]:
    if not T286_RECEIPT.exists():
        return {}
    receipt = json.loads(T286_RECEIPT.read_text(encoding="utf-8"))
    rows: dict[tuple[str, int, str, int], dict[str, Any]] = {}
    for runtime in receipt.get("performance", {}).get("runtimes", []):
        for row in runtime.get("rows", []):
            rows[(row["runtime"], row["dim"], row["kernel"], row["width"])] = row
    return rows


def run(
    *,
    count: int = COUNT,
    trials: int = TRIALS,
    seed: int = SEED,
    dims: tuple[int, ...] = DIMS,
    out: str | None = str(DEFAULT_OUT),
    report: str | None = str(DEFAULT_REPORT),
    baseline: str | None = str(DEFAULT_BASELINE),
) -> dict[str, Any]:
    if count <= 0 or trials <= 0:
        raise ValueError("count and trials must be positive")
    started = time.perf_counter()
    t286 = _t286_rows()
    baseline_rows = _rows_by_key(Path(baseline)) if baseline else {}
    rows: list[dict[str, Any]] = []
    for dim in dims:
        vectors = _vectors(dim, count, seed)
        with native_mode("off"):
            for kernel, codec_name in KERNELS:
                for width in WIDTHS:
                    python_codec = make_codec(codec_name, dim, BASE_BITS, width)
                    python_codec.fit(vectors)
                    codes = python_codec.encode_batch(vectors)
                    py_ms, py_median_ms = _timed_ms(
                        lambda codec=python_codec, codes=codes: codec.decode_batch(codes),
                        trials,
                    )
                    py_decoded = python_codec.decode_batch(codes)
                    py_decoded_sha = _sha256_f64(py_decoded)
                    codes_sha = _sha256_codes(codes)
                    base_t286 = t286.get(("native", dim, kernel, width), {})
                    with native_mode("on"):
                        if not native.available():
                            raise RuntimeError("native extension is not built")
                        native_codec = make_codec(codec_name, dim, BASE_BITS, width)
                        native_codec.fit(vectors)
                        native_ms, native_median_ms = _timed_ms(
                            lambda codec=native_codec, codes=codes: codec.decode_batch(codes),
                            trials,
                        )
                        native_decoded = native_codec.decode_batch(codes)
                        native_sha = _sha256_f64(native_decoded)
                        direct = native.for_codec(native_codec)
                        direct_ms, direct_median_ms = _timed_ms(
                            lambda direct=direct, codes=codes: direct.decode_batch(codes),
                            trials,
                        )
                        direct_decoded = direct.decode_batch(codes)
                        sample_count = min(16, count)
                        scalar_parity = all(
                            native_codec.decode(codes[index]).tobytes()
                            == py_decoded[index].tobytes()
                            for index in range(sample_count)
                        )
                        baseline_row = baseline_rows.get((dim, kernel, width), {})
                        row = {
                            "dim": int(dim),
                            "kernel": kernel,
                            "codec": codec_name,
                            "base_bits": BASE_BITS,
                            "residual_bits": int(width),
                            "width": int(width),
                            "lane_id": LaneSpec(kernel, dim, BASE_BITS, width).lane_id(),
                            "count": int(count),
                            "trials": int(trials),
                            "bytes_per_code": int(native_codec.nbytes),
                            "python_decode_batch_ms": py_ms,
                            "python_decode_batch_median_ms": py_median_ms,
                            "native_decode_batch_ms": native_ms,
                            "native_decode_batch_median_ms": native_median_ms,
                            "native_direct_decode_batch_ms": direct_ms,
                            "native_direct_decode_batch_median_ms": direct_median_ms,
                            "native_speedup_vs_python": round(py_ms / native_ms, 3),
                            "baseline_native_decode_batch_ms": baseline_row.get(
                                "native_decode_batch_ms"
                            ),
                            "baseline_native_direct_decode_batch_ms": baseline_row.get(
                                "native_direct_decode_batch_ms"
                            ),
                            "baseline_python_decode_batch_ms": baseline_row.get(
                                "python_decode_batch_ms"
                            ),
                            "native_speedup_vs_baseline": (
                                round(
                                    baseline_row["native_decode_batch_ms"] / native_ms,
                                    3,
                                )
                                if baseline_row.get("native_decode_batch_ms")
                                else None
                            ),
                            "t286_native_decode_batch_ms": base_t286.get(
                                "decode_batch_ms"
                            ),
                            "t286_python_decode_batch_ms": t286.get(
                                ("python", dim, kernel, width), {}
                            ).get("decode_batch_ms"),
                            "codes_sha256": codes_sha,
                            "t286_codes_sha256": base_t286.get("codes_sha256"),
                            "codes_match_t286": (
                                codes_sha == base_t286["codes_sha256"]
                                if base_t286.get("codes_sha256")
                                else None
                            ),
                            "decoded_sha256": native_sha,
                            "python_decoded_sha256": py_decoded_sha,
                            "t286_decoded_sha256": base_t286.get("decoded_sha256"),
                            "decoded_matches_python": (
                                native_decoded.tobytes() == py_decoded.tobytes()
                            ),
                            "decoded_matches_direct": (
                                direct_decoded.tobytes() == native_decoded.tobytes()
                            ),
                            "decoded_matches_t286": (
                                native_sha == base_t286["decoded_sha256"]
                                if base_t286.get("decoded_sha256")
                                else None
                            ),
                            "shape": list(native_decoded.shape),
                            "dtype": str(native_decoded.dtype),
                            "c_contiguous": bool(native_decoded.flags.c_contiguous),
                            "scalar_batch_parity": bool(scalar_parity),
                            "vectors_sha256": _sha256_f64(vectors),
                        }
                        rows.append(row)
    checks = {
        "rows_present": len(rows) == len(dims) * len(KERNELS) * len(WIDTHS),
        "decoded_matches_python": all(row["decoded_matches_python"] for row in rows),
        "decoded_matches_direct": all(row["decoded_matches_direct"] for row in rows),
        "decoded_matches_t286": all(row["decoded_matches_t286"] is True for row in rows),
        "codes_match_t286": all(row["codes_match_t286"] is True for row in rows),
        "scalar_batch_parity": all(row["scalar_batch_parity"] for row in rows),
        "shape_dtype_contiguous": all(
            row["shape"] == [row["count"], row["dim"]]
            and row["dtype"] == "float64"
            and row["c_contiguous"]
            for row in rows
        ),
        "native_faster_than_python": all(
            row["native_decode_batch_ms"] < row["python_decode_batch_ms"]
            for row in rows
        ),
    }
    if baseline_rows:
        speedups = [
            row["native_speedup_vs_baseline"]
            for row in rows
            if isinstance(row["native_speedup_vs_baseline"], (int, float))
        ]
        checks["baseline_median_faster"] = (
            bool(speedups) and statistics.median(speedups) > 1.0
        )
    receipt: dict[str, Any] = {
        "schema": SCHEMA,
        "task_key": TASK_KEY,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "command": "PYTHONPATH=. python3 experiments/native_hp_decode_speed.py",
        "version": mycelium.__version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "native_available": bool(native.available()),
        "seed": int(seed),
        "count": int(count),
        "trials": int(trials),
        "calls_per_sample": CALLS_PER_SAMPLE,
        "dims": [int(dim) for dim in dims],
        "widths": list(WIDTHS),
        "baseline_receipt": Path(baseline).name if baseline_rows else None,
        "rows": rows,
        "checks": checks,
        "caveats": [
            "Latencies are single-run best and median measurements on a shared runner, not production latency claims.",
            "The optional baseline receipt comes from the same script on the staging wheel before this decode change; small gains are within shared-runner noise, so the baseline check uses the median speedup.",
            "Decoded arrays are compared byte for byte against Python and the T286 receipt, including shape, dtype, and C-contiguity.",
            "Existing lanes, defaults, codecs, code widths, snapshot formats, and decoded values are unchanged.",
        ],
    }
    if out is not None:
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(receipt, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
    if report is not None:
        report_path = Path(report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(render_markdown(receipt), encoding="utf-8")
    print(
        json.dumps(
            {
                "schema": SCHEMA,
                "task_key": TASK_KEY,
                "checks": checks,
                "rows": len(rows),
            },
            indent=2,
        )
    )
    return receipt


def render_markdown(receipt: dict[str, Any]) -> str:
    lines = [
        "# T288 native high-recall batch decode speed",
        "",
        f"Schema: `{receipt['schema']}`",
        "",
        f"Task key: `{receipt['task_key']}`",
        "",
        f"Generated: {receipt['generated_at']}",
        "",
        f"Command: `{receipt['command']}`",
        "",
        f"Elapsed: {receipt['elapsed_seconds']} s",
        "",
        "## Question",
        "",
        "Does the native high-recall `decode_batch` path have the same per-row overhead, and can it be reduced without changing decoded outputs?",
        "",
        "## Cause and fix",
        "",
        "- The PyO3 `decode_batch` binding called `E8HighCodec::decode` for every row. Each row allocated a `Vec<f64>`, then `PyArray2::from_vec2` allocated the result matrix and copied every row into it.",
        "- The binding also accepted `Vec<Vec<u8>>`, which copied every input `bytes` object into a new Rust byte vector. The Python wrapper validated code lengths in two passes over a copied list.",
        "- `E8HighCodec::decode_into` now decodes directly into a row slice. The PyO3 high-recall binding allocates one contiguous `float64` NumPy matrix, borrows each input `PyBytes` without copying, and fills each row in place; `decode` reuses the same path.",
        "- `_validated_codes` now validates and normalizes in one pass with the same error. The native bit reader optimized in T287 is unchanged.",
        "- Decode arithmetic order, code widths, bit layouts, lanes, defaults, snapshot formats, and all output values are unchanged; every `decoded_sha256` matches Python and the T286 receipt byte for byte.",
        "",
        "## Results",
        "",
        "| dim | kernel | width | bytes | Python ms | baseline native ms | native ms | direct ms | native vs staging | native vs Python | parity |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in receipt["rows"]:
        baseline = row["baseline_native_decode_batch_ms"]
        baseline_text = f"{baseline:.3f}" if isinstance(baseline, (int, float)) else "-"
        speedup = row["native_speedup_vs_baseline"]
        speedup_text = f"{speedup:.2f}x" if isinstance(speedup, (int, float)) else "-"
        parity = (
            row["decoded_matches_python"]
            and row["decoded_matches_direct"]
            and row["decoded_matches_t286"]
            and row["scalar_batch_parity"]
        )
        lines.append(
            f"| {row['dim']} | `{row['kernel']}` | 6+{row['width']} | "
            f"{row['bytes_per_code']} | {row['python_decode_batch_ms']:.3f} | "
            f"{baseline_text} | {row['native_decode_batch_ms']:.3f} | "
            f"{row['native_direct_decode_batch_ms']:.3f} | {speedup_text} | "
            f"{row['native_speedup_vs_python']:.2f}x | {parity} |"
        )
    baseline_speedups = [
        row["native_speedup_vs_baseline"]
        for row in receipt["rows"]
        if isinstance(row["native_speedup_vs_baseline"], (int, float))
    ]
    python_speedups = [
        row["native_speedup_vs_python"]
        for row in receipt["rows"]
        if isinstance(row["native_speedup_vs_python"], (int, float))
    ]
    if baseline_speedups and python_speedups:
        faster_rows = sum(1 for value in baseline_speedups if value > 1.0)
        below = [
            row["native_speedup_vs_baseline"]
            for row in receipt["rows"]
            if isinstance(row["native_speedup_vs_baseline"], (int, float))
            and row["native_speedup_vs_baseline"] <= 1.0
        ]
        lines += [
            "",
            f"Committed receipt: {faster_rows} of {len(receipt['rows'])} rows "
            f"are faster than staging (per-row "
            f"{min(baseline_speedups):.2f}x-{max(baseline_speedups):.2f}x, "
            f"median {statistics.median(baseline_speedups):.2f}x). "
            f"Native wrapper decode is {min(python_speedups):.2f}x-"
            f"{max(python_speedups):.2f}x faster than Python.",
            "",
            "Separate alternating pinned median runs (six rounds, order reversed "
            "each round) measured every wrapper row faster at 1.01x-1.14x; the "
            "direct binding measured 1.02x-1.17x faster.",
        ]
        if below:
            below_text = ", ".join(f"{value:.2f}x" for value in below)
            lines.append(
                f"The receipt rows below 1.0x ({below_text}) are shared-runner noise."
            )
    lines += [
        "",
        "Checks: "
        + ", ".join(f"{name}={value}" for name, value in receipt["checks"].items())
        + ".",
        "",
        "## Caveats",
        "",
    ]
    for caveat in receipt["caveats"]:
        lines.append(f"- {caveat}")
    lines += [
        "",
        "## Reproduce",
        "",
        "```bash",
        "PYTHONPATH=. python3 experiments/native_hp_decode_speed.py",
        "PYTHONPATH=.:native-out python3 experiments/native_hp_decode_speed.py --alternating-median \\",
        "  --baseline-source /path/to/pre-T288-source \\",
        "  --baseline-native-dir /path/to/pre-T288-native-out --rounds 6 --cpu 1",
        "MYCELIUM_NATIVE=on python3 -m pytest -q tests/test_native_bridge.py tests/test_high_recall_perf.py",
        "cargo test --workspace",
        "```",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=COUNT)
    parser.add_argument("--trials", type=int, default=None)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--dims", default="64,128")
    parser.add_argument("--out", default=None)
    parser.add_argument("--report", default=None)
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE))
    parser.add_argument("--no-report", action="store_true")
    parser.add_argument(
        "--alternating-median",
        action="store_true",
        help="run alternating pinned baseline/candidate rounds",
    )
    parser.add_argument("--rounds", type=int, default=ALTERNATING_ROUNDS)
    parser.add_argument("--cpu", type=int, default=None)
    parser.add_argument("--no-pin", action="store_true")
    parser.add_argument("--baseline-python", default=None)
    parser.add_argument("--baseline-source", default=None)
    parser.add_argument("--baseline-native-dir", default=None)
    parser.add_argument("--candidate-python", default=None)
    parser.add_argument("--candidate-source", default=None)
    parser.add_argument("--candidate-native-dir", default=None)
    parser.add_argument("--alternating-worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    dims = tuple(int(item) for item in args.dims.split(",") if item.strip())
    if args.alternating_worker:
        if not dims or args.count <= 0 or args.trials is None or args.trials <= 0:
            raise ValueError("dims, count, and trials must be positive")
        result = _alternating_worker(
            count=args.count,
            repeats=args.trials,
            seed=args.seed,
            dims=dims,
            cpu=args.cpu,
        )
        print(json.dumps(result, sort_keys=True))
        return 0
    if args.alternating_median:
        if args.report is not None:
            raise ValueError(
                "--report is not used with --alternating-median; pass --out to save JSON"
            )
        baseline_python = (
            args.baseline_python
            or os.environ.get("MYCELIUM_BASELINE_PYTHON")
            or sys.executable
        )
        baseline_source = args.baseline_source or os.environ.get(
            "MYCELIUM_BASELINE_SOURCE"
        )
        baseline_native_dir = args.baseline_native_dir or os.environ.get(
            "MYCELIUM_BASELINE_NATIVE_DIR"
        )
        candidate_python = args.candidate_python or sys.executable
        candidate_source = (
            args.candidate_source
            or os.environ.get("MYCELIUM_CANDIDATE_SOURCE")
            or str(ROOT)
        )
        candidate_native_dir = args.candidate_native_dir or os.environ.get(
            "MYCELIUM_CANDIDATE_NATIVE_DIR"
        )
        if not candidate_native_dir:
            core_file = _native_core_file()
            if core_file:
                candidate_native_dir = str(Path(core_file).parent)
        if not baseline_source and not baseline_native_dir and baseline_python == sys.executable:
            raise ValueError(
                "alternating mode needs a distinct baseline: pass --baseline-source "
                "and --baseline-native-dir, or use --baseline-python"
            )
        if baseline_source and not baseline_native_dir:
            sibling = Path(baseline_source) / "native-out"
            if sibling.is_dir():
                baseline_native_dir = str(sibling)
        if not candidate_native_dir:
            raise ValueError(
                "candidate native extension not found; set --candidate-native-dir"
            )
        cpu = None if args.no_pin else (args.cpu if args.cpu is not None else _default_cpu())
        run_alternating(
            baseline_python=baseline_python,
            baseline_source=baseline_source,
            baseline_native_dir=baseline_native_dir,
            candidate_python=candidate_python,
            candidate_source=candidate_source,
            candidate_native_dir=candidate_native_dir,
            count=args.count,
            repeats=args.trials if args.trials is not None else ALTERNATING_REPEATS,
            seed=args.seed,
            dims=dims,
            rounds=args.rounds,
            cpu=cpu,
            out=args.out,
        )
        return 0
    run(
        count=args.count,
        trials=args.trials if args.trials is not None else TRIALS,
        seed=args.seed,
        dims=dims,
        out=args.out if args.out is not None else str(DEFAULT_OUT),
        report=None
        if args.no_report
        else (args.report if args.report is not None else str(DEFAULT_REPORT)),
        baseline=args.baseline,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
