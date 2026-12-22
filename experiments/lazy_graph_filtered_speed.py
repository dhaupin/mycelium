"""Measure lazy compact-graph filtered search against eager materialization.

The benchmark builds a compact graph-like snapshot with a tiny fake persisted
graph index (no faiss needed), then measures filtered ``nearest(keys=...)`` in
fresh child processes. The eager child materializes the full vector matrix
first; the lazy child decodes only the selected candidate codes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from mycelium.store import MyceliumKV
import mycelium.store.kv as kv_module


class _FakePersistedGraph:
    persist_q8 = False

    def __init__(self, dim, **kwargs):
        self.dim = dim
        self._payloads = []
        self._length = 0

    def fit(self, vectors):
        return self

    def add(self, vectors, payloads=None):
        self._length += len(vectors)
        return self

    def add_matrix(self, matrix, payloads=None, keep_vectors=True):
        return self.add(matrix, payloads)

    def set_vector_rows(self, rows):
        return None

    def warm(self):
        return None

    def state_dict(self):
        return {
            "type": "graph",
            "index_blob": np.array([1], dtype=np.uint8),
        }

    def load_state(self, meta, arrays, vectors, payloads):
        assert arrays["index_blob"].size == 1
        self._payloads = list(payloads)
        self._length = len(payloads)
        return self

    def search(self, query, k=1, **kwargs):
        return ([0], [0.0])

    def search_batch(self, queries, k=1, **kwargs):
        return [([0], [0.0]) for _ in queries]


class _CountingCodec:
    def __init__(self, inner):
        self._inner = inner
        self.decode_calls = 0
        self.decoded_rows = 0

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def decode_batch(self, codes):
        self.decode_calls += 1
        self.decoded_rows += len(codes)
        return self._inner.decode_batch(codes)


def _selected_keys(count: int, candidates: int) -> list[str]:
    stride = max(1, count // max(1, candidates))
    return [f"k{index:07d}" for index in range(0, count, stride)][:candidates]


def _query(dim: int, dtype: np.dtype) -> np.ndarray:
    rng = np.random.default_rng(20261222)
    return rng.normal(size=dim).astype(dtype)


def _digest(matches) -> str:
    payload = [
        [match.key, repr(float(match.distance))]
        for match in matches
    ]
    encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _current_rss_kb() -> int:
    try:
        fields = Path("/proc/self/statm").read_text().split()
        return int(fields[1]) * os.sysconf("SC_PAGE_SIZE") // 1024
    except (OSError, ValueError, IndexError):
        return 0


def _run_child(args) -> int:
    kv_module.GraphIndex = _FakePersistedGraph
    path = Path(args.child_path)
    dtype = np.dtype(args.dtype)
    selected = _selected_keys(args.count, args.candidates)
    query = _query(args.dim, dtype)
    baseline_rss = _current_rss_kb()
    store = MyceliumKV.load(
        path, log=False, auto_flush=False, fsync=False
    )
    assert isinstance(store._vectors, kv_module._LazyDecodedVectors)
    counter = _CountingCodec(store._vectors._codec)
    store._vectors._codec = counter
    before_search_rss = _current_rss_kb()
    start = time.process_time()
    if args.mode == "eager":
        store._materialize_vectors()
    matches = store.nearest(query, k=args.k, keys=selected)
    elapsed_ms = (time.process_time() - start) * 1000
    search_rss_delta = max(0, _current_rss_kb() - before_search_rss)
    peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    lazy_after = isinstance(store._vectors, kv_module._LazyDecodedVectors)
    if args.mode == "lazy" and not lazy_after:
        raise SystemExit("lazy filtered search materialized the full matrix")
    result = {
        "mode": args.mode,
        "elapsed_ms": round(elapsed_ms, 3),
        "peak_rss_kb": peak_rss,
        "rss_delta_kb": max(0, peak_rss - baseline_rss),
        "search_rss_delta_kb": search_rss_delta,
        "decoded_rows": counter.decoded_rows,
        "decode_calls": counter.decode_calls,
        "lazy_after": lazy_after,
        "digest": _digest(matches),
        "returned": len(matches),
    }
    print(json.dumps(result, sort_keys=True))
    return 0


def _build(path: Path, count: int, dim: int, dtype: np.dtype) -> None:
    kv_module.GraphIndex = _FakePersistedGraph
    rng = np.random.default_rng(20261222)
    vectors = rng.normal(size=(count, dim)).astype(dtype)
    keys = [f"k{index:07d}" for index in range(count)]
    store = MyceliumKV(
        dim,
        index="graph",
        compact=True,
        path=path,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put_many(keys, vectors)
    store._ensure_index()
    store.flush()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--dtype", choices=("float32", "float64"), default="float64")
    parser.add_argument("--candidates", type=int, default=2500)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--out", default=None)
    parser.add_argument("--child-mode", choices=("eager", "lazy"), default=None)
    parser.add_argument("--child-path", default=None)
    args = parser.parse_args(argv)
    if args.child_mode:
        args.mode = args.child_mode
        return _run_child(args)

    dtype = np.dtype(args.dtype)
    with tempfile.TemporaryDirectory(prefix="lazy-graph-speed-") as tmp:
        path = Path(tmp) / "graph.npz"
        build_start = time.perf_counter()
        _build(path, args.count, args.dim, dtype)
        build_ms = (time.perf_counter() - build_start) * 1000
        rounds = []
        for round_index in range(args.rounds):
            order = ("lazy", "eager") if round_index % 2 == 0 else ("eager", "lazy")
            results = {}
            for mode in order:
                command = [
                    sys.executable,
                    str(Path(__file__)),
                    "--child-mode",
                    mode,
                    "--child-path",
                    str(path),
                    "--count",
                    str(args.count),
                    "--dim",
                    str(args.dim),
                    "--dtype",
                    args.dtype,
                    "--candidates",
                    str(args.candidates),
                    "--k",
                    str(args.k),
                ]
                child = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                )
                if child.returncode != 0:
                    raise SystemExit(
                        f"{mode} child failed: {child.stderr.strip()}"
                    )
                results[mode] = json.loads(child.stdout.strip().splitlines()[-1])
            if results["eager"]["digest"] != results["lazy"]["digest"]:
                raise SystemExit("eager and lazy digests differ")
            rounds.append({"round": round_index + 1, "results": results})

        def median(field, mode):
            values = sorted(item["results"][mode][field] for item in rounds)
            middle = len(values) // 2
            if len(values) % 2:
                return values[middle]
            return (values[middle - 1] + values[middle]) / 2

        summary = {
            "schema": "mycelium-lazy-graph-filtered@1",
            "corpus": {
                "count": args.count,
                "dim": args.dim,
                "dtype": args.dtype,
                "candidates": args.candidates,
                "k": args.k,
                "snapshot_bytes": path.stat().st_size,
                "build_ms": round(build_ms, 3),
            },
            "eager": {
                "median_ms": median("elapsed_ms", "eager"),
                "median_peak_rss_kb": median("peak_rss_kb", "eager"),
                "median_rss_delta_kb": median("rss_delta_kb", "eager"),
                "median_search_rss_delta_kb": median(
                    "search_rss_delta_kb", "eager"
                ),
                "median_decoded_rows": int(
                    median("decoded_rows", "eager")
                ),
            },
            "lazy": {
                "median_ms": median("elapsed_ms", "lazy"),
                "median_peak_rss_kb": median("peak_rss_kb", "lazy"),
                "median_rss_delta_kb": median("rss_delta_kb", "lazy"),
                "median_search_rss_delta_kb": median(
                    "search_rss_delta_kb", "lazy"
                ),
                "median_decoded_rows": int(
                    median("decoded_rows", "lazy")
                ),
                "lazy_after": all(
                    item["results"]["lazy"]["lazy_after"] for item in rounds
                ),
            },
            "speedup_median": round(
                median("elapsed_ms", "eager") / median("elapsed_ms", "lazy"), 2
            ),
            "digest_match": True,
            "rounds": rounds,
        }
        if args.out:
            Path(args.out).write_text(
                json.dumps(summary, indent=2, sort_keys=True) + "\n"
            )
        print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
