"""Compare the optional native codec with the pure-Python fallback.

    PYTHONPATH=/tmp/mycelium_py python -m experiments.native_bench --write

The script requires a built ``mycelium_core`` extension. It measures the codec
kernel, snapshot decode, the DB put/save/load/nearest path, and ANN search.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
from pathlib import Path

import numpy as np

from mycelium.portable import read_snapshot
from mycelium.portable_reader import PortableSnapshot
from mycelium.store import MyceliumKV, native
from mycelium.store.packed import PackedD4Codec, PackedE8Codec, PackedResidualE8Codec

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "labs/data/succession_node/single.mycs"
OUTPUT = ROOT / "labs/reports/e1-native-bench.json"


def _timed(fn, iterations: int) -> float:
    fn()
    start = time.perf_counter_ns()
    for _ in range(iterations):
        fn()
    return (time.perf_counter_ns() - start) / iterations


def _codec_bench(codec, vectors, iterations: int) -> dict:
    codes = [codec.encode(vector) for vector in vectors]
    for _ in range(3):
        codec.encode_batch(vectors)
        codec.decode_batch(codes)
    return {
        "encode_ns": _timed(lambda: [codec.encode(vector) for vector in vectors], iterations)
        / len(vectors),
        "decode_ns": _timed(lambda: [codec.decode(code) for code in codes], iterations)
        / len(codes),
        "encode_batch_ns": _timed(lambda: codec.encode_batch(vectors), iterations)
        / len(vectors),
        "decode_batch_ns": _timed(lambda: codec.decode_batch(codes), iterations)
        / len(codes),
        "code_nbytes": codec.nbytes,
        "count": len(vectors),
    }


def _make_codecs(vectors) -> dict:
    return {
        "d4_6": PackedD4Codec(64, 6).fit(vectors),
        "e8_6_5": PackedResidualE8Codec(64, 6, 5).fit(vectors),
        "e8_base_6": PackedE8Codec(64, 6).fit(vectors),
    }


def _db_bench(vectors, iterations: int) -> dict:
    queries = vectors[:50]
    keys = [f"doc-{index:05d}" for index in range(len(vectors))]
    payloads = [{"cluster": index % 32} for index in range(len(vectors))]
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "bench.npz"
        store = MyceliumKV(64, index="flat", compact=True, auto_flush=False, log=False, fsync=False)
        start = time.perf_counter_ns()
        store.put_many(keys, vectors, payloads)
        store.save(path)
        put_save_ns = (time.perf_counter_ns() - start) / len(vectors)
        nearest_ns = _timed(lambda: [store.nearest(query, k=10) for query in queries], iterations)
        nearest_ns /= len(queries)
        load_ns = _timed(lambda: MyceliumKV.load(path), iterations)
    return {
        "put_save_ns": put_save_ns,
        "nearest_ns": nearest_ns,
        "load_ns": load_ns,
        "count": len(vectors),
    }


def _ann_bench(vectors, iterations: int) -> dict:
    queries = vectors[:50]
    keys = [f"doc-{index:05d}" for index in range(len(vectors))]
    configs = {
        "e8pq": {"index": "e8pq", "candidates": 100},
        "e8ivf": {"index": "e8ivf", "nlist": 16, "nprobe": 4, "candidates": 100},
        "ivf": {"index": "ivf", "nlist": 16, "nprobe": 4, "candidates": 100},
    }
    result = {}
    for name, kwargs in configs.items():
        store = MyceliumKV(
            64, auto_flush=False, log=False, fsync=False, **kwargs
        )
        store.put_many(keys, vectors)
        store.build_index()
        elapsed = _timed(
            lambda: [store.nearest(query, k=10) for query in queries], iterations
        )
        result[name] = {
            "nearest_ns": elapsed / len(queries),
            "scanned": store._index.last_scanned,
            "candidates": store._index.last_candidate_count,
        }
    return result


def _run(mode: str, iterations: int) -> dict:
    os.environ["MYCELIUM_NATIVE"] = mode
    rng = np.random.default_rng(42)
    vectors = rng.normal(size=(1000, 64))
    codecs = _make_codecs(vectors)
    lanes = {name: _codec_bench(codec, vectors, iterations) for name, codec in codecs.items()}
    for codec in codecs.values():
        codec._native()
    manifest, codes, magic = read_snapshot(SNAPSHOT)
    load = _timed(lambda: PortableSnapshot(SNAPSHOT, manifest, codes, magic), 5)
    db = _db_bench(vectors, iterations)
    ann = _ann_bench(vectors, iterations)
    return {
        "mode": mode,
        "lanes": lanes,
        "snapshot_load_ns": load,
        "db": db,
        "ann": ann,
    }


def _speedup(fallback: dict, accelerated: dict) -> dict:
    lanes = {}
    for name, base in fallback["lanes"].items():
        fast = accelerated["lanes"][name]
        lanes[name] = {
            key: base[key] / fast[key]
            for key in ("encode_ns", "decode_ns", "encode_batch_ns", "decode_batch_ns")
        }
    return {
        "lanes": lanes,
        "snapshot_load": fallback["snapshot_load_ns"] / accelerated["snapshot_load_ns"],
        "db": {
            key: fallback["db"][key] / accelerated["db"][key]
            for key in ("put_save_ns", "nearest_ns", "load_ns")
        },
        "ann": {
            name: {
                "nearest_ns": fallback["ann"][name]["nearest_ns"]
                / accelerated["ann"][name]["nearest_ns"]
            }
            for name in fallback["ann"]
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=5)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if not native.available():
        raise SystemExit("build the extension first: cargo build --release --features python")

    fallback = _run("off", args.iterations)
    accelerated = _run("on", args.iterations)
    result = {
        "implementation": "python-native",
        "iterations": args.iterations,
        "python": fallback,
        "native": accelerated,
        "speedup": _speedup(fallback, accelerated),
    }
    text = json.dumps(result, indent=2)
    if args.write:
        OUTPUT.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
