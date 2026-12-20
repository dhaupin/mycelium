"""T272-PERF-CA4BF: multi-split near-exact holdout and miss-rate bounds.

Run:
    PYTHONPATH=. python3 experiments/near_exact_holdout.py

The harness evaluates the existing packed residual E8 codecs and the opt-in
high-recall residual E8 codecs on deterministic, disjoint query folds from
real and synthetic corpora.  It reports exact top-k agreement, missed-query
rates, Clopper-Pearson 95% upper bounds, and how many zero-miss queries would
be required to support tighter claims.

Queries stay unquantized, matching the store search path.  Exact truth and
predictions use squared L2 with stable tie order by training row index.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from scipy.spatial.distance import cdist

from mycelium.store.codec_registry import make_codec

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "labs" / "data" / "near_exact_holdout_t272_ca4bf.json"
DEFAULT_REPORT = ROOT / "labs" / "reports" / "T272_NEAR_EXACT_HOLDOUT.md"
SCHEMA = "mycelium-near-exact-holdout@1"
HARNESS_VERSION = "1"
TASK_KEY = "T272-PERF-CA4BF"
K = 10
CONFIDENCE = 0.95
ALPHA = 1.0 - CONFIDENCE
FOLD_SEED = 20261219

# Ordered by family then bytes where practical.
CONFIGS: tuple[dict[str, Any], ...] = (
    {
        "id": "existing_e8_b6_r5",
        "family": "existing",
        "codec": "packed-residual-e8",
        "base_bits": 6,
        "residual_bits": 5,
        "note": "current default residual lane",
    },
    {
        "id": "existing_e8_b6_r8",
        "family": "existing",
        "codec": "packed-residual-e8",
        "base_bits": 6,
        "residual_bits": 8,
        "note": "old maximum residual precision",
    },
    {
        "id": "existing_e8_b7_r8",
        "family": "existing",
        "codec": "packed-residual-e8",
        "base_bits": 7,
        "residual_bits": 8,
        "note": "old base 7 / residual 8",
    },
    {
        "id": "existing_e8_b8_r8",
        "family": "existing",
        "codec": "packed-residual-e8",
        "base_bits": 8,
        "residual_bits": 8,
        "note": "old maximum base and residual",
    },
    {
        "id": "hp_scalar_b6_r8",
        "family": "hp_scalar",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 8,
        "note": "high-precision scalar residual",
    },
    {
        "id": "hp_scalar_b6_r9",
        "family": "hp_scalar",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 9,
        "note": "high-precision scalar residual",
    },
    {
        "id": "hp_scalar_b6_r10",
        "family": "hp_scalar",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 10,
        "note": "high-precision scalar residual",
    },
    {
        "id": "hp_scalar_b6_r12",
        "family": "hp_scalar",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 12,
        "note": "high-precision scalar residual",
    },
    {
        "id": "hp_scalar_b6_r14",
        "family": "hp_scalar",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 14,
        "note": "high-precision scalar residual",
    },
    {
        "id": "hp_scalar_b6_r16",
        "family": "hp_scalar",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 16,
        "note": "high-precision scalar residual",
    },
    {
        "id": "hp_scalar_b7_r10",
        "family": "hp_scalar",
        "codec": "packed-residual-e8-hp",
        "base_bits": 7,
        "residual_bits": 10,
        "note": "base 7 variant",
    },
    {
        "id": "hp_scalar_b8_r8",
        "family": "hp_scalar",
        "codec": "packed-residual-e8-hp",
        "base_bits": 8,
        "residual_bits": 8,
        "note": "base 8 variant",
    },
    {
        "id": "hp_e8_b6_r8",
        "family": "hp_e8_lattice",
        "codec": "packed-residual-e8-e8",
        "base_bits": 6,
        "residual_bits": 8,
        "note": "E8 lattice residual",
    },
    {
        "id": "hp_e8_b6_r10",
        "family": "hp_e8_lattice",
        "codec": "packed-residual-e8-e8",
        "base_bits": 6,
        "residual_bits": 10,
        "note": "E8 lattice residual",
    },
    {
        "id": "hp_e8_b6_r12",
        "family": "hp_e8_lattice",
        "codec": "packed-residual-e8-e8",
        "base_bits": 6,
        "residual_bits": 12,
        "note": "E8 lattice residual",
    },
    {
        "id": "hp_e8_b6_r14",
        "family": "hp_e8_lattice",
        "codec": "packed-residual-e8-e8",
        "base_bits": 6,
        "residual_bits": 14,
        "note": "E8 lattice residual",
    },
    {
        "id": "hp_e8_b6_r16",
        "family": "hp_e8_lattice",
        "codec": "packed-residual-e8-e8",
        "base_bits": 6,
        "residual_bits": 16,
        "note": "E8 lattice residual",
    },
)


def _sha256_arrays(*arrays: np.ndarray) -> str:
    digest = hashlib.sha256()
    for array in arrays:
        arr = np.asarray(array, dtype=np.float32)
        digest.update(str(arr.shape).encode("ascii"))
        digest.update(arr.tobytes())
    return digest.hexdigest()


def top_k(distances: np.ndarray, k: int = K) -> np.ndarray:
    """Return k nearest column indices per row; ties break by column index."""
    if distances.ndim != 2:
        raise ValueError("distances must be a 2-D array")
    k = min(int(k), distances.shape[1])
    return np.argsort(distances, axis=1, kind="stable")[:, :k]


def compare_predictions(truth: np.ndarray, predicted: np.ndarray) -> dict[str, int]:
    """Count exact, set-overlap, top-1, and missed-neighbor events."""
    if truth.shape != predicted.shape:
        raise ValueError("truth and predicted top-k shapes must match")
    n_queries, k = truth.shape
    top1 = 0
    hits = 0
    zero_miss = 0
    missed_queries = 0
    missed_neighbors = 0
    exact_order = 0
    for true_row, pred_row in zip(truth.tolist(), predicted.tolist()):
        overlap = len(set(pred_row) & set(true_row))
        hits += overlap
        missed_neighbors += k - overlap
        if overlap == k:
            zero_miss += 1
        else:
            missed_queries += 1
        if pred_row[0] == true_row[0]:
            top1 += 1
        if pred_row == true_row:
            exact_order += 1
    return {
        "n_queries": int(n_queries),
        "k": int(k),
        "top1_hits": int(top1),
        "top10_hits": int(hits),
        "zero_miss_queries": int(zero_miss),
        "missed_queries": int(missed_queries),
        "missed_neighbors": int(missed_neighbors),
        "exact_order_queries": int(exact_order),
        "exact_order_failures": int(n_queries - exact_order),
    }


def _betacf(a: float, b: float, x: float) -> float:
    max_iter = 300
    eps = 3e-14
    fpmin = 1e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _betai(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta I_x(a, b) using a continued fraction."""
    if a <= 0 or b <= 0:
        raise ValueError("beta parameters must be positive")
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    log_bt = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log1p(-x)
    )
    bt = math.exp(log_bt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def clopper_pearson_upper(
    successes: int, total: int, confidence: float = CONFIDENCE
) -> float:
    """Equal-tailed Clopper-Pearson upper bound for a binomial rate."""
    if total <= 0:
        raise ValueError("total must be positive")
    if successes < 0 or successes > total:
        raise ValueError("successes must be between 0 and total")
    alpha = 1.0 - float(confidence)
    target = 1.0 - alpha / 2.0
    k = int(successes)
    n = int(total)
    if k == 0:
        return float(1.0 - (alpha / 2.0) ** (1.0 / n))
    if k == n:
        return 1.0
    a = float(k + 1)
    b = float(n - k)
    low = 0.0
    high = 1.0
    for _ in range(80):
        mid = (low + high) / 2.0
        if _betai(a, b, mid) < target:
            low = mid
        else:
            high = mid
    return float((low + high) / 2.0)


def required_zero_miss_queries(
    upper_bound: float, confidence: float = CONFIDENCE
) -> int | None:
    """Queries needed for a zero-miss 95% upper bound at or below target."""
    if not 0.0 < upper_bound < 1.0:
        raise ValueError("upper_bound must be in (0, 1)")
    alpha = 1.0 - float(confidence)
    value = math.log(alpha / 2.0) / math.log1p(-float(upper_bound))
    return int(math.ceil(value))


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = sum(row["n_queries"] for row in rows)
    k = rows[0]["k"]
    hits = sum(row["top10_hits"] for row in rows)
    top1 = sum(row["top1_hits"] for row in rows)
    zero = sum(row["zero_miss_queries"] for row in rows)
    missed = sum(row["missed_queries"] for row in rows)
    missed_neighbors = sum(row["missed_neighbors"] for row in rows)
    exact = sum(row["exact_order_queries"] for row in rows)
    exact_failures = sum(row["exact_order_failures"] for row in rows)
    return {
        "n_queries": int(n),
        "n_rows": len(rows),
        "recall_at_1": round(top1 / n, 9) if n else None,
        "recall_at_10": round(hits / (n * k), 9) if n else None,
        "zero_miss_queries": int(zero),
        "zero_miss_rate": round(zero / n, 9) if n else None,
        "missed_queries": int(missed),
        "missed_query_rate": round(missed / n, 9) if n else None,
        "missed_query_upper_95": round(clopper_pearson_upper(missed, n), 12),
        "missed_neighbors": int(missed_neighbors),
        "missed_neighbors_per_query": round(missed_neighbors / n, 9) if n else None,
        "exact_order_queries": int(exact),
        "exact_order_rate": round(exact / n, 9) if n else None,
        "exact_order_failures": int(exact_failures),
        "exact_order_failure_upper_95": round(
            clopper_pearson_upper(exact_failures, n), 12
        ),
    }


def _margin_stats(margins: list[dict[str, Any]]) -> dict[str, Any]:
    if not margins:
        return {"available": False}
    top_gap = np.concatenate([np.asarray(item["top_gap"], dtype=float) for item in margins])
    min_gap = np.concatenate([np.asarray(item["min_gap"], dtype=float) for item in margins])
    points = (0, 1, 5, 25, 50, 75, 95, 100)

    def pct(values: np.ndarray) -> dict[str, float]:
        return {
            str(point): round(float(np.percentile(values, point)), 12)
            for point in points
        }

    return {
        "available": True,
        "n_queries": int(len(top_gap)),
        "top10_margin": pct(top_gap),
        "min_adjacent_top10_gap": pct(min_gap),
        "queries_with_exact_boundary_tie": int(np.sum(top_gap <= 1e-12)),
        "queries_with_top10_margin_below_1e-3": int(np.sum(top_gap < 1e-3)),
        "queries_with_top10_margin_below_1e-5": int(np.sum(top_gap < 1e-5)),
        "queries_with_top10_margin_below_1e-8": int(np.sum(top_gap < 1e-8)),
    }


def _fold_from_arrays(
    name: str,
    fold: int,
    train: np.ndarray,
    queries: np.ndarray,
    *,
    extra_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    train = np.asarray(train, dtype=np.float64)
    queries = np.asarray(queries, dtype=np.float64)
    distances = cdist(queries, train, metric="sqeuclidean")
    order = np.argsort(distances, axis=1, kind="stable")
    truth = order[:, : min(K, train.shape[0])]
    ordered = np.take_along_axis(distances, order[:, : min(K + 1, train.shape[0])], axis=1)
    top_gap = ordered[:, K] - ordered[:, K - 1]
    adjacent = np.diff(ordered[:, :K], axis=1)
    min_gap = adjacent.min(axis=1) if adjacent.size else np.zeros(len(ordered))
    return {
        "name": name,
        "fold": int(fold),
        "train": train,
        "queries": queries,
        "truth": truth,
        "meta": {
            "fold": int(fold),
            "train": int(len(train)),
            "queries": int(len(queries)),
            "dim": int(train.shape[1]),
            "train_sha256": _sha256_arrays(train),
            "query_sha256": _sha256_arrays(queries),
            **(extra_meta or {}),
        },
        "margins": {"top_gap": top_gap, "min_gap": min_gap},
    }


def _corpus_20newsgroups(fast: bool) -> dict[str, Any]:
    from experiments.d4_real import load_embeddings

    embeddings, source_meta = load_embeddings(64, seed=7)
    valid = np.linalg.norm(embeddings, axis=1) > 1e-12
    embeddings = embeddings[valid]
    rng = np.random.default_rng(FOLD_SEED)
    order = rng.permutation(len(embeddings))
    n_train = 200 if fast else 5000
    n_query = 50 if fast else 1400
    n_folds = 3
    if n_query * n_folds + n_train > len(embeddings):
        n_query = max(1, (len(embeddings) - n_train) // n_folds)
    folds = []
    for fold in range(n_folds):
        query_idx = order[fold * n_query : (fold + 1) * n_query]
        remaining = np.setdiff1d(order, query_idx, assume_unique=False)
        train_rng = np.random.default_rng(FOLD_SEED + fold + 1)
        train_idx = train_rng.choice(remaining, size=n_train, replace=False)
        train = embeddings[train_idx]
        queries = embeddings[query_idx]
        folds.append(
            _fold_from_arrays(
                "20newsgroups",
                fold,
                train,
                queries,
                extra_meta={"source": "20newsgroups-lsa", "embedding_seed": 7},
            )
        )
    return {
        "id": "20newsgroups",
        "description": "20 Newsgroups TF-IDF LSA 64D, zero-norm rows removed",
        "dim": 64,
        "full_documents": int(len(embeddings)),
        "source_meta": source_meta,
        "corpus_sha256": _sha256_arrays(embeddings),
        "zero_rows_removed": int(np.sum(~valid)),
        "folds": folds,
    }


def _corpus_digits(fast: bool) -> dict[str, Any]:
    from sklearn.datasets import load_digits

    data = load_digits()
    embeddings = data.data.astype(np.float64)
    embeddings = (embeddings - embeddings.mean(axis=0)) / (embeddings.std(axis=0) + 1e-9)
    rng = np.random.default_rng(FOLD_SEED)
    order = rng.permutation(len(embeddings))
    n_train = 120 if fast else 1197
    n_query = 30 if fast else 300
    n_folds = 3
    folds = []
    for fold in range(n_folds):
        query_idx = order[fold * n_query : (fold + 1) * n_query]
        remaining = np.setdiff1d(order, query_idx, assume_unique=False)
        train_rng = np.random.default_rng(FOLD_SEED + fold + 1)
        train_idx = train_rng.choice(remaining, size=n_train, replace=False)
        folds.append(
            _fold_from_arrays(
                "digits",
                fold,
                embeddings[train_idx],
                embeddings[query_idx],
                extra_meta={"source": "sklearn-digits", "standardized": True},
            )
        )
    return {
        "id": "digits",
        "description": "sklearn digits standardized 64D; disjoint query folds",
        "dim": 64,
        "full_documents": int(len(embeddings)),
        "source_meta": {"source": "sklearn-digits", "standardized": True},
        "corpus_sha256": _sha256_arrays(embeddings),
        "folds": folds,
    }


def _corpus_repo_text(fast: bool) -> dict[str, Any]:
    from experiments.lane_text_corpus import embed_text, load_text_corpus

    chunks, source_meta = load_text_corpus()
    rng = np.random.default_rng(FOLD_SEED)
    order = rng.permutation(len(chunks))
    n_train = 150 if fast else 800
    n_query = 40 if fast else 400
    n_folds = 3
    folds = []
    for fold in range(n_folds):
        query_idx = order[fold * n_query : (fold + 1) * n_query]
        remaining = np.setdiff1d(order, query_idx, assume_unique=False)
        train_rng = np.random.default_rng(FOLD_SEED + fold + 1)
        train_idx = train_rng.choice(remaining, size=n_train, replace=False)
        train_texts = [chunks[int(index)] for index in train_idx]
        query_texts = [chunks[int(index)] for index in query_idx]
        train, queries = embed_text(train_texts, query_texts, dim=64)
        folds.append(
            _fold_from_arrays(
                "repo-text",
                fold,
                train,
                queries,
                extra_meta={
                    "source": "repository-markdown-tfidf-svd64",
                    "embedding_fit": "per-fold",
                },
            )
        )
    return {
        "id": "repo-text",
        "description": "repository Markdown TF-IDF + 64D SVD; per-fold embedding",
        "dim": 64,
        "full_documents": int(len(chunks)),
        "source_meta": source_meta,
        "corpus_sha256": source_meta["sha256"],
        "folds": folds,
    }


def _corpus_synthetic(fast: bool) -> dict[str, Any]:
    dim = 64
    clusters = 16
    rng = np.random.default_rng(FOLD_SEED)
    centers = rng.normal(0.0, 1.5, size=(clusters, dim))
    centers /= np.maximum(np.linalg.norm(centers, axis=1, keepdims=True), 1e-12)
    n_train = 200 if fast else 4000
    n_query = 50 if fast else 1500
    n_folds = 3

    def draw(count: int) -> np.ndarray:
        labels = rng.integers(0, clusters, size=count)
        return centers[labels] + rng.normal(0.0, 0.35, size=(count, dim))

    train = draw(n_train)
    folds = []
    for fold in range(n_folds):
        queries = draw(n_query)
        folds.append(
            _fold_from_arrays(
                "synthetic",
                fold,
                train,
                queries,
                extra_meta={
                    "source": "synthetic-clustered-gaussian",
                    "clusters": clusters,
                    "noise_std": 0.35,
                    "generation_seed": FOLD_SEED,
                },
            )
        )
    all_queries = np.concatenate([fold["queries"] for fold in folds])
    return {
        "id": "synthetic",
        "description": "16-cluster Gaussian control, shared train, disjoint query folds",
        "dim": dim,
        "full_documents": int(len(train) + len(all_queries)),
        "source_meta": {
            "source": "synthetic-clustered-gaussian",
            "clusters": clusters,
            "noise_std": 0.35,
            "seed": FOLD_SEED,
        },
        "corpus_sha256": _sha256_arrays(train, all_queries),
        "folds": folds,
    }


_CORPUS_LOADERS = {
    "20newsgroups": _corpus_20newsgroups,
    "digits": _corpus_digits,
    "repo-text": _corpus_repo_text,
    "synthetic": _corpus_synthetic,
}


def _record_result(
    corpus_id: str,
    fold: int,
    config: dict[str, Any],
    codec,
    train: np.ndarray,
    queries: np.ndarray,
    truth: np.ndarray,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    fitted = codec.fit(train)
    fit_ms = (time.perf_counter() - t0) * 1000.0
    t0 = time.perf_counter()
    codes = fitted.encode_batch(train)
    encode_ms = (time.perf_counter() - t0) * 1000.0
    t0 = time.perf_counter()
    decoded = fitted.decode_batch(codes)
    decode_ms = (time.perf_counter() - t0) * 1000.0
    mse = float(np.mean(np.sum((train - decoded) ** 2, axis=1)))
    t0 = time.perf_counter()
    distances = cdist(queries, decoded, metric="sqeuclidean")
    predicted = top_k(distances, truth.shape[1])
    search_ms = (time.perf_counter() - t0) * 1000.0
    counts = compare_predictions(truth, predicted)
    return {
        "corpus": corpus_id,
        "fold": int(fold),
        "config_id": config["id"],
        "family": config["family"],
        "codec": config["codec"],
        "base_bits": int(config["base_bits"]),
        "residual_bits": int(config["residual_bits"]),
        "bytes_per_vector": int(fitted.nbytes),
        "compression_vs_float32": round((train.shape[1] * 4) / fitted.nbytes, 6),
        "mse": round(mse, 15),
        "fit_ms": round(fit_ms, 5),
        "encode_ms": round(encode_ms, 5),
        "decode_ms": round(decode_ms, 5),
        "search_ms": round(search_ms, 5),
        **counts,
    }


def _aggregate_and_shelf(
    results: list[dict[str, Any]],
    configs: tuple[dict[str, Any], ...],
    corpus_ids: list[str],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    by_corpus_config: dict[str, dict[str, Any]] = {}
    overall_config: dict[str, dict[str, Any]] = {}
    for config in configs:
        cid = config["id"]
        overall_rows = [row for row in results if row["config_id"] == cid]
        if not overall_rows:
            continue
        overall_metrics = _summarize(overall_rows)
        weighted_mse = sum(
            row["mse"] * row["n_queries"] for row in overall_rows
        ) / max(1, sum(row["n_queries"] for row in overall_rows))
        overall_config[cid] = {
            "config_id": cid,
            "family": config["family"],
            "codec": config["codec"],
            "base_bits": config["base_bits"],
            "residual_bits": config["residual_bits"],
            "bytes_per_vector": overall_rows[0]["bytes_per_vector"],
            "compression_vs_float32": overall_rows[0]["compression_vs_float32"],
            "mean_mse": round(weighted_mse, 15),
            **overall_metrics,
            "fit_ms_sum": round(sum(row["fit_ms"] for row in overall_rows), 5),
            "encode_ms_sum": round(sum(row["encode_ms"] for row in overall_rows), 5),
            "decode_ms_sum": round(sum(row["decode_ms"] for row in overall_rows), 5),
            "search_ms_sum": round(sum(row["search_ms"] for row in overall_rows), 5),
        }
        for corpus_id in corpus_ids:
            rows = [row for row in overall_rows if row["corpus"] == corpus_id]
            if not rows:
                continue
            metrics = _summarize(rows)
            mse = sum(row["mse"] * row["n_queries"] for row in rows) / max(
                1, sum(row["n_queries"] for row in rows)
            )
            by_corpus_config.setdefault(corpus_id, {})[cid] = {
                "config_id": cid,
                "family": config["family"],
                "codec": config["codec"],
                "base_bits": config["base_bits"],
                "residual_bits": config["residual_bits"],
                "bytes_per_vector": rows[0]["bytes_per_vector"],
                "compression_vs_float32": rows[0]["compression_vs_float32"],
                "mean_mse": round(mse, 15),
                **metrics,
            }

    def best_zero_miss(rows: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
        candidates = [row for row in rows.values() if row["missed_queries"] == 0]
        if not candidates:
            return None
        return dict(
            sorted(
                candidates,
                key=lambda row: (
                    row["bytes_per_vector"],
                    row["exact_order_failures"],
                    row["config_id"],
                ),
            )[0]
        )

    def best_for_bound(
        rows: dict[str, dict[str, Any]], field: str, threshold: float
    ) -> dict[str, Any] | None:
        candidates = [row for row in rows.values() if row[field] <= threshold]
        if not candidates:
            return None
        return dict(
            sorted(
                candidates,
                key=lambda row: (
                    row["bytes_per_vector"],
                    row[field],
                    row["config_id"],
                ),
            )[0]
        )

    thresholds = (1e-3, 1e-4, 1e-5)
    shelves: dict[str, Any] = {}
    for scope, rows in (
        [("overall", overall_config)]
        + [(corpus_id, by_corpus_config.get(corpus_id, {})) for corpus_id in corpus_ids]
    ):
        zero = best_zero_miss(rows)
        shelves[scope] = {
            "zero_miss_configs": sorted(
                row["config_id"]
                for row in rows.values()
                if row["missed_queries"] == 0
            ),
            "minimal_bytes_zero_miss": zero,
            "bounds": {
                str(threshold): {
                    "missed_query_upper_95": best_for_bound(
                        rows, "missed_query_upper_95", threshold
                    ),
                    "exact_order_failure_upper_95": best_for_bound(
                        rows, "exact_order_failure_upper_95", threshold
                    ),
                }
                for threshold in thresholds
            },
        }

    zero_overall = [
        row["config_id"]
        for row in overall_config.values()
        if row["missed_queries"] == 0
    ]
    shelf_summary = {
        "overall_zero_miss_configs": zero_overall,
        "overall_minimal_bytes_zero_miss": shelves["overall"][
            "minimal_bytes_zero_miss"
        ],
        "thresholds": {
            str(threshold): shelves["overall"]["bounds"][str(threshold)]
            for threshold in thresholds
        },
        "per_corpus": {
            corpus_id: {
                "zero_miss_configs": shelves[corpus_id]["zero_miss_configs"],
                "minimal_bytes_zero_miss": shelves[corpus_id][
                    "minimal_bytes_zero_miss"
                ],
                "thresholds": shelves[corpus_id]["bounds"],
            }
            for corpus_id in corpus_ids
        },
    }
    return by_corpus_config, overall_config, shelf_summary


def _render_report(receipt: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# T272-PERF-CA4BF - Near-exact holdout and miss-rate bounds")
    lines.append("")
    lines.append(f"Schema: `{receipt['schema']}`  ")
    lines.append(f"Task key: `{receipt['task_key']}`  ")
    lines.append(f"Generated: {receipt['generated_at']}  ")
    lines.append(f"Command: `{receipt['command']}`  ")
    lines.append(f"Elapsed: {receipt['elapsed_seconds']:.2f} s")
    lines.append("")
    lines.append("## Question")
    lines.append("")
    lines.append(
        "How often does each residual E8 precision miss a true top-10 partner on "
        "independent holdout queries, and what 95% upper bound does the sample "
        "support? The goal is to locate the smallest near-exact byte width without "
        "claiming a one-in-a-trillion guarantee from a finite holdout."
    )
    lines.append("")
    lines.append("## Method")
    lines.append("")
    lines.append(
        "- Corpora: 20 Newsgroups LSA 64D (zero-norm rows removed), sklearn digits "
        "standardized 64D, repository Markdown TF-IDF/SVD 64D, and a 16-cluster "
        "Gaussian control. Each corpus has three disjoint query folds; train rows "
        "are drawn from outside the fold's query set (the synthetic control shares "
        "one train set across its disjoint query folds). Repository-text folds are "
        "embedded independently with its deterministic TF-IDF/SVD pipeline. "
        "Digit folds use 300 queries each (900 unique total) because 1,797 digits "
        "cannot provide three disjoint 600-query folds; the other corpora use "
        "1,200-4,500 unique queries. Pooled total: 10,800 unique queries per config."
    )
    lines.append(
        "- Truth and predictions use exact squared L2 with stable tie order by "
        "training row index. Queries stay unquantized. Metrics are exact ordered "
        "top-10 equality, top-1 agreement, set recall@10, and missed queries "
        "(at least one true top-10 neighbor absent)."
    )
    lines.append(
        "- Confidence bounds are equal-tailed 95% Clopper-Pearson upper bounds "
        "on the binomial missed-query rate and exact-order failure rate. "
        "The binomial model assumes query rows are independent; repeated corpus "
        "documents across folds are avoided by disjoint query folds, but corpus "
        "and train resampling caveats still apply."
    )
    lines.append("")
    lines.append("### Query budget needed for a zero-miss 95% upper bound")
    lines.append("")
    lines.append("| target upper bound | queries needed (two-sided 95%) |")
    lines.append("| ---: | ---: |")
    for target, required in receipt["required_queries_for_upper_bound"].items():
        lines.append(f"| {target} | {required:,} |")
    lines.append("")
    lines.append("## Overall results")
    lines.append("")
    lines.append(
        "| config | codec | bytes | recall@1 | recall@10 | zero-miss | missed q | 95% upper | exact order | exact fail 95% upper |"
    )
    lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for row in sorted(
        receipt["overall"].values(),
        key=lambda item: (item["bytes_per_vector"], item["config_id"]),
    ):
        lines.append(
            f"| `{row['config_id']}` | `{row['codec']}` | {row['bytes_per_vector']} | "
            f"{row['recall_at_1']:.6f} | {row['recall_at_10']:.6f} | "
            f"{row['zero_miss_queries']}/{row['n_queries']} | "
            f"{row['missed_queries']} | {row['missed_query_upper_95']:.3e} | "
            f"{row['exact_order_queries']}/{row['n_queries']} | "
            f"{row['exact_order_failure_upper_95']:.3e} |"
        )
    lines.append("")
    shelf = receipt["shelf"]
    zero = shelf["overall_minimal_bytes_zero_miss"]
    lines.append("## Near-exact shelf")
    lines.append("")
    if zero is None:
        lines.append("- No configuration had zero missed top-10 partners overall.")
    else:
        lines.append(
            f"- Smallest zero-miss configuration overall: `{zero['config_id']}` "
            f"at {zero['bytes_per_vector']} B, {zero['zero_miss_queries']}/"
            f"{zero['n_queries']} queries with no missed top-10 partner, "
            f"{zero['exact_order_failures']} exact-order failures "
            f"(95% missed-query upper bound {zero['missed_query_upper_95']:.3e})."
        )
    lines.append(
        f"- Overall zero-miss configurations: {', '.join(f'`{item}`' for item in shelf['overall_zero_miss_configs']) or 'none'}."
    )
    for threshold, entries in shelf["thresholds"].items():
        missed = entries["missed_query_upper_95"]
        exact = entries["exact_order_failure_upper_95"]
        missed_text = (
            f"`{missed['config_id']}` at {missed['bytes_per_vector']} B"
            if missed
            else "none"
        )
        exact_text = (
            f"`{exact['config_id']}` at {exact['bytes_per_vector']} B"
            if exact
            else "none"
        )
        lines.append(
            f"- Upper bound <= {float(threshold):g}: missed-query {missed_text}; "
            f"exact-order {exact_text}."
        )
    lines.append("")
    lines.append("### Per-corpus zero-miss and upper-bound shelf")
    lines.append("")
    lines.append(
        "| corpus | queries | zero-miss configs | minimal bytes zero-miss | config | <=1e-3 missed-query | <=1e-4 missed-query |"
    )
    lines.append("| --- | ---: | ---: | ---: | --- | --- | --- |")
    for corpus_id in receipt["corpora"]:
        info = shelf["per_corpus"][corpus_id]
        best = info["minimal_bytes_zero_miss"]
        n_queries = next(
            item["n_queries"]
            for item in receipt["corpora"][corpus_id]["summary"].values()
        )
        at_1e3 = info["thresholds"]["0.001"]["missed_query_upper_95"]
        at_1e4 = info["thresholds"]["0.0001"]["missed_query_upper_95"]
        lines.append(
            f"| {corpus_id} | {n_queries} | {len(info['zero_miss_configs'])} | "
            f"{best['bytes_per_vector'] if best else 'n/a'} | "
            f"{'`' + best['config_id'] + '`' if best else 'none'} | "
            f"{'`' + at_1e3['config_id'] + '` @ ' + str(at_1e3['bytes_per_vector']) + 'B' if at_1e3 else 'none'} | "
            f"{'`' + at_1e4['config_id'] + '` @ ' + str(at_1e4['bytes_per_vector']) + 'B' if at_1e4 else 'none'} |"
        )
    lines.append("")
    lines.append("## Corpus details and margin distribution")
    lines.append("")
    for corpus_id, corpus in receipt["corpora"].items():
        folds = corpus["folds"]
        marginal = corpus["margins"]
        lines.append(
            f"- **{corpus_id}**: {corpus['description']}; full documents "
            f"{corpus['full_documents']:,}; folds "
            + ", ".join(
                f"{fold['train']} train/{fold['queries']} queries" for fold in folds
            )
            + f"; top-10 boundary margin p1/p50/p95 = "
            f"{marginal['top10_margin']['1']:.3e}/"
            f"{marginal['top10_margin']['50']:.3e}/"
            f"{marginal['top10_margin']['95']:.3e}; "
            f"queries with margin < 1e-3: "
            f"{marginal['queries_with_top10_margin_below_1e-3']}/{marginal['n_queries']}."
        )
    lines.append("")
    lines.append("## Caveats")
    lines.append("")
    for caveat in receipt["caveats"]:
        lines.append(f"- {caveat}")
    lines.append("")
    lines.append("## Reproduce")
    lines.append("")
    lines.append("```bash")
    lines.append(receipt["command"])
    lines.append("PYTHONPATH=. python3 -m pytest -q tests/test_near_exact_holdout.py")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def run(
    *,
    corpora: list[str] | None = None,
    fast: bool = False,
    out: Path | str = DEFAULT_OUT,
    report: Path | str | None = DEFAULT_REPORT,
    command: str | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    names = list(corpora) if corpora else list(_CORPUS_LOADERS)
    for name in names:
        if name not in _CORPUS_LOADERS:
            raise ValueError(f"unknown corpus: {name!r}")

    corpora_data: dict[str, Any] = {}
    results: list[dict[str, Any]] = []
    for name in names:
        corpus = _CORPUS_LOADERS[name](fast)
        corpus_id = corpus["id"]
        fold_meta = []
        margins = []
        for fold in corpus["folds"]:
            fold_meta.append(fold["meta"])
            margins.append(fold["margins"])
            for config in CONFIGS:
                codec = make_codec(
                    config["codec"],
                    corpus["dim"],
                    config["base_bits"],
                    config["residual_bits"],
                )
                results.append(
                    _record_result(
                        corpus_id,
                        fold["fold"],
                        config,
                        codec,
                        fold["train"],
                        fold["queries"],
                        fold["truth"],
                    )
                )
        corpora_data[corpus_id] = {
            "description": corpus["description"],
            "dim": corpus["dim"],
            "full_documents": corpus["full_documents"],
            "source_meta": corpus["source_meta"],
            "corpus_sha256": corpus["corpus_sha256"],
            "zero_rows_removed": corpus.get("zero_rows_removed", 0),
            "folds": fold_meta,
            "margins": _margin_stats(margins),
            "summary": {},
        }

    configs = tuple(
        config for config in CONFIGS if any(row["config_id"] == config["id"] for row in results)
    )
    corpus_ids = list(corpora_data)
    by_corpus_config, overall_config, shelf = _aggregate_and_shelf(
        results, configs, corpus_ids
    )
    for corpus_id in corpus_ids:
        corpora_data[corpus_id]["summary"] = by_corpus_config.get(corpus_id, {})

    bytes_by_config = {
        row["config_id"]: row["bytes_per_vector"]
        for row in results
    }
    config_meta = []
    for config in configs:
        cid = config["id"]
        config_meta.append(
            {
                **config,
                "bytes_per_vector": bytes_by_config.get(cid),
                "compression_vs_float32": round(
                    (64 * 4) / bytes_by_config[cid], 6
                )
                if bytes_by_config.get(cid)
                else None,
            }
        )

    required = {
        str(target): required_zero_miss_queries(target)
        for target in (1e-3, 1e-4, 1e-5, 1e-6, 1e-9, 1e-12)
    }
    receipt = {
        "schema": SCHEMA,
        "harness_version": HARNESS_VERSION,
        "task_key": TASK_KEY,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "command": command
        or "PYTHONPATH=. python3 experiments/near_exact_holdout.py",
        "fast": bool(fast),
        "k": K,
        "confidence": CONFIDENCE,
        "confidence_method": (
            "equal-tailed Clopper-Pearson upper bound; zero-miss bound "
            "1 - (alpha/2)^(1/n) with alpha=0.05"
        ),
        "metric_definitions": {
            "recall_at_1": "fraction of queries whose top-1 row matches exact truth",
            "recall_at_10": "mean set overlap with exact top-10 divided by 10",
            "zero_miss_queries": "queries with all ten true top-10 rows present",
            "missed_queries": "queries missing at least one true top-10 row",
            "exact_order_queries": "queries whose ordered top-10 list matches truth",
            "exact_order_failures": "queries whose ordered top-10 list differs from truth",
            "missed_neighbors": "sum over queries of missing true top-10 rows",
            "top10_margin": "exact squared-L2 distance rank 11 minus rank 10",
        },
        "configs": config_meta,
        "required_queries_for_upper_bound": required,
        "corpora": corpora_data,
        "results": results,
        "overall": overall_config,
        "by_corpus": by_corpus_config,
        "shelf": shelf,
        "caveats": [
            "Fixed finite holdouts cannot prove a 1e-12 miss rate. Zero misses on this receipt's query count only bounds the rate at the listed 95% upper bound.",
            "Exact inference of one-in-a-trillion misses would require on the order of 3.69e12 independent queries under the two-sided 95% zero-miss bound, which is not available from these corpora.",
            "Queries are unquantized; store paths that retain original vectors can rerank exactly. This study measures code-only ranking fidelity.",
            "Disjoint query folds avoid duplicate query documents within a corpus, but train rows are resampled from the same fixed corpus and folds are not independent corpora.",
            "Pooled overall rates mix four corpora with different difficulty and embedding types; use the per-corpus bounds when reasoning about one target workload.",
            "Digits has only 1,797 documents, so its three disjoint query folds hold 300 queries each (900 unique total) rather than three reused 600-query splits.",
            "Top-k recall is not monotonic in precision: a wider code can move a near-tie boundary either way, so choose the shelf with margin headroom rather than assuming every extra bit wins.",
            "MSE and timings are indicative single-run measurements on a shared 2-core runner, not scale or production latency claims.",
            "20 Newsgroups and repository-text embeddings are 64D TF-IDF/SVD LSA representations, not neural embeddings; results should be rechecked on target embeddings.",
            "Repo-text folds are independently embedded with a fixed deterministic TF-IDF/SVD pipeline, so each fold is a separate embedding fit.",
        ],
    }
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(receipt, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    if report is not None:
        report_path = Path(report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(_render_report(receipt), encoding="utf-8")

    print(
        json.dumps(
            {
                "schema": SCHEMA,
                "task_key": TASK_KEY,
                "queries": sum(
                    item["n_queries"] for item in receipt["overall"].values()
                )
                // max(1, len(receipt["overall"])),
                "elapsed_seconds": receipt["elapsed_seconds"],
                "shelf": {
                    "overall_zero_miss_configs": shelf["overall_zero_miss_configs"],
                    "minimal_bytes_zero_miss": (
                        shelf["overall_minimal_bytes_zero_miss"]["config_id"]
                        + ":"
                        + str(
                            shelf["overall_minimal_bytes_zero_miss"]["bytes_per_vector"]
                        )
                        if shelf["overall_minimal_bytes_zero_miss"]
                        else None
                    ),
                },
            },
            indent=2,
        )
    )
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "T272-PERF-CA4BF near-exact holdout: multi-fold exact top-k fidelity "
            "and Clopper-Pearson miss-rate bounds."
        )
    )
    parser.add_argument(
        "--corpora",
        default="",
        help="comma-separated subset of 20newsgroups,digits,repo-text,synthetic",
    )
    parser.add_argument("--fast", action="store_true", help="small smoke split")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    parser.add_argument("--no-report", action="store_true")
    args = parser.parse_args(argv)
    selected = [item.strip() for item in args.corpora.split(",") if item.strip()]
    command = "PYTHONPATH=. python3 experiments/near_exact_holdout.py"
    if args.fast:
        command += " --fast"
    if selected:
        command += " --corpora " + ",".join(selected)
    run(
        corpora=selected or None,
        fast=args.fast,
        out=args.out,
        report=None if args.no_report else args.report,
        command=command,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
