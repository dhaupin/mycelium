"""T286-CORE-75GS4: hard-query and high-recall performance regression harness.

The harness has three independent pieces:

* A deterministic near-tie query set.  Documents sit in 16 clusters and use
  orthonormal Hadamard directions around each cluster center; queries use
  near-equal direction coefficients, so the ordered top-10 is separated by
  squared-L2 gaps around 1e-9.  At 6+14 both high-recall codecs swap order on
  a large fraction of these queries while 6+16 stays exact-order.
* Python and native timing and memory measurements for both high-recall codecs
  at 64D and 128D across 6+10, 6+14, and 6+16.
* Snapshot-size measurements for the compact ``.npz`` snapshot and the
  ``MYCS3``/``MYCS4`` portable exports on a fixed corpus.

Existing lanes, defaults, codecs, and snapshot formats are unchanged.

Run:
    PYTHONPATH=. python3 experiments/high_recall_perf.py
    PYTHONPATH=. python3 experiments/high_recall_perf.py --python-only
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import tracemalloc
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

import mycelium
from experiments.near_exact_holdout import compare_predictions, top_k
from mycelium import MyceliumDB
from mycelium.portable import read_snapshot
from mycelium.store import native
from mycelium.store.codec_registry import make_codec
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "labs" / "data" / "hard_query_speed_t286_75gs4.json"
DEFAULT_REPORT = (
    ROOT / "labs" / "reports" / "T286_CORE_75GS4_HARD_QUERY_SPEED.md"
)
SCHEMA = "mycelium-high-recall-perf@1"
TASK_KEY = "T286-CORE-75GS4"

KERNELS: tuple[tuple[str, str], ...] = (
    ("e8-hp", "packed-residual-e8-hp"),
    ("e8-e8", "packed-residual-e8-e8"),
)
WIDTHS = (10, 14, 16)
BASE_BITS = 6
DIMS = (64, 128)
EXPECTED_CODE_NBYTES: dict[int, dict[str, dict[int, int]]] = {
    64: {
        "e8-hp": {10: 133, 14: 165, 16: 181},
        "e8-e8": {10: 134, 14: 166, 16: 182},
    },
    128: {
        "e8-hp": {10: 262, 14: 326, 16: 358},
        "e8-e8": {10: 264, 14: 328, 16: 360},
    },
}

K = 10
HARD_SEED = 20261220
HARD_CLUSTERS = 16
HARD_DOCS_PER_CLUSTER = 12
HARD_QUERIES_PER_CLUSTER = 4
HARD_RADIUS = 5e-4
HARD_QUERY_SCALE = 5e-4
HARD_COEFF_SPREAD = 0.20
HARD_COEFF_NOISE = 0.01

PERF_SEED = 20261220
PERF_COUNT = 1024
PERF_QUERIES = 64
PERF_TRIALS = 3

SNAPSHOT_SEED = 20261220
SNAPSHOT_COUNT = 32

# Bound checks used by the regression tests.  They are deliberately generous
# compared with measured local values so CI load does not make them flaky, but
# still catch order-of-magnitude regressions or memory blowups.
SPEED_CAPS_MS: dict[str, dict[str, float]] = {
    "python": {
        "fit": 500.0,
        "encode_batch": 500.0,
        "decode_batch": 300.0,
        "search": 750.0,
    },
    "native": {
        "fit": 500.0,
        "encode_batch": 500.0,
        "decode_batch": 300.0,
        "search": 750.0,
    },
}
TRACEMALLOC_PEAK_CAP_BYTES = 32 * 1024 * 1024
SNAPSHOT_OVERHEAD_CAPS = {
    "npz": 4096,
    "mycs3": 4096,
    "mycs4": 8192,
}

NODE_HARD_QUERY_SCRIPT = r"""
'use strict';
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const core = require(path.join(process.cwd(), 'shared/codec-core.js'));

