"""Measure the IVF int8 quantizer build time and transient RSS."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from mycelium import MyceliumDB, __version__
from mycelium.store import native


def _peak_rss_mb() -> float | None:
    try:
        with open("/proc/self/status", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) / 1024.0
    except OSError:
        return None
    return None


def _reset_peak_rss() -> None:
    try:
        with open("/proc/self/clear_refs", "w", encoding="utf-8") as handle:
            handle.write("5")
    except OSError:
        pass


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", required=True)
    parser.add_argument("--mode", choices=("native", "numpy"), default="native")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    db = MyceliumDB(args.path, readonly=True)
    index = db.store._index
    index._ensure_decoded_order()
    matrix = index._decoded_chunks[0]
    _reset_peak_rss()
    base = _peak_rss_mb()
    started = time.perf_counter()
    if args.mode == "native":
        result = native.quantize_i8(matrix)
        if result is None:
            raise SystemExit("native int8 quantizer is unavailable")
        quantized, scale = result
    else:
        quantized, scale = native._python_quantize_i8(matrix)
    elapsed = time.perf_counter() - started
    peak = _peak_rss_mb()
    receipt = {
        "schema": "mycelium-q8-quantize@1",
        "code_version": __version__,
        "path": args.path,
        "mode": args.mode,
        "shape": list(matrix.shape),
        "seconds": round(elapsed, 6),
        "base_rss_mb": round(base, 1) if base is not None else None,
        "peak_rss_mb": round(peak, 1) if peak is not None else None,
        "transient_rss_mb": (
            round(peak - base, 1) if base is not None and peak is not None else None
        ),
        "q8_bytes": int(quantized.nbytes),
        "scale_bytes": int(scale.nbytes),
    }
    Path(args.out).write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt))
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
