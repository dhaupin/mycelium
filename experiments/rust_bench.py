"""Benchmark the Rust spike against the Python and Node codecs.

    python -m experiments.rust_bench --iterations 1000 --write

The harness uses the committed conformance corpus and the same manifest
parameters in every runtime. It reports per-operation nanoseconds for encode
and decode; it does not refit any codec.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

from experiments.conformance.corpus import codec_from_manifest, load_corpus
from mycelium.portable import read_snapshot

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "experiments/conformance/golden"
OUTPUT = ROOT / "labs/reports/e1-rust-spike-bench.json"


def _python(iterations: int) -> dict:
    corpus = load_corpus()
    vectors = [np.asarray(vector, dtype=float) for vector in corpus["vectors"]]
    lanes = {}
    for name, meta in corpus["lanes"].items():
        manifest, codes, _ = read_snapshot(GOLDEN / meta["snapshot"])
        codec = codec_from_manifest(manifest)
        per_code = [
            codes[index * codec.nbytes : (index + 1) * codec.nbytes]
            for index in range(manifest["count"])
        ]
        for _ in range(10):
            for vector in vectors:
                codec.encode(vector)
            for code in per_code:
                codec.decode(code)
        start = time.perf_counter_ns()
        for _ in range(iterations):
            for vector in vectors:
                codec.encode(vector)
        encode_ns = (time.perf_counter_ns() - start) / (iterations * len(vectors))
        start = time.perf_counter_ns()
        for _ in range(iterations):
            for code in per_code:
                codec.decode(code)
        decode_ns = (time.perf_counter_ns() - start) / (iterations * len(per_code))
        lanes[name] = {
            "encode_ns": encode_ns,
            "decode_ns": decode_ns,
            "code_nbytes": codec.nbytes,
        }
    return {"implementation": "python", "iterations": iterations, "lanes": lanes}


def _node(iterations: int) -> dict:
    result = subprocess.run(
        ["node", str(ROOT / "experiments/rust_bench.mjs"), str(iterations)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def _node_wasm(iterations: int, wasm_dir: str) -> dict:
    result = subprocess.run(
        ["node", str(ROOT / "experiments/rust_wasm_bench.mjs"), str(iterations), wasm_dir],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def _rust(iterations: int) -> dict:
    result = subprocess.run(
        [
            "cargo",
            "run",
            "--release",
            "--quiet",
            "--example",
            "bench",
            "--",
            str(iterations),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=1000)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--wasm-dir", default=None)
    args = parser.parse_args()
    result = {"iterations": args.iterations, "python": _python(args.iterations)}
    if shutil.which("node"):
        result["node"] = _node(args.iterations)
    if shutil.which("cargo"):
        result["rust_native"] = _rust(args.iterations)
    if args.wasm_dir:
        result["rust_wasm"] = _node_wasm(args.iterations, args.wasm_dir)
    output = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.write:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(output, encoding="utf-8")
        print(OUTPUT)
    else:
        print(output)


if __name__ == "__main__":
    main()