const job = JSON.parse(fs.readFileSync(process.argv[1], 'utf8'));
const results = [];
for (const config of job.configs) {
  const kernel = config.kernel;
  const codec = kernel === 'e8-hp'
    ? core.e8HPCodecFromManifest(config.manifest)
    : core.e8E8CodecFromManifest(config.manifest);
  const encode = kernel === 'e8-hp' ? core.encodeE8HP : core.encodeE8E8;
  const decode = kernel === 'e8-hp' ? core.decodeE8HP : core.decodeE8E8;
  const codeHash = crypto.createHash('sha256');
  const decoded = [];
  for (const vector of job.vectors) {
    const code = encode(codec, vector);
    codeHash.update(Buffer.from(code));
    decoded.push(Array.from(decode(codec, code)));
  }
  const topK = (query) => {
    const distances = decoded.map((doc, index) => {
      let sum = 0;
      for (let coord = 0; coord < query.length; coord += 1) {
        const delta = query[coord] - doc[coord];
        sum += delta * delta;
      }
      return [sum, index];
    });
    distances.sort((a, b) => (a[0] - b[0]) || (a[1] - b[1]));
    return distances.slice(0, job.k).map((item) => item[1]);
  };
  let top1Hits = 0;
  let top10Hits = 0;
  let zeroMiss = 0;
  let exactOrder = 0;
  for (let index = 0; index < job.queries.length; index += 1) {
    const predicted = topK(job.queries[index]);
    const truth = job.truth[index];
    const truthSet = new Set(truth);
    let overlap = 0;
    for (const item of predicted) if (truthSet.has(item)) overlap += 1;
    top10Hits += overlap;
    if (overlap === job.k) zeroMiss += 1;
    if (predicted[0] === truth[0]) top1Hits += 1;
    if (predicted.length === truth.length &&
        predicted.every((item, position) => item === truth[position])) {
      exactOrder += 1;
    }
  }
  const nQueries = job.queries.length;
  results.push({
    kernel,
    width: config.width,
    codes_sha256: codeHash.digest('hex'),
    n_queries: nQueries,
    k: job.k,
    top1_hits: top1Hits,
    top10_hits: top10Hits,
    zero_miss_queries: zeroMiss,
    missed_queries: nQueries - zeroMiss,
    exact_order_queries: exactOrder,
    exact_order_failures: nQueries - exactOrder,
    swapped_order_queries: zeroMiss - exactOrder,
  });
}
process.stdout.write(JSON.stringify({ results }));
"""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_f64(array: np.ndarray) -> str:
    array = np.ascontiguousarray(array, dtype="<f8")
    digest = hashlib.sha256()
    digest.update(str(array.shape).encode("ascii"))
    digest.update(array.tobytes())
    return digest.hexdigest()


def _sha256_f32(array: np.ndarray) -> str:
    array = np.ascontiguousarray(array, dtype="<f4")
    digest = hashlib.sha256()
    digest.update(str(array.shape).encode("ascii"))
    digest.update(array.tobytes())
    return digest.hexdigest()


def _sq_l2(queries: np.ndarray, vectors: np.ndarray) -> np.ndarray:
    queries = np.asarray(queries, dtype=np.float64)
    vectors = np.asarray(vectors, dtype=np.float64)
    difference = queries[:, None, :] - vectors[None, :, :]
    return np.einsum("qnd,qnd->qn", difference, difference, optimize=False)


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


def _hadamard_directions(dim: int, count: int) -> np.ndarray:
    if dim < count or dim & (dim - 1):
        raise ValueError("dim must be a power of two at least docs_per_cluster")
    matrix = np.array([[1]], dtype=np.int64)
    while matrix.shape[0] < dim:
        matrix = np.block([[matrix, matrix], [matrix, -matrix]])
    return matrix[:count].astype(np.float64) / np.sqrt(float(dim))


def _margin_summary(
    ordered_distances: np.ndarray, k: int
) -> dict[str, Any]:
    top_gap = ordered_distances[:, k] - ordered_distances[:, k - 1]
    adjacent = np.diff(ordered_distances[:, :k], axis=1)
    min_adjacent = adjacent.min(axis=1)
    nearest = ordered_distances[:, 0]
    safe_nearest = np.where(nearest > 0, nearest, 1.0)
    relative = top_gap / safe_nearest
    points = (0, 1, 5, 25, 50, 75, 95, 100)

    def pct(values: np.ndarray) -> dict[str, float]:
        return {
            str(point): float(np.percentile(values, point)) for point in points
        }

    return {
        "n_queries": int(len(top_gap)),
        "k": int(k),
        "top10_boundary_gap": pct(top_gap),
        "min_adjacent_top10_gap": pct(min_adjacent),
        "relative_top10_boundary_gap": pct(relative),
        "nearest_distance": pct(nearest),
        "queries_with_top10_margin_below_1e-8": int(np.sum(top_gap < 1e-8)),
        "queries_with_top10_margin_below_1e-7": int(np.sum(top_gap < 1e-7)),
        "queries_with_top10_margin_below_1e-6": int(np.sum(top_gap < 1e-6)),
    }


def build_hard_query_set(
    dim: int,
    *,
    seed: int = HARD_SEED,
    clusters: int = HARD_CLUSTERS,
    docs_per_cluster: int = HARD_DOCS_PER_CLUSTER,
    queries_per_cluster: int = HARD_QUERIES_PER_CLUSTER,
    radius: float = HARD_RADIUS,
    query_scale: float = HARD_QUERY_SCALE,
    coeff_spread: float = HARD_COEFF_SPREAD,
    coeff_noise: float = HARD_COEFF_NOISE,
    k: int = K,
) -> dict[str, Any]:
    """Build the deterministic near-tie vector/query set for one dimension."""
    dim = int(dim)
    if dim <= 0 or dim % 8:
        raise ValueError("dim must be a positive multiple of 8")
    if clusters <= 0 or docs_per_cluster <= k:
        raise ValueError("need clusters and docs_per_cluster > k")
    directions = _hadamard_directions(dim, docs_per_cluster)
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(clusters, dim))
    coefficients = 1.0 + np.linspace(
        -coeff_spread, coeff_spread, docs_per_cluster
    )
    documents: list[np.ndarray] = []
    queries: list[np.ndarray] = []
    for cluster in range(clusters):
        center = centers[cluster]
        documents.append(center + radius * directions)
        for _ in range(queries_per_cluster):
            coeff = coefficients + rng.normal(
                scale=coeff_noise, size=docs_per_cluster
            ) * coeff_spread
            coeff = coeff / np.linalg.norm(coeff)
            queries.append(center + query_scale * (coeff @ directions))
    vectors = np.concatenate(documents, axis=0)
    query_array = np.asarray(queries, dtype=np.float64)
    distances = _sq_l2(query_array, vectors)
    order = np.argsort(distances, axis=1, kind="stable")
    truth = order[:, : min(k, len(vectors))]
    ordered = np.take_along_axis(
        distances, order[:, : min(k + 1, len(vectors))], axis=1
    )
    keys = [f"hard-{dim}-{index:03d}" for index in range(len(vectors))]
    return {
        "dim": dim,
        "vectors": vectors,
        "queries": query_array,
        "keys": keys,
        "truth": truth,
        "distances": distances,
        "margins": _margin_summary(ordered, k),
        "construction": {
            "name": "orthogonal-direction-near-tie-clusters",
            "seed": int(seed),
            "dim": dim,
            "clusters": int(clusters),
            "docs_per_cluster": int(docs_per_cluster),
            "queries_per_cluster": int(queries_per_cluster),
            "radius": float(radius),
            "query_scale": float(query_scale),
            "coeff_spread": float(coeff_spread),
            "coeff_noise": float(coeff_noise),
            "k": int(k),
            "directions": "first docs_per_cluster Hadamard rows / sqrt(dim)",
            "note": (
                "Constructed near-tie stress set; exact truth is squared L2 "
                "with stable index order and queries are unquantized."
            ),
        },
        "hashes": {
            "vectors_sha256": _sha256_f64(vectors),
            "queries_sha256": _sha256_f64(query_array),
            "truth_sha256": _sha256_bytes(truth.astype("<i8").tobytes()),
        },
    }


def _hard_query_corpus_meta(hard: dict[str, Any]) -> dict[str, Any]:
    return {
        "dim": int(hard["dim"]),
        "count": int(len(hard["vectors"])),
        "query_count": int(len(hard["queries"])),
        "k": int(hard["construction"]["k"]),
        "construction": hard["construction"],
        "hashes": hard["hashes"],
        "margins": hard["margins"],
    }


def evaluate_hard_queries(
    dim: int,
    runtime: str = "python",
    *,
    widths: tuple[int, ...] = WIDTHS,
    hard: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate high-recall codecs on the deterministic near-tie query set."""
    if runtime not in ("python", "native"):
        raise ValueError("runtime must be python or native")
    if runtime == "native" and not native.available():
        raise RuntimeError("native runtime is not available")
    hard = hard or build_hard_query_set(dim)
    vectors = hard["vectors"]
    queries = hard["queries"]
    truth = hard["truth"]
    n_queries = int(len(queries))
    k = int(truth.shape[1])
    rows: list[dict[str, Any]] = []
    with native_mode("off" if runtime == "python" else "on"):
        for kernel, codec_name in KERNELS:
            for width in widths:
                codec = make_codec(codec_name, dim, BASE_BITS, width).fit(vectors)
                codes = codec.encode_batch(vectors)
                decoded = codec.decode_batch(codes)
                distances = _sq_l2(queries, decoded)
                predicted = top_k(distances, k)
                counts = compare_predictions(truth, predicted)
                mse = float(np.mean(np.sum((vectors - decoded) ** 2, axis=1)))
                lane = LaneSpec(kernel, dim, BASE_BITS, width)
                rows.append(
                    {
                        "runtime": runtime,
                        "kernel": kernel,
                        "codec": codec_name,
                        "width": int(width),
                        "residual_bits": int(width),
                        "base_bits": BASE_BITS,
                        "lane_id": lane.lane_id(),
                        "bytes_per_code": int(codec.nbytes),
                        "n_vectors": int(len(vectors)),
                        "n_queries": n_queries,
                        "k": k,
                        "mse": round(mse, 15),
                        "recall_at_10": round(
                            counts["top10_hits"] / (n_queries * k), 9
                        ),
                        "swapped_order_queries": int(
                            counts["zero_miss_queries"]
                            - counts["exact_order_queries"]
                        ),
                        "codes_sha256": _sha256_bytes(b"".join(codes)),
                        "decoded_sha256": _sha256_f64(decoded),
                        **counts,
                    }
                )
    return {
        "runtime": runtime,
        "schema": "mycelium-hard-query-result@1",
        "dim": int(dim),
        "rows": rows,
    }


