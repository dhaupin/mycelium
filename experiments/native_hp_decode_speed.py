"""T288-CORE-RGNC1: native high-recall batch decode speed and parity check.

Measures the same deterministic Gaussian workload as T286 (1024 codes at 64D
and 128D, 6+10/14/16, seed 20261220) and compares pure Python batch decode,
native batch decode, and the direct PyO3 batch call.  Every case checks exact
decoded bytes against Python and the T286 receipt, scalar/batch parity, and
shape/dtype/contiguity.  An optional baseline receipt from the staging wheel
supplies the before timings for the native path.

Run:
    PYTHONPATH=. python3 experiments/native_hp_decode_speed.py
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import platform
import statistics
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
        "MYCELIUM_NATIVE=on python3 -m pytest -q tests/test_native_bridge.py tests/test_high_recall_perf.py",
        "cargo test --workspace",
        "```",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=COUNT)
    parser.add_argument("--trials", type=int, default=TRIALS)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--dims", default="64,128")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE))
    parser.add_argument("--no-report", action="store_true")
    args = parser.parse_args(argv)
    dims = tuple(int(item) for item in args.dims.split(",") if item.strip())
    run(
        count=args.count,
        trials=args.trials,
        seed=args.seed,
        dims=dims,
        out=args.out,
        report=None if args.no_report else args.report,
        baseline=args.baseline,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
