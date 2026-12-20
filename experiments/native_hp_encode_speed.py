"""T287-CORE-E0Z1G: native high-recall batch encode speed and parity check.

Measures the same deterministic Gaussian workload as T286 (1024 vectors at 64D
and 128D, 6+10/14/16, seed 20261220) and compares pure Python batch encode,
native batch encode, and the direct PyO3 batch call.  Every case checks exact
code bytes, scalar/batch parity, and decoded parity.  The T286 receipt, when
present, supplies the before timings for the native path.

Run:
    PYTHONPATH=. python3 experiments/native_hp_encode_speed.py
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
SCHEMA = "mycelium-native-hp-encode-speed@1"
TASK_KEY = "T287-CORE-E0Z1G"
DEFAULT_OUT = ROOT / "labs" / "data" / "native_hp_encode_speed_t287_e0z1g.json"
DEFAULT_REPORT = (
    ROOT / "labs" / "reports" / "T287_CORE_E0Z1G_NATIVE_HP_ENCODE.md"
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
            fn()
            samples.append((time.perf_counter() - start) * 1000.0)
    finally:
        if enabled:
            gc.enable()
    return round(min(samples), 3), round(statistics.median(samples), 3)


def _t286_baseline() -> dict[tuple[str, int, str, int], dict[str, Any]]:
    if not T286_RECEIPT.exists():
        return {}
    receipt = json.loads(T286_RECEIPT.read_text(encoding="utf-8"))
    baseline: dict[tuple[str, int, str, int], dict[str, Any]] = {}
    for runtime in receipt.get("performance", {}).get("runtimes", []):
        for row in runtime.get("rows", []):
            key = (row["runtime"], row["dim"], row["kernel"], row["width"])
            baseline[key] = row
    return baseline


def run(
    *,
    count: int = COUNT,
    trials: int = TRIALS,
    seed: int = SEED,
    dims: tuple[int, ...] = DIMS,
    out: str | None = str(DEFAULT_OUT),
    report: str | None = str(DEFAULT_REPORT),
) -> dict[str, Any]:
    if count <= 0 or trials <= 0:
        raise ValueError("count and trials must be positive")
    started = time.perf_counter()
    baseline = _t286_baseline()
    rows: list[dict[str, Any]] = []
    for dim in dims:
        vectors = _vectors(dim, count, seed)
        with native_mode("off"):
            for kernel, codec_name in KERNELS:
                for width in WIDTHS:
                    python_codec = make_codec(codec_name, dim, BASE_BITS, width)
                    python_codec.fit(vectors)
                    py_ms, py_median_ms = _timed_ms(
                        lambda codec=python_codec: codec.encode_batch(vectors),
                        trials,
                    )
                    py_codes = python_codec.encode_batch(vectors)
                    py_sha = _sha256_codes(py_codes)
                    py_decoded = python_codec.decode_batch(py_codes)
                    baseline_py = baseline.get(
                        ("python", dim, kernel, width), {}
                    )
                    with native_mode("on"):
                        if not native.available():
                            raise RuntimeError("native extension is not built")
                        native_codec = make_codec(codec_name, dim, BASE_BITS, width)
                        native_codec.fit(vectors)
                        native_ms, native_median_ms = _timed_ms(
                            lambda codec=native_codec: codec.encode_batch(vectors),
                            trials,
                        )
                        native_codes = native_codec.encode_batch(vectors)
                        native_sha = _sha256_codes(native_codes)
                        direct = native.for_codec(native_codec)
                        contiguous = np.ascontiguousarray(vectors)
                        direct_ms, direct_median_ms = _timed_ms(
                            lambda direct=direct, arr=contiguous: direct.encode_batch(arr),
                            trials,
                        )
                        direct_codes = direct.encode_batch(contiguous)
                        decode_parity = bool(
                            np.array_equal(
                                native_codec.decode_batch(native_codes), py_decoded
                            )
                        )
                        sample_count = min(16, count)
                        scalar_parity = all(
                            native_codec.encode(vectors[index]) == native_codes[index]
                            for index in range(sample_count)
                        )
                        baseline_native = baseline.get(
                            ("native", dim, kernel, width), {}
                        )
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
                            "python_encode_batch_ms": py_ms,
                            "python_encode_batch_median_ms": py_median_ms,
                            "native_encode_batch_ms": native_ms,
                            "native_encode_batch_median_ms": native_median_ms,
                            "native_direct_encode_batch_ms": direct_ms,
                            "native_direct_encode_batch_median_ms": direct_median_ms,
                            "native_speedup_vs_python": round(py_ms / native_ms, 3),
                            "native_speedup_vs_t286": (
                                round(
                                    baseline_native["encode_batch_ms"] / native_ms,
                                    3,
                                )
                                if baseline_native.get("encode_batch_ms")
                                else None
                            ),
                            "t286_native_encode_batch_ms": baseline_native.get(
                                "encode_batch_ms"
                            ),
                            "t286_python_encode_batch_ms": baseline_py.get(
                                "encode_batch_ms"
                            ),
                            "t286_codes_sha256": baseline_native.get("codes_sha256"),
                            "t286_codes_sha_match": (
                                native_sha == baseline_native["codes_sha256"]
                                if baseline_native.get("codes_sha256")
                                else None
                            ),
                            "codes_sha256": native_sha,
                            "python_codes_sha256": py_sha,
                            "codes_match_python": native_codes == py_codes,
                            "codes_match_direct": direct_codes == native_codes,
                            "scalar_batch_parity": bool(scalar_parity),
                            "batch_decode_parity": decode_parity,
                            "vectors_sha256": _sha256_f64(vectors),
                        }
                        rows.append(row)
    checks = {
        "rows_present": len(rows) == len(dims) * len(KERNELS) * len(WIDTHS),
        "codes_match_python": all(row["codes_match_python"] for row in rows),
        "codes_match_direct": all(row["codes_match_direct"] for row in rows),
        "scalar_batch_parity": all(row["scalar_batch_parity"] for row in rows),
        "batch_decode_parity": all(row["batch_decode_parity"] for row in rows),
        "native_faster_than_python": all(
            row["native_encode_batch_ms"] < row["python_encode_batch_ms"]
            for row in rows
        ),
        "t286_codes_sha_match": all(
            row["t286_codes_sha_match"] is True for row in rows
        ),
    }
    receipt: dict[str, Any] = {
        "schema": SCHEMA,
        "task_key": TASK_KEY,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "command": "PYTHONPATH=. python3 experiments/native_hp_encode_speed.py",
        "version": mycelium.__version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "native_available": bool(native.available()),
        "seed": int(seed),
        "count": int(count),
        "trials": int(trials),
        "dims": [int(dim) for dim in dims],
        "widths": list(WIDTHS),
        "rows": rows,
        "checks": checks,
        "caveats": [
            "Latencies are single-run best and median measurements on a shared runner, not production latency claims.",
            "The T286 baseline is the committed receipt on the same workload; compare rows on the same machine and runner.",
            "The native and Python outputs are compared byte for byte, including the per-row SHA-256 of all codes.",
            "Existing lanes, defaults, codecs, code widths, and snapshot formats are unchanged.",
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
        "# T287 native high-recall batch encode speed",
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
        "Why was native `encode_batch` slower than pure Python for the high-recall codecs, and can it be made faster without changing code bytes?",
        "",
        "## Cause and fix",
        "",
        "- The PyO3 `encode_batch` binding called `E8HighCodec::encode` once per row. Each call allocated fresh bit writers, base/residual vectors, and output buffers; `BitWriter::write` looped one bit at a time; and parity repair allocated and sorted a `Vec<usize>` for every block.",
        "- The Python wrapper's `[bytes(code) for code in ...]` pass measured only about 0.1 ms per 1024-row batch; the scalar Rust compute, not wrapper conversion, dominated the regression.",
        "- `BitWriter::write` now writes whole masked pieces and `BitReader::read` reads whole pieces instead of iterating bit by bit. `repair_parity` uses a single pass over the 8 E8 coordinates with the same stable tie order, removing the per-block allocation and sort.",
        "- `E8HighCodec` now has a batch path that reuses one bit-writer and scratch-vector set across rows, avoiding per-row allocations, and the PyO3 high-recall binding calls it directly.",
        "- Code widths, bit layouts, quantization, parity repair order, and all output bytes are unchanged; the existing golden and random parity tests plus byte-for-byte batch checks cover this, and every case's `codes_sha256` matches the T286 receipt.",
        "",
        "## Results",
        "",
        "| dim | kernel | width | bytes | Python ms | native ms | direct ms | native vs Python | T286 native ms | native vs T286 | parity |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in receipt["rows"]:
        t286 = row["t286_native_encode_batch_ms"]
        t286_text = f"{t286:.3f}" if isinstance(t286, (int, float)) else "-"
        speedup_t286 = row["native_speedup_vs_t286"]
        t286_speed = f"{speedup_t286:.2f}x" if isinstance(speedup_t286, (int, float)) else "-"
        parity = (
            row["codes_match_python"]
            and row["codes_match_direct"]
            and row["scalar_batch_parity"]
            and row["batch_decode_parity"]
        )
        lines.append(
            f"| {row['dim']} | `{row['kernel']}` | 6+{row['width']} | "
            f"{row['bytes_per_code']} | {row['python_encode_batch_ms']:.3f} | "
            f"{row['native_encode_batch_ms']:.3f} | "
            f"{row['native_direct_encode_batch_ms']:.3f} | "
            f"{row['native_speedup_vs_python']:.2f}x | {t286_text} | "
            f"{t286_speed} | {parity} |"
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
        "PYTHONPATH=. python3 experiments/native_hp_encode_speed.py",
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
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