def _compare_runtimes(
    python_result: dict[str, Any], native_result: dict[str, Any] | None
) -> dict[str, Any]:
    if native_result is None:
        return {"available": False, "passed": None, "cases": []}
    cases = []
    python_by_key = {
        (row["kernel"], row["width"]): row for row in python_result["rows"]
    }
    native_by_key = {
        (row["kernel"], row["width"]): row for row in native_result["rows"]
    }
    passed = True
    for key in sorted(set(python_by_key) | set(native_by_key)):
        left = python_by_key.get(key)
        right = native_by_key.get(key)
        if left is None or right is None:
            passed = False
            cases.append({"kernel": key[0], "width": key[1], "match": False})
            continue
        fields = (
            "codes_sha256",
            "decoded_sha256",
            "exact_order_failures",
            "missed_queries",
            "swapped_order_queries",
            "top10_hits",
            "mse",
            "bytes_per_code",
        )
        mismatches = [
            field for field in fields if left[field] != right[field]
        ]
        if mismatches:
            passed = False
        cases.append(
            {
                "kernel": key[0],
                "width": key[1],
                "match": not mismatches,
                "mismatches": mismatches,
            }
        )
    return {"available": True, "passed": passed, "cases": cases}


def evaluate_hard_queries_node(
    dim: int,
    *,
    widths: tuple[int, ...] = WIDTHS,
    hard: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare Python and Node encode/decode/order results on hard queries."""
    if shutil.which("node") is None:
        return {"available": False, "passed": None, "cases": []}
    hard = hard or build_hard_query_set(dim)
    vectors = hard["vectors"]
    queries = hard["queries"]
    truth = hard["truth"]
    k = int(truth.shape[1])
    python_by_key: dict[tuple[str, int], dict[str, Any]] = {}
    configs = []
    with native_mode("off"):
        for kernel, codec_name in KERNELS:
            for width in widths:
                codec = make_codec(codec_name, dim, BASE_BITS, width).fit(vectors)
                codes = codec.encode_batch(vectors)
                decoded = codec.decode_batch(codes)
                counts = compare_predictions(
                    truth, top_k(_sq_l2(queries, decoded), k)
                )
                python_by_key[(kernel, width)] = {
                    "codes_sha256": _sha256_bytes(b"".join(codes)),
                    **counts,
                }
                manifest = {"dim": int(dim), **codec.describe()}
                configs.append(
                    {
                        "kernel": kernel,
                        "width": int(width),
                        "manifest": manifest,
                    }
                )
    job = {
        "vectors": np.asarray(vectors, dtype=float).tolist(),
        "queries": np.asarray(queries, dtype=float).tolist(),
        "truth": truth.tolist(),
        "k": k,
        "configs": configs,
    }
    with tempfile.TemporaryDirectory(prefix="mycelium-t286-node-") as temp:
        job_path = Path(temp) / "job.json"
        job_path.write_text(json.dumps(job), encoding="utf-8")
        process = subprocess.run(
            ["node", "-e", NODE_HARD_QUERY_SCRIPT, str(job_path)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    if process.returncode != 0:
        return {
            "available": True,
            "passed": False,
            "error": process.stderr.strip() or process.stdout.strip(),
            "cases": [],
        }
    result = json.loads(process.stdout)
    cases = []
    passed = True
    for row in result["results"]:
        key = (row["kernel"], int(row["width"]))
        expected = python_by_key[key]
        fields = (
            "codes_sha256",
            "top1_hits",
            "top10_hits",
            "zero_miss_queries",
            "missed_queries",
            "exact_order_queries",
            "exact_order_failures",
        )
        mismatches = [
            field for field in fields if row.get(field) != expected.get(field)
        ]
        if mismatches:
            passed = False
        cases.append(
            {
                "kernel": key[0],
                "width": key[1],
                "match": not mismatches,
                "mismatches": mismatches,
                "codes_sha256": row["codes_sha256"],
                "exact_order_failures": row["exact_order_failures"],
                "swapped_order_queries": row.get("swapped_order_queries"),
            }
        )
    if len(cases) != len(configs):
        passed = False
    return {"available": True, "passed": passed, "cases": cases}


def _hard_query_checks(
    by_dim: dict[str, Any], parity: dict[str, Any], node_parity: dict[str, Any]
) -> dict[str, Any]:
    deterministic = True
    near_ties = True
    r14_swaps = True
    r16_exact = True
    r14_zero_miss_swaps = True
    for dim_key, entry in by_dim.items():
        dim = int(dim_key)
        rebuilt = build_hard_query_set(dim)
        if rebuilt["hashes"] != entry["corpus"]["hashes"]:
            deterministic = False
        margins = entry["corpus"]["margins"]
        if (
            margins["top10_boundary_gap"]["100"] >= 1e-8
            or margins["queries_with_top10_margin_below_1e-8"]
            != margins["n_queries"]
        ):
            near_ties = False
        for runtime in ("python", "native"):
            rows = entry.get(runtime)
            if not rows:
                continue
            for kernel, codec_name in KERNELS:
                by_width = {
                    int(row["width"]): row
                    for row in rows["rows"]
                    if row["kernel"] == kernel
                }
                r10 = by_width[10]
                r14 = by_width[14]
                r16 = by_width[16]
                if r14["exact_order_failures"] <= 0:
                    r14_swaps = False
                if r14["swapped_order_queries"] <= 0:
                    r14_zero_miss_swaps = False
                if r16["exact_order_failures"] != 0 or r16["missed_queries"] != 0:
                    r16_exact = False
                if r10["exact_order_failures"] < r14["exact_order_failures"]:
                    r14_swaps = False
    node_ok = True
    for entry in node_parity.values():
        if entry.get("available") and not entry.get("passed"):
            node_ok = False
    native_availability = [entry.get("passed") for entry in parity.values() if entry.get("available")]
    return {
        "deterministic": bool(deterministic),
        "all_queries_near_tie": bool(near_ties),
        "r14_has_exact_order_swaps": bool(r14_swaps),
        "r14_has_pure_order_swaps": bool(r14_zero_miss_swaps),
        "r16_exact_order": bool(r16_exact),
        "python_native_parity": (
            all(native_availability) if native_availability else None
        ),
        "node_parity": bool(node_ok),
    }


def _rss_mb() -> float | None:
    try:
        with open("/proc/self/statm", "r", encoding="ascii") as handle:
            parts = handle.read().split()
        pages = int(parts[1])
        page_size = os.sysconf("SC_PAGE_SIZE")
        return round(pages * page_size / (1024.0 * 1024.0), 3)
    except (OSError, ValueError, IndexError, AttributeError):
        try:
            import resource

            value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            if sys.platform == "darwin":
                return round(value / (1024.0 * 1024.0), 3)
            return round(value / 1024.0, 3)
        except Exception:
            return None


def _timed_ms(function, trials: int) -> tuple[float, float, Any]:
    """Return (best_ms, median_ms, result) after one warmup call."""
    function()
    samples: list[float] = []
    result = None
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(trials):
            started = time.perf_counter()
            result = function()
            samples.append((time.perf_counter() - started) * 1000.0)
    finally:
        if was_enabled:
            gc.enable()
    ordered = sorted(samples)
    median = ordered[len(ordered) // 2]
    if len(ordered) % 2 == 0:
        median = (ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]) / 2.0
    return round(min(samples), 4), round(median, 4), result


def _tracemalloc_peak(function) -> tuple[int, Any]:
    gc.collect()
    tracemalloc.start()
    try:
        result = function()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return int(peak), result


def _perf_corpus(dim: int, count: int, query_count: int, seed: int) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(count, dim))
    queries = rng.normal(size=(query_count, dim))
    return {
        "vectors": vectors,
        "queries": queries,
        "meta": {
            "name": "synthetic-gaussian",
            "dim": int(dim),
            "count": int(count),
            "query_count": int(query_count),
            "seed": int(seed),
            "vectors_sha256": _sha256_f32(vectors),
            "queries_sha256": _sha256_f32(queries),
        },
    }


def benchmark_runtime(
    runtime: str,
    *,
    dims: tuple[int, ...] = DIMS,
    count: int = PERF_COUNT,
    query_count: int = PERF_QUERIES,
    trials: int = PERF_TRIALS,
    seed: int = PERF_SEED,
    widths: tuple[int, ...] = WIDTHS,
) -> dict[str, Any]:
    """Measure high-recall encode, decode, search speed and memory use."""
    if runtime not in ("python", "native"):
        raise ValueError("runtime must be python or native")
    if runtime == "native" and not native.available():
        return {"runtime": runtime, "available": False, "rows": [], "corpora": []}
    if count <= 0 or query_count <= 0 or trials <= 0:
        raise ValueError("count, query_count, and trials must be positive")
    rows: list[dict[str, Any]] = []
    corpora: list[dict[str, Any]] = []
    with native_mode("off" if runtime == "python" else "on"):
        for dim in dims:
            if dim % 8:
                raise ValueError("perf dimension must be a multiple of 8")
            corpus = _perf_corpus(dim, count, query_count, seed)
            vectors = corpus["vectors"]
            queries = corpus["queries"]
            corpora.append(corpus["meta"])
            for kernel, codec_name in KERNELS:
                for width in widths:
                    gc.collect()
                    rss_before = _rss_mb()
                    codec = make_codec(codec_name, dim, BASE_BITS, width)
                    fit_ms, fit_median_ms, fitted = _timed_ms(
                        lambda codec=codec: codec.fit(vectors), max(1, min(trials, 3))
                    )
                    encode_ms, encode_median_ms, codes = _timed_ms(
                        lambda fitted=fitted: fitted.encode_batch(vectors), trials
                    )
                    decode_ms, decode_median_ms, decoded = _timed_ms(
                        lambda fitted=fitted, codes=codes: fitted.decode_batch(codes),
                        trials,
                    )
                    search_ms, search_median_ms, predicted = _timed_ms(
                        lambda queries=queries, decoded=decoded: top_k(
                            _sq_l2(queries, decoded), K
                        ),
                        trials,
                    )
                    gc.collect()
                    rss_after = _rss_mb()
                    encode_peak, _ = _tracemalloc_peak(
                        lambda fitted=fitted: fitted.encode_batch(vectors)
                    )
                    decode_peak, _ = _tracemalloc_peak(
                        lambda fitted=fitted, codes=codes: fitted.decode_batch(codes)
                    )
                    expected_nbytes = EXPECTED_CODE_NBYTES[dim][kernel][width]
                    if int(fitted.nbytes) != expected_nbytes:
                        raise AssertionError(
                            f"unexpected code width for {kernel} {width}: "
                            f"{fitted.nbytes} != {expected_nbytes}"
                        )
                    sample_count = min(16, count)
                    scalar_parity = all(
                        fitted.encode(vectors[index]) == codes[index]
                        for index in range(sample_count)
                    )
                    decode_parity = bool(
                        np.array_equal(
                            np.asarray(
                                [fitted.decode(codes[index]) for index in range(sample_count)]
                            ),
                            decoded[:sample_count],
                        )
                    )
                    lane = LaneSpec(kernel, dim, BASE_BITS, width)
                    rows.append(
                        {
                            "runtime": runtime,
                            "dim": int(dim),
                            "kernel": kernel,
                            "codec": codec_name,
                            "width": int(width),
                            "residual_bits": int(width),
                            "base_bits": BASE_BITS,
                            "lane_id": lane.lane_id(),
                            "bytes_per_code": int(fitted.nbytes),
                            "count": int(count),
                            "query_count": int(query_count),
                            "trials": int(trials),
                            "fit_ms": fit_ms,
                            "fit_median_ms": fit_median_ms,
                            "encode_batch_ms": encode_ms,
                            "encode_batch_median_ms": encode_median_ms,
                            "decode_batch_ms": decode_ms,
                            "decode_batch_median_ms": decode_median_ms,
                            "search_ms": search_ms,
                            "search_median_ms": search_median_ms,
                            "encode_batch_per_1k_ms": round(
                                encode_ms * 1000.0 / count, 4
                            ),
                            "decode_batch_per_1k_ms": round(
                                decode_ms * 1000.0 / count, 4
                            ),
                            "search_per_query_ms": round(
                                search_ms / query_count, 6
                            ),
                            "encode_tracemalloc_peak_bytes": encode_peak,
                            "decode_tracemalloc_peak_bytes": decode_peak,
                            "rss_before_mb": rss_before,
                            "rss_after_mb": rss_after,
                            "batch_scalar_parity": bool(scalar_parity),
                            "batch_decode_parity": decode_parity,
                            "codes_sha256": _sha256_bytes(b"".join(codes)),
                            "decoded_sha256": _sha256_f64(decoded),
                            "top10_sha256": _sha256_bytes(
                                np.asarray(predicted, dtype="<i8").tobytes()
                            ),
                        }
                    )
    return {"runtime": runtime, "available": True, "rows": rows, "corpora": corpora}


def _snapshot_fixture(
    dim: int, count: int = SNAPSHOT_COUNT, seed: int = SNAPSHOT_SEED
) -> tuple[np.ndarray, list[str], list[dict[str, Any]]]:
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(count, dim))
    keys = [f"k{index:03d}" for index in range(count)]
    payloads = [{"i": index} for index in range(count)]
    return vectors, keys, payloads


def measure_snapshot_sizes(
    runtime: str = "python",
    *,
    dims: tuple[int, ...] = DIMS,
    widths: tuple[int, ...] = WIDTHS,
    count: int = SNAPSHOT_COUNT,
    seed: int = SNAPSHOT_SEED,
) -> dict[str, Any]:
    """Build compact snapshots and measure .npz, MYCS3, and MYCS4 sizes."""
    if runtime not in ("python", "native"):
        raise ValueError("runtime must be python or native")
    if runtime == "native" and not native.available():
        return {"runtime": runtime, "available": False, "rows": []}
    rows: list[dict[str, Any]] = []
    with native_mode("off" if runtime == "python" else "on"):
        with tempfile.TemporaryDirectory(prefix="mycelium-t286-snap-") as temp:
            root = Path(temp)
            for dim in dims:
                vectors, keys, payloads = _snapshot_fixture(dim, count, seed)
                for kernel, codec_name in KERNELS:
                    for width in widths:
                        directory = root / f"{dim}-{kernel}-{width}"
                        directory.mkdir(parents=True, exist_ok=True)
                        path = directory / "snapshot.npz"
                        with MyceliumDB.open(
                            path,
                            dim=dim,
                            compact=True,
                            compact_codec=codec_name,
                            compact_bits=BASE_BITS,
                            residual_bits=width,
                            auto_flush=False,
                            fsync=False,
                            log=False,
                        ) as db:
                            db.put_many(keys, vectors, payloads)
                            db.flush()
                            npz_bytes = path.stat().st_size
                            mycs3_path = directory / "snapshot.mycs3"
                            mycs4_path = directory / "snapshot.mycs4"
                            db.export_portable(
                                mycs3_path,
                                format="mycs3",
                                fsync=False,
                                timestamps=False,
                                sort_keys=True,
                            )
                            db.export_portable(
                                mycs4_path,
                                format="mycs4",
                                fsync=False,
                                timestamps=False,
                                sort_keys=True,
                            )
                        mycs3_manifest, mycs3_codes, mycs3_magic = read_snapshot(
                            mycs3_path
                        )
                        mycs4_manifest, mycs4_codes, mycs4_magic = read_snapshot(
                            mycs4_path
                        )
                        mycs3_raw = mycs3_path.read_bytes()
                        mycs3_manifest_bytes = int(
                            int.from_bytes(mycs3_raw[6:10], "little")
                        )
                        lane = LaneSpec(kernel, dim, BASE_BITS, width)
                        codec = make_codec(codec_name, dim, BASE_BITS, width)
                        rows.append(
                            {
                                "runtime": runtime,
                                "dim": int(dim),
                                "kernel": kernel,
                                "codec": codec_name,
                                "width": int(width),
                                "residual_bits": int(width),
                                "base_bits": BASE_BITS,
                                "lane_id": lane.lane_id(),
                                "count": int(count),
                                "code_nbytes": int(codec.nbytes),
                                "codes_bytes": int(count * codec.nbytes),
                                "npz_snapshot_bytes": int(npz_bytes),
                                "mycs3_bytes": int(mycs3_path.stat().st_size),
                                "mycs4_bytes": int(mycs4_path.stat().st_size),
                                "mycs3_manifest_bytes": mycs3_manifest_bytes,
                                "mycs3_codes_bytes": int(len(mycs3_codes)),
                                "mycs4_codes_bytes": int(len(mycs4_codes)),
                                "mycs3_format": mycs3_magic.strip().decode("ascii"),
                                "mycs4_format": mycs4_magic.strip().decode("ascii"),
                                "mycs3_codes_sha256": _sha256_bytes(mycs3_codes),
                                "mycs4_codes_sha256": _sha256_bytes(mycs4_codes),
                                "mycs3_lane_id": (mycs3_manifest.get("lane") or {}).get(
                                    "lane_id"
                                ),
                                "mycs4_lane_id": (mycs4_manifest.get("lane") or {}).get(
                                    "lane_id"
                                ),
                                "mycs3_codec": mycs3_manifest.get("codec"),
                                "mycs4_codec": mycs4_manifest.get("codec"),
                            }
                        )
    return {"runtime": runtime, "available": True, "rows": rows}


def _snapshot_checks(snapshot_results: list[dict[str, Any]]) -> dict[str, Any]:
    exact_widths = True
    exact_codes_sections = True
    overhead_bounds = True
    formats_ok = True
    lane_ok = True
    for result in snapshot_results:
        for row in result["rows"]:
            expected = EXPECTED_CODE_NBYTES[row["dim"]][row["kernel"]][row["width"]]
            if int(row["code_nbytes"]) != expected:
                exact_widths = False
            codes_bytes = row["count"] * expected
            if (
                int(row["codes_bytes"]) != codes_bytes
                or int(row["mycs3_codes_bytes"]) != codes_bytes
                or int(row["mycs4_codes_bytes"]) != codes_bytes
            ):
                exact_codes_sections = False
            if not (
                codes_bytes <= int(row["npz_snapshot_bytes"]) <= codes_bytes + SNAPSHOT_OVERHEAD_CAPS["npz"]
                and codes_bytes <= int(row["mycs3_bytes"]) <= codes_bytes + SNAPSHOT_OVERHEAD_CAPS["mycs3"]
                and codes_bytes <= int(row["mycs4_bytes"]) <= codes_bytes + SNAPSHOT_OVERHEAD_CAPS["mycs4"]
            ):
                overhead_bounds = False
            if row["mycs3_format"] != "MYCS3" or row["mycs4_format"] != "MYCS4":
                formats_ok = False
            if (
                row["mycs3_lane_id"] != row["lane_id"]
                or row["mycs4_lane_id"] != row["lane_id"]
                or row["mycs3_codec"] != row["codec"]
                or row["mycs4_codec"] != row["codec"]
            ):
                lane_ok = False
    return {
        "code_widths_exact": bool(exact_widths),
        "codes_sections_exact": bool(exact_codes_sections),
        "snapshot_overhead_within_caps": bool(overhead_bounds),
        "portable_formats_unchanged": bool(formats_ok),
        "lane_and_codec_metadata": bool(lane_ok),
    }


def _perf_checks(perf_results: list[dict[str, Any]]) -> dict[str, Any]:
    parity = True
    caps = True
    present = set()
    for result in perf_results:
        if not result.get("available"):
            continue
        for row in result["rows"]:
            present.add((result["runtime"], row["dim"], row["kernel"], row["width"]))
            if not row["batch_scalar_parity"] or not row["batch_decode_parity"]:
                parity = False
            row_caps = SPEED_CAPS_MS[result["runtime"]]
            # Receipt runs use count=1024 while test caps are for the smaller
            # focused fixture; scale the batch caps linearly for the receipt.
            scale = max(1.0, row["count"] / 512.0)
            if (
                row["fit_ms"] > row_caps["fit"] * 2
                or row["encode_batch_ms"] > row_caps["encode_batch"] * scale
                or row["decode_batch_ms"] > row_caps["decode_batch"] * scale
                or row["search_ms"] > row_caps["search"] * max(1.0, row["query_count"] / 32.0)
            ):
                caps = False
            if (
                row["encode_tracemalloc_peak_bytes"] > TRACEMALLOC_PEAK_CAP_BYTES * scale
                or row["decode_tracemalloc_peak_bytes"] > TRACEMALLOC_PEAK_CAP_BYTES * scale
            ):
                caps = False
    return {
        "rows_present": len(present),
        "parity": bool(parity),
        "speed_and_memory_caps": bool(caps),
    }


def _runtime_parity(
    python_rows: list[dict[str, Any]],
    native_rows: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    if native_rows is None:
        return {"available": False, "passed": None, "cases": []}
    left = {
        (row["dim"], row["kernel"], row["width"]): row for row in python_rows
    }
    right = {
        (row["dim"], row["kernel"], row["width"]): row for row in native_rows
    }
    fields = (
        "codes_sha256",
        "decoded_sha256",
        "top10_sha256",
        "bytes_per_code",
    )
    cases = []
    passed = True
    for key in sorted(set(left) | set(right)):
        a = left.get(key)
        b = right.get(key)
        if a is None or b is None:
            passed = False
            cases.append({"key": key, "match": False})
            continue
        mismatches = [field for field in fields if a[field] != b[field]]
        if mismatches:
            passed = False
        cases.append({"key": key, "match": not mismatches, "mismatches": mismatches})
    return {"available": True, "passed": passed, "cases": cases}


def _snapshot_parity(
    python_rows: list[dict[str, Any]],
    native_rows: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    if native_rows is None:
        return {"available": False, "passed": None, "cases": []}
    left = {
        (row["dim"], row["kernel"], row["width"]): row for row in python_rows
    }
    right = {
        (row["dim"], row["kernel"], row["width"]): row for row in native_rows
    }
    fields = (
        "code_nbytes",
        "codes_bytes",
        "mycs3_bytes",
        "mycs4_bytes",
        "mycs3_manifest_bytes",
        "mycs3_codes_bytes",
        "mycs4_codes_bytes",
        "mycs3_codes_sha256",
        "mycs4_codes_sha256",
    )
    cases = []
    passed = True
    for key in sorted(set(left) | set(right)):
        a = left.get(key)
        b = right.get(key)
        if a is None or b is None:
            passed = False
            cases.append({"key": key, "match": False})
            continue
        mismatches = [field for field in fields if a[field] != b[field]]
        if mismatches:
            passed = False
        cases.append({"key": key, "match": not mismatches, "mismatches": mismatches})
    return {"available": True, "passed": passed, "cases": cases}


def render_markdown(receipt: dict[str, Any]) -> str:
    lines: list[str] = [
        "# T286 hard-query and high-recall performance regression checks",
        "",
        f"Schema: `{receipt['schema']}`",
        "",
        f"Task key: `{receipt['task_key']}`",
        "",
        f"Generated: {receipt['generated_at']}",
        "",
        f"Command: `{receipt['command']}`",
        "",
        f"Elapsed: {receipt['elapsed_seconds']:.2f} s",
        "",
        "## Question",
        "",
        "Do the high-recall codecs keep exact order on a deterministic near-tie "
        "query set at 6+16, how do they fail at 6+14, and what are their Python "
        "and native encode/decode/search speed, memory, and snapshot sizes? "
        "Existing lanes, defaults, codecs, and snapshot formats are unchanged.",
        "",
        "## Method",
        "",
        f"- Near-tie set: {HARD_CLUSTERS} clusters of {HARD_DOCS_PER_CLUSTER} "
        f"documents in {receipt['hard_queries']['construction']['dimensions']}D, "
        f"radius {HARD_RADIUS:g}, query scale {HARD_QUERY_SCALE:g}, coefficient "
        f"spread {HARD_COEFF_SPREAD:g}, seed {HARD_SEED}. Documents use "
        "orthonormal Hadamard directions around each cluster center and queries "
        "use near-equal direction coefficients, so the ordered top-10 is "
        "separated by squared-L2 gaps around 1e-9.",
        f"- Performance workload: synthetic Gaussian vectors, count "
        f"{receipt['performance']['count']}, queries {receipt['performance']['query_count']}, "
        f"seed {receipt['performance']['seed']}, trials {receipt['performance']['trials']}; "
        "best and median latencies are recorded. Python uses MYCELIUM_NATIVE=off "
        "and native uses MYCELIUM_NATIVE=on; tracemalloc reports Python-side "
        "peak allocation for encode/decode and RSS is the process current RSS "
        "before and after the timed operations.",
        f"- Snapshot fixture: fixed {receipt['snapshot_sizes']['count']} vectors "
        f"per dimension, payload `{{\"i\": index}}`, deterministic "
        "`timestamps=False`/`sort_keys=True` exports; `.npz` is a compact "
        "snapshot, MYCS3 is compressed manifest + raw codes + SHA-256, MYCS4 "
        "is the section-directory container.",
        "",
        "## Hard-query near-tie results",
        "",
    ]
    for dim_key, entry in receipt["hard_queries"]["by_dim"].items():
        margins = entry["corpus"]["margins"]
        lines += [
            f"### {dim_key}D ({entry['corpus']['count']} vectors, "
            f"{entry['corpus']['query_count']} queries)",
            "",
            f"Top-10 boundary gap min/median/max: "
            f"{margins['top10_boundary_gap']['0']:.3e} / "
            f"{margins['top10_boundary_gap']['50']:.3e} / "
            f"{margins['top10_boundary_gap']['100']:.3e}; "
            f"queries below 1e-8: "
            f"{margins['queries_with_top10_margin_below_1e-8']}/"
            f"{margins['n_queries']}.",
            "",
            "| runtime | kernel | lane | bytes | exact-order failures | pure order swaps | missed queries | recall@10 | MSE |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for runtime in ("python", "native"):
            rows = entry.get(runtime)
            if not rows:
                continue
            for row in rows["rows"]:
                lines.append(
                    f"| {runtime} | `{row['kernel']}` | `{row['lane_id']}` | "
                    f"{row['bytes_per_code']} | {row['exact_order_failures']} | "
                    f"{row['swapped_order_queries']} | {row['missed_queries']} | "
                    f"{row['recall_at_10']:.6f} | {row['mse']:.6g} |"
                )
        lines.append("")
    checks = receipt["hard_queries"]["checks"]
    lines += [
        "Hard-query checks: "
        + ", ".join(f"{key}={value}" for key, value in checks.items())
        + ".",
        "",
        "Node parity on the hard-query set: "
        + ", ".join(
            f"{dim}D={entry.get('passed')}"
            for dim, entry in receipt["hard_queries"]["node_parity"].items()
        )
        + ".",
        "",
        "## Performance",
        "",
    ]
    for result in receipt["performance"]["runtimes"]:
        if not result.get("available"):
            lines += [f"### {result['runtime']}: unavailable", ""]
            continue
        lines += [
            f"### {result['runtime']}",
            "",
            "| dim | kernel | width | bytes | fit ms | encode batch ms | decode batch ms | search ms | encode peak KB | decode peak KB | RSS before/after MB | parity |",
            "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |",
        ]
        for row in result["rows"]:
            rss = (
                "n/a"
                if row["rss_before_mb"] is None or row["rss_after_mb"] is None
                else f"{row['rss_before_mb']:.1f} / {row['rss_after_mb']:.1f}"
            )
            lines.append(
                f"| {row['dim']} | `{row['kernel']}` | 6+{row['width']} | "
                f"{row['bytes_per_code']} | {row['fit_ms']:.3f} | "
                f"{row['encode_batch_ms']:.3f} | {row['decode_batch_ms']:.3f} | "
                f"{row['search_ms']:.3f} | "
                f"{row['encode_tracemalloc_peak_bytes'] / 1024:.1f} | "
                f"{row['decode_tracemalloc_peak_bytes'] / 1024:.1f} | {rss} | "
                f"{row['batch_scalar_parity'] and row['batch_decode_parity']} |"
            )
        lines.append("")
    perf_checks = receipt["performance"]["checks"]
    lines += [
        "Performance checks: "
        + ", ".join(f"{key}={value}" for key, value in perf_checks.items())
        + ".",
        "Python/native performance parity: "
        + str(
            receipt["performance"]["python_native_parity"].get("passed")
        )
        + ".",
        "",
        "## Snapshot sizes",
        "",
        "| runtime | dim | kernel | width | code bytes | codes payload B | .npz B | MYCS3 B | MYCS4 B |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for result in receipt["snapshot_sizes"]["runtimes"]:
        if not result.get("available"):
            continue
        for row in result["rows"]:
            lines.append(
                f"| {row['runtime']} | {row['dim']} | `{row['kernel']}` | 6+{row['width']} | "
                f"{row['code_nbytes']} | {row['codes_bytes']} | "
                f"{row['npz_snapshot_bytes']} | {row['mycs3_bytes']} | "
                f"{row['mycs4_bytes']} |"
            )
    lines += [""]
    snap_checks = receipt["snapshot_sizes"]["checks"]
    lines += [
        "Snapshot checks: "
        + ", ".join(f"{key}={value}" for key, value in snap_checks.items())
        + ".",
        "Python/native snapshot parity: "
        + str(
            receipt["snapshot_sizes"]["python_native_parity"].get("passed")
        )
        + ".",
        "",
        "## Caveats",
        "",
    ]
    lines += [f"- {item}" for item in receipt["caveats"]]
    lines += [
        "",
        "## Reproduce",
        "",
        "```bash",
        receipt["command"],
        "PYTHONPATH=. python3 -m pytest -q tests/test_high_recall_perf.py",
        "MYCELIUM_NATIVE=on PYTHONPATH=. python3 -m pytest -q tests/test_high_recall_perf.py",
        "MYCELIUM_NATIVE=off PYTHONPATH=. python3 -m pytest -q tests/test_high_recall_perf.py",
        "```",
        "",
    ]
    return "\n".join(line.rstrip() for line in lines)


def run(
    *,
    count: int = PERF_COUNT,
    query_count: int = PERF_QUERIES,
    trials: int = PERF_TRIALS,
    snapshot_count: int = SNAPSHOT_COUNT,
    seed: int = PERF_SEED,
    dims: tuple[int, ...] = DIMS,
    python_only: bool = False,
    out: Path | str | None = DEFAULT_OUT,
    report: Path | str | None = DEFAULT_REPORT,
    command: str | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    hard_by_dim: dict[str, Any] = {}
    parity_by_dim: dict[str, Any] = {}
    node_by_dim: dict[str, Any] = {}
    for dim in dims:
        hard = build_hard_query_set(dim)
        python_result = evaluate_hard_queries(dim, "python", hard=hard)
        native_result = None
        if native.available() and not python_only:
            native_result = evaluate_hard_queries(dim, "native", hard=hard)
        hard_by_dim[str(dim)] = {
            "corpus": _hard_query_corpus_meta(hard),
            "python": python_result,
            "native": native_result,
        }
        parity_by_dim[str(dim)] = _compare_runtimes(python_result, native_result)
        node_by_dim[str(dim)] = evaluate_hard_queries_node(dim, hard=hard)
    hard_checks = _hard_query_checks(hard_by_dim, parity_by_dim, node_by_dim)

    perf_results = [
        benchmark_runtime(
            "python",
            dims=dims,
            count=count,
            query_count=query_count,
            trials=trials,
            seed=seed,
        )
    ]
    if native.available() and not python_only:
        perf_results.append(
            benchmark_runtime(
                "native",
                dims=dims,
                count=count,
                query_count=query_count,
                trials=trials,
                seed=seed,
            )
        )
    perf_rows_by_runtime = {
        result["runtime"]: result["rows"] for result in perf_results
    }
    perf_parity = _runtime_parity(
        perf_rows_by_runtime.get("python", []),
        perf_rows_by_runtime.get("native") if native.available() and not python_only else None,
    )

    snapshot_results = [measure_snapshot_sizes("python", dims=dims, count=snapshot_count)]
    if native.available() and not python_only:
        snapshot_results.append(
            measure_snapshot_sizes("native", dims=dims, count=snapshot_count)
        )
    snapshot_rows_by_runtime = {
        result["runtime"]: result["rows"] for result in snapshot_results
    }
    snapshot_parity = _snapshot_parity(
        snapshot_rows_by_runtime.get("python", []),
        snapshot_rows_by_runtime.get("native")
        if native.available() and not python_only
        else None,
    )
    snapshot_checks = _snapshot_checks(snapshot_results)

    receipt: dict[str, Any] = {
        "schema": SCHEMA,
        "task_key": TASK_KEY,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "command": command
        or "PYTHONPATH=. python3 experiments/high_recall_perf.py",
        "version": mycelium.__version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "native_available": bool(native.available()),
        "hard_queries": {
            "schema": "mycelium-hard-query-suite@1",
            "construction": {
                "dimensions": list(dims),
                "clusters": HARD_CLUSTERS,
                "docs_per_cluster": HARD_DOCS_PER_CLUSTER,
                "queries_per_cluster": HARD_QUERIES_PER_CLUSTER,
                "radius": HARD_RADIUS,
                "query_scale": HARD_QUERY_SCALE,
                "coeff_spread": HARD_COEFF_SPREAD,
                "seed": HARD_SEED,
                "k": K,
            },
            "by_dim": hard_by_dim,
            "python_native_parity": parity_by_dim,
            "node_parity": node_by_dim,
            "checks": hard_checks,
        },
        "performance": {
            "schema": "mycelium-high-recall-perf-results@1",
            "count": int(count),
            "query_count": int(query_count),
            "trials": int(trials),
            "seed": int(seed),
            "runtimes": perf_results,
            "python_native_parity": perf_parity,
            "checks": _perf_checks(perf_results),
        },
        "snapshot_sizes": {
            "schema": "mycelium-high-recall-snapshot-sizes@1",
            "count": int(snapshot_count),
            "fixture": {
                "seed": SNAPSHOT_SEED,
                "keys": "k000..",
                "payloads": "{\"i\": index}",
                "timestamps": False,
                "sort_keys": True,
            },
            "runtimes": snapshot_results,
            "python_native_parity": snapshot_parity,
            "checks": snapshot_checks,
        },
        "caveats": [
            "The near-tie query set is a constructed synthetic stress set, not a "
            "real-corpus holdout; it exists to make exact-order swaps at 6+14 "
            "reproducible and cheap for regression checks.",
            "The near-tie set keeps queries unquantized and evaluates code-only "
            "flat ranking (decoded vectors), matching the T272/T278 methodology; "
            "product search paths can add reranking or quantization effects.",
            "Latencies are single-machine best/median measurements on a shared "
            "runner, not production latency claims; native and Python rows use "
            "the same fitted codec parameters and fixture.",
            "RSS is current process RSS sampled before and after timed work and "
            "includes Python and library overhead; tracemalloc measures only "
            "Python-side allocations. Native memory can be larger than "
            "tracemalloc shows.",
            "Portable snapshot sizes depend on zlib output for the compressed "
            "manifest and .npz members, and the .npz metadata carries an "
            "internal updated timestamp so its compressed size can vary by a "
            "few bytes. The exact format promise pinned here is the fixed code "
            "width and the raw codes section length; deterministic MYCS3/MYCS4 "
            "exports are pinned across Python and native.",
            "If the native extension is not built locally, the receipt contains "
            "Python rows only and marks native parity unavailable; CI runs the "
            "native suite with MYCELIUM_NATIVE=on and auto.",
            "Existing lanes, defaults, codecs, and snapshot formats are unchanged.",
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
                "elapsed_seconds": receipt["elapsed_seconds"],
                "native_available": receipt["native_available"],
                "hard_queries": receipt["hard_queries"]["checks"],
                "performance": receipt["performance"]["checks"],
                "snapshot": receipt["snapshot_sizes"]["checks"],
                "node_parity": {
                    dim: entry.get("passed")
                    for dim, entry in receipt["hard_queries"]["node_parity"].items()
                },
                "python_native_parity": {
                    "hard_queries": {
                        dim: entry.get("passed")
                        for dim, entry in receipt["hard_queries"][
                            "python_native_parity"
                        ].items()
                    },
                    "performance": receipt["performance"][
                        "python_native_parity"
                    ].get("passed"),
                    "snapshot": receipt["snapshot_sizes"][
                        "python_native_parity"
                    ].get("passed"),
                },
            },
            indent=2,
        )
    )
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=PERF_COUNT)
    parser.add_argument("--queries", type=int, default=PERF_QUERIES)
    parser.add_argument("--trials", type=int, default=PERF_TRIALS)
    parser.add_argument("--snapshot-count", type=int, default=SNAPSHOT_COUNT)
    parser.add_argument("--seed", type=int, default=PERF_SEED)
    parser.add_argument("--dims", default="64,128")
    parser.add_argument("--python-only", action="store_true")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    parser.add_argument("--no-report", action="store_true")
    args = parser.parse_args(argv)
    dims = tuple(int(item) for item in args.dims.split(",") if item.strip())
    command = "PYTHONPATH=. python3 experiments/high_recall_perf.py"
    if args.python_only:
        command += " --python-only"
    if args.count != PERF_COUNT:
        command += f" --count {args.count}"
    if args.trials != PERF_TRIALS:
        command += f" --trials {args.trials}"
    run(
        count=args.count,
        query_count=args.queries,
        trials=args.trials,
        snapshot_count=args.snapshot_count,
        seed=args.seed,
        dims=dims,
        python_only=args.python_only,
        out=args.out,
        report=None if args.no_report else args.report,
        command=command,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
