"""Native batch encode/decode speed and parity check for the default codecs.

Measures ``packed-d4``, ``packed-e8``, and ``packed-residual-e8`` at 64D and
128D with 1024 deterministic Gaussian vectors (seed 20261220).  Each row checks
that the native batch path and the direct PyO3 binding match pure Python codes
and decoded arrays byte for byte.  An optional baseline receipt supplies the
before timings for the native path.

Run:
    PYTHONPATH=. python3 experiments/native_default_batch_speed.py --cpu 1

Alternating pinned-round mode compares a baseline build and a candidate build
in separate subprocesses, reverses their order each round, and reports the
median per-row speedup for wrapper and direct batch encode and decode:

    PYTHONPATH=.:native-out python3 experiments/native_default_batch_speed.py \
        --alternating-median \
        --baseline-source /path/to/pre-change-source \
        --baseline-native-dir /path/to/pre-change-native-out \
        --rounds 6 --cpu 1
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

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-native-default-batch-speed@1"
ALTERNATING_SCHEMA = "mycelium-native-default-batch-alternating@1"
WORKSTREAM = "native-default-batch-codec"
DEFAULT_OUT = ROOT / "labs" / "data" / "native_default_batch_speed.json"

KERNELS = (
    {
        "kernel": "d4-6",
        "codec": "packed-d4",
        "base_bits": 6,
        "residual_bits": 5,
        "has_residual": False,
    },
    {
        "kernel": "e8-6",
        "codec": "packed-e8",
        "base_bits": 6,
        "residual_bits": 5,
        "has_residual": False,
    },
    {
        "kernel": "e8-6+5",
        "codec": "packed-residual-e8",
        "base_bits": 6,
        "residual_bits": 5,
        "has_residual": True,
    },
)
DIMS = (64, 128)
SEED = 20261220
COUNT = 1024
TRIALS = 7
ENCODE_CALLS_PER_SAMPLE = 2
DECODE_CALLS_PER_SAMPLE = 8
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
    return rng.normal(size=(count, dim))


def _sha256_f64(array: np.ndarray) -> str:
    array = np.ascontiguousarray(array, dtype="<f8")
    digest = hashlib.sha256()
    digest.update(str(array.shape).encode("ascii"))
    digest.update(array.tobytes())
    return digest.hexdigest()


def _sha256_codes(codes: list[bytes]) -> str:
    return hashlib.sha256(b"".join(codes)).hexdigest()


def _timed_ms(fn, trials: int, calls: int) -> tuple[float, float]:
    fn()
    samples: list[float] = []
    enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(trials):
            start = time.perf_counter()
            for _ in range(calls):
                fn()
            samples.append((time.perf_counter() - start) * 1000.0 / calls)
    finally:
        if enabled:
            gc.enable()
    return round(min(samples), 4), round(statistics.median(samples), 4)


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


def _alternating_timed_ms(
    fn, repeats: int, calls: int
) -> tuple[float, float]:
    fn()
    samples: list[float] = []
    enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(repeats):
            start = time.perf_counter()
            for _ in range(calls):
                fn()
            samples.append((time.perf_counter() - start) * 1000.0 / calls)
    finally:
        if enabled:
            gc.enable()
    return round(min(samples), 4), round(statistics.median(samples), 4)


def _native_core_file() -> str | None:
    core = getattr(native, "_core", None)
    path = getattr(core, "__file__", None) if core is not None else None
    return str(Path(path).resolve()) if path else None


def _make_fitted(dim: int, spec: dict[str, Any], vectors: np.ndarray):
    codec = make_codec(
        spec["codec"],
        dim,
        spec["base_bits"],
        spec["residual_bits"],
    )
    codec.fit(vectors)
    return codec


def _row_key(dim: int, kernel: str) -> str:
    return f"{dim}/{kernel}"


def _baseline_rows(path: Path) -> dict[tuple[int, str], dict[str, Any]]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {
        (int(row["dim"]), str(row["kernel"])): row
        for row in payload.get("rows", [])
    }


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
        for spec in KERNELS:
            codec = _make_fitted(dim, spec, vectors)
            direct = native.for_codec(codec)
            if direct is None:
                raise RuntimeError("native extension is not built or disabled")
            codes = codec.encode_batch(vectors)
            direct_codes = direct.encode_batch(np.ascontiguousarray(vectors))
            decoded = codec.decode_batch(codes)
            direct_decoded = direct.decode_batch(codes)
            wrapper_encode_min, wrapper_encode_median = _alternating_timed_ms(
                lambda codec=codec, vectors=vectors: codec.encode_batch(vectors),
                repeats,
                ENCODE_CALLS_PER_SAMPLE,
            )
            wrapper_decode_min, wrapper_decode_median = _alternating_timed_ms(
                lambda codec=codec, codes=codes: codec.decode_batch(codes),
                repeats,
                DECODE_CALLS_PER_SAMPLE,
            )
            direct_encode_min, direct_encode_median = _alternating_timed_ms(
                lambda direct=direct, vectors=vectors: direct.encode_batch(
                    np.ascontiguousarray(vectors)
                ),
                repeats,
                ENCODE_CALLS_PER_SAMPLE,
            )
            direct_decode_min, direct_decode_median = _alternating_timed_ms(
                lambda direct=direct, codes=codes: direct.decode_batch(codes),
                repeats,
                DECODE_CALLS_PER_SAMPLE,
            )
            key = _row_key(dim, spec["kernel"])
            cases[key] = {
                "dim": int(dim),
                "kernel": spec["kernel"],
                "codec": spec["codec"],
                "base_bits": int(spec["base_bits"]),
                "residual_bits": (
                    int(spec["residual_bits"]) if spec["has_residual"] else None
                ),
                "bytes_per_code": int(codec.nbytes),
                "wrapper_encode_min_ms": wrapper_encode_min,
                "wrapper_encode_median_ms": wrapper_encode_median,
                "wrapper_decode_min_ms": wrapper_decode_min,
                "wrapper_decode_median_ms": wrapper_decode_median,
                "direct_encode_min_ms": direct_encode_min,
                "direct_encode_median_ms": direct_encode_median,
                "direct_decode_min_ms": direct_decode_min,
                "direct_decode_median_ms": direct_decode_median,
                "codes_sha256": _sha256_codes(codes),
                "decoded_sha256": _sha256_f64(decoded),
                "direct_codes_match": list(direct_codes) == list(codes),
                "direct_decoded_match": direct_decoded.tobytes()
                == decoded.tobytes(),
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
        for spec in KERNELS:
            key = _row_key(dim, spec["kernel"])
            baseline_cases = [run["cases"][key] for run in runs["baseline"]]
            candidate_cases = [run["cases"][key] for run in runs["candidate"]]
            all_cases = baseline_cases + candidate_cases
            decoded_sha = {case["decoded_sha256"] for case in all_cases}
            codes_sha = {case["codes_sha256"] for case in all_cases}
            row: dict[str, Any] = {
                "dim": int(dim),
                "kernel": spec["kernel"],
                "codec": spec["codec"],
                "base_bits": int(spec["base_bits"]),
                "residual_bits": (
                    int(spec["residual_bits"]) if spec["has_residual"] else None
                ),
                "key": key,
                "decoded_sha256": next(iter(decoded_sha)),
                "decoded_sha256_match": len(decoded_sha) == 1,
                "codes_sha256_match": len(codes_sha) == 1,
            }
            for metric in (
                "wrapper_encode",
                "wrapper_decode",
                "direct_encode",
                "direct_decode",
            ):
                baseline_values = [
                    case[f"{metric}_min_ms"] for case in baseline_cases
                ]
                candidate_values = [
                    case[f"{metric}_min_ms"] for case in candidate_cases
                ]
                speedups = [
                    baseline / candidate
                    for baseline, candidate in zip(
                        baseline_values, candidate_values
                    )
                ]
                row[f"baseline_{metric}_ms"] = round(
                    statistics.median(baseline_values), 4
                )
                row[f"candidate_{metric}_ms"] = round(
                    statistics.median(candidate_values), 4
                )
                row[f"{metric}_round_speedups"] = [
                    round(value, 4) for value in speedups
                ]
                row[f"{metric}_median_speedup"] = round(
                    statistics.median(speedups), 3
                )
            rows.append(row)
    metrics = (
        "wrapper_encode",
        "wrapper_decode",
        "direct_encode",
        "direct_decode",
    )
    summary: dict[str, Any] = {}
    for metric in metrics:
        values = [row[f"{metric}_median_speedup"] for row in rows]
        summary[f"{metric}_median_speedup_min"] = round(min(values), 3)
        summary[f"{metric}_median_speedup_max"] = round(max(values), 3)
        summary[f"{metric}_median_speedup_median"] = round(
            statistics.median(values), 3
        )
        summary[f"{metric}_range"] = f"{min(values):.2f}x-{max(values):.2f}x"
    checks = {
        "rows_present": len(rows) == len(dims) * len(KERNELS),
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
    }
    for metric in metrics:
        checks[f"all_{metric}_rows_faster"] = all(
            row[f"{metric}_median_speedup"] > 1.0 for row in rows
        )
    receipt: dict[str, Any] = {
        "schema": ALTERNATING_SCHEMA,
        "mode": "alternating-pinned-round",
        "workstream": WORKSTREAM,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "argv": list(sys.argv),
        "version": mycelium.__version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "seed": int(seed),
        "count": int(count),
        "dims": [int(dim) for dim in dims],
        "kernels": [spec["kernel"] for spec in KERNELS],
        "rounds": int(rounds),
        "repeats_per_round": int(repeats),
        "encode_calls_per_sample": ENCODE_CALLS_PER_SAMPLE,
        "decode_calls_per_sample": DECODE_CALLS_PER_SAMPLE,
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
            "Each row reports the median of the per-round speedup ratios; ranges are the min and max of those row medians.",
            "Timings are best-of-repeats measurements on a shared runner, not production latency claims.",
            "Encoded codes and decoded arrays are checked byte for byte between baseline and candidate.",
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
                "workstream": WORKSTREAM,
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


def run(
    *,
    count: int = COUNT,
    trials: int = TRIALS,
    seed: int = SEED,
    dims: tuple[int, ...] = DIMS,
    out: str | None = str(DEFAULT_OUT),
    baseline: str | None = None,
) -> dict[str, Any]:
    if count <= 0 or trials <= 0:
        raise ValueError("count and trials must be positive")
    started = time.perf_counter()
    baseline_rows = _baseline_rows(Path(baseline)) if baseline else {}
    rows: list[dict[str, Any]] = []
    for dim in dims:
        vectors = _vectors(dim, count, seed)
        for spec in KERNELS:
            with native_mode("off"):
                python_codec = _make_fitted(dim, spec, vectors)
                py_codes = python_codec.encode_batch(vectors)
                py_encode_min, py_encode_median = _timed_ms(
                    lambda codec=python_codec, vectors=vectors: codec.encode_batch(
                        vectors
                    ),
                    trials,
                    ENCODE_CALLS_PER_SAMPLE,
                )
                py_decode_min, py_decode_median = _timed_ms(
                    lambda codec=python_codec, codes=py_codes: codec.decode_batch(
                        codes
                    ),
                    trials,
                    DECODE_CALLS_PER_SAMPLE,
                )
                py_decoded = python_codec.decode_batch(py_codes)
            with native_mode("on"):
                if not native.available():
                    raise RuntimeError("native extension is not built")
                native_codec = _make_fitted(dim, spec, vectors)
                native_codes = native_codec.encode_batch(vectors)
                native_encode_min, native_encode_median = _timed_ms(
                    lambda codec=native_codec, vectors=vectors: codec.encode_batch(
                        vectors
                    ),
                    trials,
                    ENCODE_CALLS_PER_SAMPLE,
                )
                native_decode_min, native_decode_median = _timed_ms(
                    lambda codec=native_codec, codes=native_codes: codec.decode_batch(
                        codes
                    ),
                    trials,
                    DECODE_CALLS_PER_SAMPLE,
                )
                native_decoded = native_codec.decode_batch(native_codes)
                direct = native.for_codec(native_codec)
                if direct is None:
                    raise RuntimeError("native direct codec is unavailable")
                direct_vector_array = np.ascontiguousarray(vectors)
                direct_codes = direct.encode_batch(direct_vector_array)
                direct_encode_min, direct_encode_median = _timed_ms(
                    lambda direct=direct, array=direct_vector_array: direct.encode_batch(
                        array
                    ),
                    trials,
                    ENCODE_CALLS_PER_SAMPLE,
                )
                direct_decode_min, direct_decode_median = _timed_ms(
                    lambda direct=direct, codes=native_codes: direct.decode_batch(
                        codes
                    ),
                    trials,
                    DECODE_CALLS_PER_SAMPLE,
                )
                direct_decoded = direct.decode_batch(native_codes)
                sample_count = min(16, count)
                scalar_batch_parity = all(
                    native_codec.encode(vectors[index]) == py_codes[index]
                    and native_codec.decode(py_codes[index]).tobytes()
                    == py_decoded[index].tobytes()
                    for index in range(sample_count)
                )
                empty_vectors = np.empty((0, dim), dtype=float)
                native_empty_codes = native_codec.encode_batch(empty_vectors)
                direct_empty_codes = direct.encode_batch(empty_vectors)
                native_empty_decoded = native_codec.decode_batch([])
                direct_empty_decoded = direct.decode_batch([])
                empty_batch_ok = (
                    native_empty_codes == []
                    and list(direct_empty_codes) == []
                    and native_empty_decoded.shape == (0, dim)
                    and direct_empty_decoded.shape == (0, dim)
                    and native_empty_decoded.dtype == np.float64
                    and direct_empty_decoded.dtype == np.float64
                    and native_empty_decoded.flags.c_contiguous
                    and direct_empty_decoded.flags.c_contiguous
                )
                key = (dim, spec["kernel"])
                baseline_row = baseline_rows.get(key, {})
                row: dict[str, Any] = {
                    "dim": int(dim),
                    "kernel": spec["kernel"],
                    "codec": spec["codec"],
                    "base_bits": int(spec["base_bits"]),
                    "residual_bits": (
                        int(spec["residual_bits"]) if spec["has_residual"] else None
                    ),
                    "count": int(count),
                    "trials": int(trials),
                    "bytes_per_code": int(native_codec.nbytes),
                    "encode_calls_per_sample": ENCODE_CALLS_PER_SAMPLE,
                    "decode_calls_per_sample": DECODE_CALLS_PER_SAMPLE,
                    "python_encode_batch_min_ms": py_encode_min,
                    "python_encode_batch_median_ms": py_encode_median,
                    "python_decode_batch_min_ms": py_decode_min,
                    "python_decode_batch_median_ms": py_decode_median,
                    "native_encode_batch_min_ms": native_encode_min,
                    "native_encode_batch_median_ms": native_encode_median,
                    "native_decode_batch_min_ms": native_decode_min,
                    "native_decode_batch_median_ms": native_decode_median,
                    "direct_encode_batch_min_ms": direct_encode_min,
                    "direct_encode_batch_median_ms": direct_encode_median,
                    "direct_decode_batch_min_ms": direct_decode_min,
                    "direct_decode_batch_median_ms": direct_decode_median,
                    "native_encode_speedup_vs_python": round(
                        py_encode_min / native_encode_min, 3
                    ),
                    "native_decode_speedup_vs_python": round(
                        py_decode_min / native_decode_min, 3
                    ),
                    "direct_encode_speedup_vs_python": round(
                        py_encode_min / direct_encode_min, 3
                    ),
                    "direct_decode_speedup_vs_python": round(
                        py_decode_min / direct_decode_min, 3
                    ),
                    "python_codes_sha256": _sha256_codes(py_codes),
                    "native_codes_sha256": _sha256_codes(native_codes),
                    "direct_codes_sha256": _sha256_codes(list(direct_codes)),
                    "python_decoded_sha256": _sha256_f64(py_decoded),
                    "native_decoded_sha256": _sha256_f64(native_decoded),
                    "direct_decoded_sha256": _sha256_f64(direct_decoded),
                    "codes_match": list(native_codes) == list(py_codes)
                    and list(direct_codes) == list(py_codes),
                    "decoded_match": native_decoded.tobytes()
                    == py_decoded.tobytes()
                    and direct_decoded.tobytes() == py_decoded.tobytes(),
                    "shape": list(native_decoded.shape),
                    "dtype": str(native_decoded.dtype),
                    "c_contiguous": bool(native_decoded.flags.c_contiguous),
                    "scalar_batch_parity": bool(scalar_batch_parity),
                    "empty_batch_parity": bool(empty_batch_ok),
                    "vectors_sha256": _sha256_f64(vectors),
                    "baseline_receipt": (
                        Path(baseline).name if baseline_row else None
                    ),
                }
                for metric in (
                    "native_encode_batch",
                    "native_decode_batch",
                    "direct_encode_batch",
                    "direct_decode_batch",
                ):
                    before = baseline_row.get(f"{metric}_min_ms")
                    now = row[f"{metric}_min_ms"]
                    row[f"baseline_{metric}_min_ms"] = before
                    row[f"{metric}_speedup_vs_baseline"] = (
                        round(before / now, 3)
                        if isinstance(before, (int, float)) and now > 0
                        else None
                    )
                rows.append(row)
    checks = {
        "rows_present": len(rows) == len(dims) * len(KERNELS),
        "codes_match_python": all(row["codes_match"] for row in rows),
        "decoded_match_python": all(row["decoded_match"] for row in rows),
        "scalar_batch_parity": all(
            row["scalar_batch_parity"] for row in rows
        ),
        "empty_batch_parity": all(row["empty_batch_parity"] for row in rows),
        "shape_dtype_contiguous": all(
            row["shape"] == [row["count"], row["dim"]]
            and row["dtype"] == "float64"
            and row["c_contiguous"]
            for row in rows
        ),
        "native_encode_faster_than_python": all(
            row["native_encode_batch_min_ms"]
            < row["python_encode_batch_min_ms"]
            for row in rows
        ),
        "native_decode_faster_than_python": all(
            row["native_decode_batch_min_ms"]
            < row["python_decode_batch_min_ms"]
            for row in rows
        ),
    }
    if baseline_rows:
        for metric in (
            "native_encode_batch",
            "native_decode_batch",
            "direct_encode_batch",
            "direct_decode_batch",
        ):
            speedups = [
                row[f"{metric}_speedup_vs_baseline"]
                for row in rows
                if isinstance(row[f"{metric}_speedup_vs_baseline"], (int, float))
            ]
            if speedups:
                checks[f"{metric}_median_faster"] = (
                    statistics.median(speedups) > 1.0
                )
    receipt: dict[str, Any] = {
        "schema": SCHEMA,
        "workstream": WORKSTREAM,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "command": "PYTHONPATH=. python3 experiments/native_default_batch_speed.py",
        "version": mycelium.__version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "native_available": bool(native.available()),
        "seed": int(seed),
        "count": int(count),
        "trials": int(trials),
        "encode_calls_per_sample": ENCODE_CALLS_PER_SAMPLE,
        "decode_calls_per_sample": DECODE_CALLS_PER_SAMPLE,
        "dims": [int(dim) for dim in dims],
        "kernels": [spec["kernel"] for spec in KERNELS],
        "baseline_receipt": Path(baseline).name if baseline_rows else None,
        "rows": rows,
        "checks": checks,
        "caveats": [
            "Latencies are single-run best and median measurements on a shared runner, not production latency claims.",
            "The optional baseline receipt comes from the same script before this batch change; small gains are within shared-runner noise, so baseline checks use the median speedup.",
            "Encoded codes and decoded arrays are compared byte for byte against Python, including shape, dtype, and C-contiguity.",
            "Existing lanes, defaults, codecs, code widths, snapshot formats, and encoded or decoded bytes are unchanged.",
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
                "schema": SCHEMA,
                "workstream": WORKSTREAM,
                "checks": checks,
                "rows": len(rows),
                "out": str(out) if out is not None else None,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return receipt


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=COUNT)
    parser.add_argument("--trials", type=int, default=TRIALS)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument(
        "--dims",
        type=lambda value: tuple(
            int(part) for part in value.split(",") if part.strip()
        ),
        default=DIMS,
    )
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--baseline-receipt", default=None)
    parser.add_argument("--alternating-median", action="store_true")
    parser.add_argument("--rounds", type=int, default=ALTERNATING_ROUNDS)
    parser.add_argument("--cpu", type=int, default=None)
    parser.add_argument("--no-pin", action="store_true")
    parser.add_argument("--baseline-python", default=sys.executable)
    parser.add_argument("--baseline-source", default=None)
    parser.add_argument("--baseline-native-dir", default=None)
    parser.add_argument("--candidate-python", default=sys.executable)
    parser.add_argument("--candidate-source", default=None)
    parser.add_argument("--candidate-native-dir", default=None)
    parser.add_argument("--alternating-worker", action="store_true", help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.count <= 0 or args.trials <= 0:
        parser.error("count and trials must be positive")
    if not args.dims or any(dim <= 0 for dim in args.dims):
        parser.error("dims must be positive integers")
    if args.alternating_worker:
        payload = _alternating_worker(
            count=args.count,
            repeats=args.trials,
            seed=args.seed,
            dims=args.dims,
            cpu=None if args.no_pin else args.cpu,
        )
        print(json.dumps(payload, sort_keys=True))
        return 0
    if args.alternating_median:
        cpu = None if args.no_pin else args.cpu
        run_alternating(
            baseline_python=args.baseline_python,
            baseline_source=args.baseline_source,
            baseline_native_dir=args.baseline_native_dir,
            candidate_python=args.candidate_python,
            candidate_source=args.candidate_source,
            candidate_native_dir=args.candidate_native_dir,
            count=args.count,
            repeats=args.trials,
            seed=args.seed,
            dims=args.dims,
            rounds=args.rounds,
            cpu=cpu,
            out=args.out,
        )
        return 0
    if args.cpu is not None and not args.no_pin:
        _pin_cpu(args.cpu)
    run(
        count=args.count,
        trials=args.trials,
        seed=args.seed,
        dims=args.dims,
        out=args.out,
        baseline=args.baseline_receipt,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
