"""Deterministic community algorithm arena for Mycelium codec lanes.

Run a fair, data-only comparison of built-in codec families and registered
submissions on fixed corpora. The arena never executes code from submitted
JSON; submissions may only select an in-process registered ``codec_id``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shlex
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

import mycelium
from mycelium.store.algo_registry import (
    ALGORITHM_SCHEMA,
    DEFAULT_FIT,
    DEFAULT_PROPOSAL_TYPE,
    DEFAULT_TRANSFORM,
    DEFAULT_TRANSFORM_SEED,
    ManifestError,
    all_entries,
    load_submission,
    proposal_axes,
    registry_manifest,
    submission_codec_entry,
    validate_submission,
)
from mycelium.store.transforms import make_arena_transform

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_NAME = "mycelium-algo-arena@1"
HARNESS_VERSION = "1"
DEFAULT_OUT = ROOT / "labs/data/algo_arena.json"
DEFAULT_CORPORA = ("digits", "20newsgroups", "repo-text", "synthetic")
RECALL_THRESHOLDS = (
    ("0.95", 0.95),
    ("0.99", 0.99),
    ("0.995", 0.995),
    ("0.999", 0.999),
    ("1.0", 1.0),
)

PROFILES: dict[str, dict[str, Any]] = {
    "quick": {
        "train": {"digits": 200, "20newsgroups": 200, "repo-text": 150, "synthetic": 150},
        "queries": {"digits": 40, "20newsgroups": 40, "repo-text": 30, "synthetic": 40},
    },
    "standard": {
        "train": {"digits": 800, "20newsgroups": 1000, "repo-text": 500, "synthetic": 800},
        "queries": {"digits": 200, "20newsgroups": 200, "repo-text": 150, "synthetic": 200},
    },
    "full": {
        "train": {"digits": 1197, "20newsgroups": 2000, "repo-text": 900, "synthetic": 2000},
        "queries": {"digits": 600, "20newsgroups": 500, "repo-text": 300, "synthetic": 500},
    },
}

CAVEATS = [
    "Recall metrics use exact squared-L2 truth on each fixed train/query split.",
    "Synthetic corpora are controls, not claims about real embedding workloads.",
    "Reported timings are single-host wall times and are not scale claims.",
    "self_reported submission values are never trusted for ranking or promotion.",
    "No submitted data is executed; a winner needs reviewed in-process code before it can become a lane.",
    "coordinate-standardize, global-standardize, and per-block-standardize are arena-only fit studies; they are not registered runnable lanes.",
    "orthogonal, permutation, and dct are reviewed arena-only transforms; only identity and hadamard are portable lane transforms.",
]


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("arena produced a non-finite number")
        return float(value)
    if isinstance(value, np.generic):
        return _json_safe(value.item())
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    raise TypeError(f"arena value is not JSON-safe: {type(value).__name__}")


def _corpus_digest(train: np.ndarray, queries: np.ndarray) -> str:
    digest = hashlib.sha256()
    digest.update(np.asarray(train, dtype=np.float32).tobytes())
    digest.update(np.asarray(queries, dtype=np.float32).tobytes())
    digest.update(f"|{train.shape[1]}|{len(train)}|{len(queries)}".encode("ascii"))
    return digest.hexdigest()


def _split_embedding(
    embeddings: np.ndarray, n_train: int, n_query: int, seed: int
) -> tuple[np.ndarray, np.ndarray]:
    array = np.asarray(embeddings, dtype=np.float64)
    if array.ndim != 2 or len(array) < 2:
        raise ValueError("embedding corpus must be a 2-D array with at least 2 rows")
    order = np.random.default_rng(seed).permutation(len(array))
    if n_query >= len(array):
        n_query = max(1, len(array) // 5)
    if n_train > len(array) - n_query:
        n_train = max(1, len(array) - n_query)
    train = array[order[:n_train]]
    queries = array[order[n_train : n_train + n_query]]
    if len(train) == 0 or len(queries) == 0:
        raise ValueError("corpus split produced an empty side")
    return train, queries


def _load_digits_corpus(profile: str, seed: int) -> dict[str, Any]:
    from sklearn.datasets import load_digits

    data = load_digits()
    embeddings = data.data.astype(np.float64)
    embeddings = (embeddings - embeddings.mean(axis=0)) / (
        embeddings.std(axis=0) + 1e-9
    )
    train, queries = _split_embedding(
        embeddings,
        PROFILES[profile]["train"]["digits"],
        PROFILES[profile]["queries"]["digits"],
        seed,
    )
    return {
        "id": "digits",
        "dim": int(train.shape[1]),
        "train": train,
        "queries": queries,
        "metadata": {
            "source": "sklearn-digits",
            "documents": int(len(embeddings)),
            "modality": "image-pixels",
            "standardized": True,
            "seed": seed,
        },
    }


def _load_20news_corpus(profile: str, seed: int) -> dict[str, Any]:
    from experiments.d4_real import load_embeddings

    embeddings, meta = load_embeddings(64, seed=seed)
    train, queries = _split_embedding(
        embeddings,
        PROFILES[profile]["train"]["20newsgroups"],
        PROFILES[profile]["queries"]["20newsgroups"],
        seed,
    )
    return {
        "id": "20newsgroups",
        "dim": int(train.shape[1]),
        "train": train,
        "queries": queries,
        "metadata": {**meta, "seed": seed, "split_seed": seed},
    }


def _load_repo_text_corpus(profile: str, seed: int) -> dict[str, Any]:
    from experiments.lane_text_corpus import embed_text, load_text_corpus, split_text

    chunks, meta = load_text_corpus()
    requested_train = PROFILES[profile]["train"]["repo-text"]
    requested_queries = PROFILES[profile]["queries"]["repo-text"]
    n_queries = min(requested_queries, max(1, len(chunks) - 1))
    n_train = min(requested_train, max(1, len(chunks) - n_queries))
    if n_train + n_queries > len(chunks):
        n_queries = max(1, len(chunks) - n_train)
    train_texts, query_texts = split_text(
        chunks, train_size=n_train, queries=n_queries, seed=seed
    )
    train, queries = embed_text(train_texts, query_texts, dim=64)
    return {
        "id": "repo-text",
        "dim": int(train.shape[1]),
        "train": np.asarray(train, dtype=np.float64),
        "queries": np.asarray(queries, dtype=np.float64),
        "metadata": {
            **meta,
            "seed": seed,
            "requested_train": requested_train,
            "requested_queries": requested_queries,
        },
    }


def _load_synthetic_corpus(profile: str, seed: int) -> dict[str, Any]:
    dim = 64
    clusters = 16
    rng = np.random.default_rng(seed)
    centers = rng.normal(0.0, 1.5, size=(clusters, dim))
    centers /= np.maximum(np.linalg.norm(centers, axis=1, keepdims=True), 1e-12)

    def draw(count: int) -> np.ndarray:
        labels = rng.integers(0, clusters, size=count)
        return centers[labels] + rng.normal(0.0, 0.35, size=(count, dim))

    train = draw(PROFILES[profile]["train"]["synthetic"])
    queries = draw(PROFILES[profile]["queries"]["synthetic"])
    return {
        "id": "synthetic",
        "dim": dim,
        "train": train,
        "queries": queries,
        "metadata": {
            "source": "synthetic-clustered-gaussian",
            "clusters": clusters,
            "noise_std": 0.35,
            "seed": seed,
        },
    }


_CORPUS_LOADERS = {
    "digits": _load_digits_corpus,
    "20newsgroups": _load_20news_corpus,
    "repo-text": _load_repo_text_corpus,
    "synthetic": _load_synthetic_corpus,
}


def load_corpora(
    profile: str = "standard",
    names: list[str] | tuple[str, ...] | None = None,
    seed: int = 7,
) -> tuple[list[dict[str, Any]], list[str]]:
    if profile not in PROFILES:
        raise ValueError(f"unknown arena profile: {profile!r}")
    selected = list(names) if names else list(DEFAULT_CORPORA)
    corpora: list[dict[str, Any]] = []
    warnings: list[str] = []
    for name in selected:
        loader = _CORPUS_LOADERS.get(name)
        if loader is None:
            raise ValueError(f"unknown corpus: {name!r}")
        try:
            corpus = loader(profile, seed)
        except Exception as error:
            warnings.append(
                f"corpus {name} skipped: {type(error).__name__}: {error}"
            )
            continue
        corpus = dict(corpus)
        corpus["hash"] = _corpus_digest(corpus["train"], corpus["queries"])
        corpus["n_train"] = int(len(corpus["train"]))
        corpus["n_queries"] = int(len(corpus["queries"]))
        corpora.append(corpus)
    if not corpora:
        raise RuntimeError("no arena corpora could be loaded")
    return corpora, warnings


def _squared_l2(queries: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    queries = np.asarray(queries, dtype=np.float64)
    matrix = np.asarray(matrix, dtype=np.float64)
    try:
        from scipy.spatial.distance import cdist

        return np.asarray(cdist(queries, matrix, metric="sqeuclidean"), dtype=np.float64)
    except Exception:
        distances = np.empty((len(queries), len(matrix)), dtype=np.float64)
        chunk = 64
        for start in range(0, len(queries), chunk):
            q = queries[start : start + chunk]
            diff = q[:, None, :] - matrix[None, :, :]
            distances[start : start + len(q)] = np.sum(diff * diff, axis=2)
        return distances


def _topk_indices(distances: np.ndarray, k: int = 10) -> np.ndarray:
    """Deterministic top-k: ascending squared L2, then ascending row index."""
    if k <= 0:
        raise ValueError("k must be positive")
    order = np.argsort(np.asarray(distances, dtype=np.float64), axis=1, kind="stable")
    return order[:, :k]


def _codec_for(entry, params: dict[str, Any], dim: int):
    from mycelium.store.codec_registry import make_codec

    base_bits = params.get("base_bits", params.get("bits", 6))
    residual_bits = params.get("residual_bits", 5)
    if isinstance(base_bits, bool) or not isinstance(base_bits, int):
        raise ValueError("base_bits/bits must be an integer")
    if isinstance(residual_bits, bool) or not isinstance(residual_bits, int):
        raise ValueError("residual_bits must be an integer")
    return make_codec(entry.codec_id, int(dim), int(base_bits), int(residual_bits))


def _result_id(algorithm_id: str, params: dict[str, Any]) -> str:
    payload = json.dumps(params, sort_keys=True, separators=(",", ":"))
    return f"{algorithm_id}@{payload}"


def _proposal_fields(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Return validated proposal axes from an in-process entry's metadata."""
    try:
        return proposal_axes(metadata or {})
    except ManifestError as error:
        raise ValueError(str(error)) from error


def _run_id_for(entry, params: dict[str, Any], proposal: dict[str, Any]) -> str:
    # Built-in algorithms keep their historical id. Submissions include the
    # proposal axes so two files with the same id and codec params but a
    # different transform or fit stay distinct in the result table.
    if getattr(entry, "source", "") != "submission":
        return _result_id(entry.id, params)
    return _result_id(entry.id, {"params": params, **proposal})


def _evaluate_codec_arrays(
    codec,
    fit_train: np.ndarray,
    fit_queries: np.ndarray,
    truth_topk: np.ndarray,
    *,
    k: int = 10,
    trials: int = 1,
    include_timings: bool = True,
    mse_reference: np.ndarray | None = None,
    inverse_scale: np.ndarray | None = None,
    inverse_mean: np.ndarray | None = None,
) -> dict[str, Any]:
    """Evaluate a codec in one fixed search space.

    Codec fit, encode, decode, and query search all use ``fit_train`` and
    ``fit_queries``. When a fit study wraps the codec with coordinate
    standardization, ``mse_reference`` and the optional inverse arrays report
    MSE in the pre-standardized (transformed) space while search and recall
    stay in the standardized space.
    """
    fit_train = np.asarray(fit_train, dtype=np.float64)
    fit_queries = np.asarray(fit_queries, dtype=np.float64)
    if trials <= 0:
        raise ValueError("trials must be positive")
    started = time.perf_counter()
    codec.fit(fit_train)
    fit_ms = (time.perf_counter() - started) * 1000.0 if include_timings else 0.0

    started = time.perf_counter()
    if hasattr(codec, "encode_batch"):
        codes = list(codec.encode_batch(fit_train))
    else:
        codes = [codec.encode(vector) for vector in fit_train]
    encode_ms = (time.perf_counter() - started) * 1000.0 if include_timings else 0.0

    started = time.perf_counter()
    if hasattr(codec, "decode_batch"):
        decoded = np.asarray(codec.decode_batch(codes), dtype=np.float64)
    else:
        decoded = np.asarray([codec.decode(code) for code in codes], dtype=np.float64)
    decode_ms = (time.perf_counter() - started) * 1000.0 if include_timings else 0.0
    if decoded.shape != fit_train.shape:
        raise ValueError(
            f"decoded shape {decoded.shape} does not match train shape {fit_train.shape}"
        )
    if not np.isfinite(decoded).all():
        raise ValueError("decoded matrix contains non-finite values")

    decoded_mse = decoded
    if inverse_scale is not None:
        scale_array = np.asarray(inverse_scale, dtype=np.float64)
        mean_array = (
            np.zeros((), dtype=np.float64)
            if inverse_mean is None
            else np.asarray(inverse_mean, dtype=np.float64)
        )
        if scale_array.ndim == 0 and mean_array.ndim == 0:
            decoded_mse = decoded_mse * scale_array + mean_array
        elif scale_array.shape == (fit_train.shape[1],) and mean_array.shape == (
            fit_train.shape[1],
        ):
            decoded_mse = (
                decoded_mse * scale_array[None, :] + mean_array[None, :]
            )
        else:
            raise ValueError("inverse fit arrays do not match the vector dimension")
    reference = fit_train if mse_reference is None else np.asarray(mse_reference, dtype=np.float64)
    if reference.shape != decoded_mse.shape:
        raise ValueError("MSE reference shape does not match decoded shape")
    if not np.isfinite(decoded_mse).all():
        raise ValueError("decoded matrix contains non-finite values after inverse fit mapping")
    mse = float(np.mean(np.sum((reference - decoded_mse) ** 2, axis=1)))
    search_samples: list[float] = []
    predicted = None
    for _ in range(trials if include_timings else 1):
        started = time.perf_counter()
        distances = _squared_l2(fit_queries, decoded)
        predicted = _topk_indices(distances, k)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if include_timings:
            search_samples.append(elapsed_ms)
    assert predicted is not None
    if predicted.shape != truth_topk.shape:
        raise ValueError("prediction shape does not match truth shape")
    top1 = float(np.mean(predicted[:, 0] == truth_topk[:, 0]))
    recall = float(
        np.mean(
            [
                len(set(predicted[row].tolist()) & set(truth_topk[row].tolist()))
                / float(k)
                for row in range(len(fit_queries))
            ]
        )
    )
    exact_query_rate = float(
        np.mean(
            [
                bool(np.array_equal(predicted[row], truth_topk[row]))
                for row in range(len(fit_queries))
            ]
        )
    )
    nbytes = int(getattr(codec, "nbytes", 0))
    if nbytes <= 0:
        raise ValueError("codec did not declare a positive nbytes")
    metrics = {
        "bytes_per_code": nbytes,
        "compression_ratio": float((fit_train.shape[1] * 4) / nbytes),
        "mse": mse,
        "recall_at_1": top1,
        "recall_at_10": recall if k == 10 else None,
        "recall_at_k": recall,
        "exact_query_rate": exact_query_rate,
        "queries": int(len(fit_queries)),
        "fit_ms": fit_ms,
        "encode_ms": encode_ms,
        "decode_ms": decode_ms,
        "search_ms": min(search_samples) if search_samples else 0.0,
    }
    return metrics


def evaluate_codec(
    codec,
    train: np.ndarray,
    queries: np.ndarray,
    truth_topk: np.ndarray,
    *,
    k: int = 10,
    trials: int = 1,
    include_timings: bool = True,
) -> dict[str, Any]:
    """Evaluate one fitted-capable codec on fixed train/query matrices."""
    return _evaluate_codec_arrays(
        codec,
        train,
        queries,
        truth_topk,
        k=k,
        trials=trials,
        include_timings=include_timings,
    )


def _codec_block_size(codec, dim: int) -> int:
    """Return the coordinate block size used by a codec's own fit."""
    n_blocks = getattr(codec, "n_blocks", None)
    if (
        isinstance(n_blocks, int)
        and not isinstance(n_blocks, bool)
        and n_blocks > 0
        and dim % n_blocks == 0
    ):
        block = dim // n_blocks
        if block > 0:
            return block
    return 1


def _fit_statistics(
    train: np.ndarray, fit_mode: str, block_size: int
) -> tuple[np.ndarray, np.ndarray]:
    """Learn per-coordinate center and scale from the train split only."""
    dim = int(train.shape[1])
    if fit_mode == "coordinate-standardize":
        mean = np.mean(train, axis=0)
        scale = np.maximum(np.std(train, axis=0), 1e-8)
        return mean, scale
    if fit_mode == "global-standardize":
        mean_value = float(np.mean(train))
        scale_value = max(float(np.std(train)), 1e-8)
        return (
            np.asarray(mean_value, dtype=np.float64),
            np.asarray(scale_value, dtype=np.float64),
        )
    if fit_mode == "per-block-standardize":
        block = int(block_size)
        if block <= 0 or dim % block:
            raise ValueError(
                f"per-block-standardize needs dim {dim} divisible by block {block}"
            )
        blocks = np.asarray(train, dtype=np.float64).reshape(
            len(train), dim // block, block
        )
        block_means = np.mean(blocks, axis=(0, 2))
        block_scales = np.maximum(np.std(blocks, axis=(0, 2)), 1e-8)
        mean = np.repeat(block_means, block)
        scale = np.repeat(block_scales, block)
        return mean, scale
    raise ValueError(f"unsupported fit mode: {fit_mode}")


def _evaluate_proposal_codec(
    codec,
    train: np.ndarray,
    queries: np.ndarray,
    default_truth_topk: np.ndarray,
    proposal: dict[str, Any],
    *,
    k: int,
    trials: int,
    include_timings: bool,
) -> dict[str, Any]:
    """Run one codec with reviewed transform and fit proposal axes.

    The transform is applied to train and queries before any fit.  Fit
    statistics are learned from the transformed train split only; queries are
    mapped with those train statistics and never contribute to fit.  Recall
    truth lives in the space the codec searches, while reported MSE is mapped
    back to the pre-fit transformed space so it stays comparable across fit
    studies.
    """
    transform_name = proposal["transform"]
    transform_seed = proposal["transform_seed"]
    fit_mode = proposal["fit"]
    dim = int(train.shape[1])
    transform = make_arena_transform(transform_name, dim, transform_seed)
    allowed_fits = (
        "per-block-center-scale",
        "coordinate-standardize",
        "global-standardize",
        "per-block-standardize",
    )
    if fit_mode not in allowed_fits:
        raise ValueError(f"unsupported fit mode: {fit_mode}")
    if transform_name == "identity" and fit_mode == "per-block-center-scale":
        return evaluate_codec(
            codec,
            train,
            queries,
            default_truth_topk,
            k=k,
            trials=trials,
            include_timings=include_timings,
        )

    if transform_name == "identity":
        train_transformed = np.asarray(train, dtype=np.float64)
        queries_transformed = np.asarray(queries, dtype=np.float64)
    else:
        train_transformed = np.asarray(transform.forward(train), dtype=np.float64)
        queries_transformed = np.asarray(transform.forward(queries), dtype=np.float64)
    if not np.isfinite(train_transformed).all() or not np.isfinite(queries_transformed).all():
        raise ValueError("transform produced non-finite values")

    if fit_mode == "per-block-center-scale":
        # The codec's own fit centers and scales each kernel block.  The
        # reviewed transforms are orthonormal, so transformed-space recall and
        # MSE match original-space recall and MSE.
        truth_topk = _topk_indices(
            _squared_l2(queries_transformed, train_transformed), k
        )
        return evaluate_codec(
            codec,
            train_transformed,
            queries_transformed,
            truth_topk,
            k=k,
            trials=trials,
            include_timings=include_timings,
        )

    block_size = _codec_block_size(codec, dim)
    mean, scale = _fit_statistics(train_transformed, fit_mode, block_size)
    if not np.isfinite(mean).all() or not np.isfinite(scale).all():
        raise ValueError("fit study produced non-finite center or scale")
    train_space = (train_transformed - mean) / scale
    query_space = (queries_transformed - mean) / scale
    # Search truth lives in the standardized space used by the fit study.
    truth_topk = _topk_indices(_squared_l2(query_space, train_space), k)
    return _evaluate_codec_arrays(
        codec,
        train_space,
        query_space,
        truth_topk,
        k=k,
        trials=trials,
        include_timings=include_timings,
        mse_reference=train_transformed,
        inverse_scale=scale,
        inverse_mean=mean,
    )


def _dominates(left: dict[str, Any], right: dict[str, Any]) -> bool:
    a = left["metrics"]
    b = right["metrics"]
    no_worse = (
        a["bytes_per_code"] <= b["bytes_per_code"]
        and a["mse"] <= b["mse"]
        and a["recall_at_k"] >= b["recall_at_k"]
    )
    strictly_better = (
        a["bytes_per_code"] < b["bytes_per_code"]
        or a["mse"] < b["mse"]
        or a["recall_at_k"] > b["recall_at_k"]
    )
    return no_worse and strictly_better


def _pareto(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ok = [row for row in results if row.get("status") == "ok"]
    frontier = [
        row
        for row in ok
        if not any(
            _dominates(other, row) for other in ok if other is not row
        )
    ]
    frontier.sort(
        key=lambda row: (
            row["metrics"]["bytes_per_code"],
            -row["metrics"]["recall_at_k"],
            row["metrics"]["mse"],
            row["run_id"],
        )
    )
    return frontier


def _high_recall_shelf(results: list[dict[str, Any]]) -> dict[str, Any]:
    ok = [row for row in results if row.get("status") == "ok"]
    shelf: dict[str, Any] = {}
    for label, threshold in RECALL_THRESHOLDS:
        candidates = [
            row for row in ok if row["metrics"]["recall_at_k"] >= threshold
        ]
        if not candidates:
            shelf[label] = None
            continue
        best = min(
            candidates,
            key=lambda row: (
                row["metrics"]["bytes_per_code"],
                -row["metrics"]["exact_query_rate"],
                -row["metrics"]["recall_at_k"],
                row["metrics"]["mse"],
                row["run_id"],
            ),
        )
        shelf[label] = {
            "run_id": best["run_id"],
            "algorithm_id": best["algorithm_id"],
            "corpus": best["corpus"],
            "params": best["params"],
            "bytes_per_code": best["metrics"]["bytes_per_code"],
            "mse": best["metrics"]["mse"],
            "recall_at_1": best["metrics"]["recall_at_1"],
            "recall_at_k": best["metrics"]["recall_at_k"],
            "exact_query_rate": best["metrics"]["exact_query_rate"],
        }
    exact = [row for row in ok if row["metrics"]["exact_query_rate"] >= 1.0]
    if exact:
        best = min(
            exact,
            key=lambda row: (
                row["metrics"]["bytes_per_code"],
                -row["metrics"]["recall_at_k"],
                row["metrics"]["mse"],
                row["run_id"],
            ),
        )
        shelf["exact_query_rate=1"] = {
            "run_id": best["run_id"],
            "algorithm_id": best["algorithm_id"],
            "corpus": best["corpus"],
            "params": best["params"],
            "bytes_per_code": best["metrics"]["bytes_per_code"],
            "mse": best["metrics"]["mse"],
            "recall_at_1": best["metrics"]["recall_at_1"],
            "recall_at_k": best["metrics"]["recall_at_k"],
            "exact_query_rate": best["metrics"]["exact_query_rate"],
        }
    else:
        shelf["exact_query_rate=1"] = None
    return shelf


def run_arena(
    *,
    profile: str = "standard",
    corpora: list[str] | tuple[str, ...] | None = None,
    algorithms: list[str] | tuple[str, ...] | None = None,
    submissions: list[dict[str, Any]] | None = None,
    k: int = 10,
    seed: int = 7,
    include_timings: bool = True,
    trials: int = 1,
    task_key: str = "",
    command: str | None = None,
) -> dict[str, Any]:
    """Run the deterministic arena and return a JSON-safe receipt."""
    if k <= 0:
        raise ValueError("k must be positive")
    entries = all_entries()
    selected_ids = list(algorithms) if algorithms else sorted(entries)
    selected = []
    for name in selected_ids:
        if name not in entries:
            raise ValueError(f"unknown algorithm: {name!r}")
        selected.append(entries[name])

    submission_records: list[dict[str, Any]] = []
    for raw in submissions or []:
        submission = validate_submission(raw)
        entry = submission_codec_entry(submission)
        proposal = _proposal_fields(entry.metadata)
        selected.append(entry)
        submission_records.append(
            {
                "id": submission["id"],
                "version": submission["version"],
                "family": submission["family"],
                "codec_id": entry.codec_id,
                "params": submission["params"],
                "proposal_type": proposal["proposal_type"],
                "transform": proposal["transform"],
                "transform_seed": proposal["transform_seed"],
                "fit": proposal["fit"],
                "validated": True,
                "executed": True,
                "self_reported": submission.get("self_reported", {}),
            }
        )

    loaded_corpora, warnings = load_corpora(profile, corpora, seed)
    results: list[dict[str, Any]] = []
    corpus_summaries: list[dict[str, Any]] = []
    for corpus in loaded_corpora:
        truth_started = time.perf_counter()
        truth_distances = _squared_l2(corpus["queries"], corpus["train"])
        truth_topk = _topk_indices(truth_distances, k)
        truth_ms = (time.perf_counter() - truth_started) * 1000.0
        corpus_summaries.append(
            {
                "id": corpus["id"],
                "hash": corpus["hash"],
                "dim": corpus["dim"],
                "train": corpus["n_train"],
                "queries": corpus["n_queries"],
                "metadata": corpus["metadata"],
                "truth_ms": round(truth_ms, 4) if include_timings else 0.0,
            }
        )
        for entry in selected:
            proposal = _proposal_fields(entry.metadata)
            for raw_params in entry.configs:
                params = json.loads(json.dumps(raw_params, sort_keys=True))
                run_id = _run_id_for(entry, params, proposal)
                row: dict[str, Any] = {
                    "run_id": run_id,
                    "algorithm_id": entry.id,
                    "codec_id": entry.codec_id,
                    "params": params,
                    "proposal_type": proposal["proposal_type"],
                    "transform": proposal["transform"],
                    "transform_seed": proposal["transform_seed"],
                    "fit": proposal["fit"],
                    "corpus": corpus["id"],
                    "source": entry.source,
                    "status": "ok",
                }
                try:
                    if corpus["dim"] % entry.dim_multiple:
                        raise ValueError(
                            f"dim {corpus['dim']} is not a multiple of {entry.dim_multiple}"
                        )
                    codec = _codec_for(entry, params, corpus["dim"])
                    metrics = _evaluate_proposal_codec(
                        codec,
                        corpus["train"],
                        corpus["queries"],
                        truth_topk,
                        proposal,
                        k=k,
                        trials=trials,
                        include_timings=include_timings,
                    )
                    row["metrics"] = metrics
                except Exception as error:
                    row["status"] = "error"
                    row["error_type"] = type(error).__name__
                    row["error"] = str(error)
                results.append(row)

    results.sort(
        key=lambda row: (
            row["corpus"],
            row["algorithm_id"],
            json.dumps(row["params"], sort_keys=True, separators=(",", ":")),
            json.dumps(
                {
                    "proposal_type": row["proposal_type"],
                    "transform": row["transform"],
                    "transform_seed": row["transform_seed"],
                    "fit": row["fit"],
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
    )
    results_by_corpus: dict[str, list[dict[str, Any]]] = {}
    for row in results:
        results_by_corpus.setdefault(row["corpus"], []).append(row)
    pareto: dict[str, list[dict[str, Any]]] = {}
    shelf: dict[str, dict[str, Any]] = {}
    for corpus_id in sorted(results_by_corpus):
        corpus_rows = results_by_corpus[corpus_id]
        pareto[corpus_id] = [
            {
                "run_id": row["run_id"],
                "algorithm_id": row["algorithm_id"],
                "params": row["params"],
                "proposal_type": row["proposal_type"],
                "transform": row["transform"],
                "transform_seed": row["transform_seed"],
                "fit": row["fit"],
                "bytes_per_code": row["metrics"]["bytes_per_code"],
                "mse": row["metrics"]["mse"],
                "recall_at_1": row["metrics"]["recall_at_1"],
                "recall_at_k": row["metrics"]["recall_at_k"],
                "exact_query_rate": row["metrics"]["exact_query_rate"],
            }
            for row in _pareto(corpus_rows)
        ]
        shelf[corpus_id] = _high_recall_shelf(corpus_rows)

    selected_manifest = [entry.to_manifest() for entry in selected]
    receipt = {
        "schema": SCHEMA_NAME,
        "harness_version": HARNESS_VERSION,
        "code_version": mycelium.__version__,
        "task_key": task_key,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "command": command
        or "python -m experiments.algo_arena "
        + shlex.join(sys.argv[1:]),
        "profile": profile,
        "seed": seed,
        "k": k,
        "trials": trials,
        "timings_included": bool(include_timings),
        "submission_schema": ALGORITHM_SCHEMA,
        "metric_definitions": {
            "bytes_per_code": "Fixed code width in bytes per stored vector.",
            "compression_ratio": "float32 vector bytes (dim * 4) divided by code bytes.",
            "mse": "Mean squared L2 reconstruction error between input and decoded vectors.",
            "recall_at_1": "Fraction of queries whose top-1 row equals exact truth.",
            "recall_at_10": "Mean set overlap with exact top-10 divided by 10 (when k=10).",
            "recall_at_k": "Mean set overlap with exact top-k divided by k.",
            "exact_query_rate": "Fraction of queries whose ordered top-k list matches truth exactly.",
            "search_ms": "Best timed query batch scan + top-k on decoded vectors.",
        },
        "algorithms": selected_manifest,
        "submissions": submission_records,
        "corpora": corpus_summaries,
        "results": results,
        "pareto": pareto,
        "high_recall_shelf": shelf,
        "warnings": warnings,
        "caveats": list(CAVEATS),
    }
    return _json_safe(receipt)


def write_report(receipt: dict[str, Any], path) -> Path:
    path = Path(path)
    lines = [
        "# T269-API-8ATSD - Community algorithm arena",
        "",
        f"Schema: `{receipt['schema']}`  ",
        f"Task key: `{receipt.get('task_key') or 'unassigned'}`  ",
        f"Profile: `{receipt['profile']}`, seed `{receipt['seed']}`, k `{receipt['k']}`  ",
        f"Command: `{receipt['command']}`",
        "",
        "## Purpose",
        "",
        "This arena compares codec lanes on deterministic fixed corpora with exact",
        "top-k truth. It separates measured engine metrics from contributor claims.",
        "Submissions are strict JSON metadata validated against",
        "`schemas/algo_submission.schema.json`; the arena never executes submitted",
        "code and only resolves an in-process registered `codec_id`.",
        "",
        "## Corpora",
        "",
        "| corpus | dim | train | queries | hash |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for corpus in receipt["corpora"]:
        lines.append(
            f"| {corpus['id']} | {corpus['dim']} | {corpus['train']} | "
            f"{corpus['queries']} | `{corpus['hash'][:16]}...` |"
        )
    lines.extend(
        [
            "",
            "## Pareto front",
            "",
        ]
    )
    for corpus_id in sorted(receipt["pareto"]):
        lines.extend(
            [
                f"### {corpus_id}",
                "",
                "| algorithm | params | bytes | MSE | recall@1 | recall@10 | exact queries |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for row in receipt["pareto"][corpus_id]:
            lines.append(
                f"| `{row['algorithm_id']}` | `{json.dumps(row['params'], sort_keys=True)}` | "
                f"{row['bytes_per_code']} | {row['mse']:.3e} | {row['recall_at_1']:.4f} | "
                f"{row['recall_at_k']:.4f} | {row['exact_query_rate']:.4f} |"
            )
        lines.append("")
    lines.extend(
        [
            "## High-recall shelf",
            "",
            "The shelf reports the smallest code meeting each recall threshold. A",
            "threshold entry is `null` when no tested lane reaches it on that corpus.",
            "",
        ]
    )
    thresholds = [label for label, _ in RECALL_THRESHOLDS] + ["exact_query_rate=1"]
    for corpus_id in sorted(receipt["high_recall_shelf"]):
        shelf = receipt["high_recall_shelf"][corpus_id]
        lines.extend(
            [
                f"### {corpus_id}",
                "",
                "| threshold | algorithm | params | bytes | recall@10 | exact queries |",
                "| --- | --- | --- | ---: | ---: | ---: |",
            ]
        )
        for threshold in thresholds:
            chosen = shelf.get(threshold)
            if chosen is None:
                lines.append(f"| {threshold} | - | - | - | - | - |")
            else:
                lines.append(
                    f"| {threshold} | `{chosen['algorithm_id']}` | "
                    f"`{json.dumps(chosen['params'], sort_keys=True)}` | "
                    f"{chosen['bytes_per_code']} | {chosen['recall_at_k']:.4f} | "
                    f"{chosen['exact_query_rate']:.4f} |"
                )
        lines.append("")
    if receipt.get("submissions"):
        lines.extend(["## Submissions", ""])
        for submission in receipt["submissions"]:
            lines.append(
                f"- `{submission['id']}` v{submission['version']} -> "
                f"`{submission['codec_id']}` params `{json.dumps(submission['params'], sort_keys=True)}` "
                f"proposal_type `{submission.get('proposal_type', DEFAULT_PROPOSAL_TYPE)}` "
                f"transform `{submission.get('transform', DEFAULT_TRANSFORM)}` seed "
                f"`{submission.get('transform_seed', DEFAULT_TRANSFORM_SEED)}` "
                f"fit `{submission.get('fit', DEFAULT_FIT)}` "
                "(validated data-only; executed only through registered codec and allowlisted axes)."
            )
        lines.append("")
    lines.extend(["## Caveats", ""])
    for caveat in receipt["caveats"]:
        lines.append(f"- {caveat}")
    if receipt.get("warnings"):
        lines.extend(["", "## Warnings", ""])
        for warning in receipt["warnings"]:
            lines.append(f"- {warning}")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def check_submission(paths: list[str]) -> list[dict[str, Any]]:
    """Validate data-only proposals without running any corpus."""
    proposals: list[dict[str, Any]] = []
    for path in paths:
        submission = load_submission(path)
        proposal = _proposal_fields(
            {
                "proposal_type": submission.get("proposal_type", DEFAULT_PROPOSAL_TYPE),
                "transform": submission.get("transform", DEFAULT_TRANSFORM),
                "transform_seed": submission.get("transform_seed", DEFAULT_TRANSFORM_SEED),
                "fit": submission.get("fit", DEFAULT_FIT),
            }
        )
        record: dict[str, Any] = {
            "id": submission["id"],
            "valid": True,
            "codec_id": submission["codec_id"],
            "params": submission["params"],
            "proposal_type": proposal["proposal_type"],
            "transform": proposal["transform"],
            "transform_seed": proposal["transform_seed"],
            "fit": proposal["fit"],
        }
        try:
            entry = submission_codec_entry(submission)
        except ManifestError as error:
            record["codec_registered"] = False
            record["note"] = str(error)
        else:
            record["codec_registered"] = True
            record["algorithm_id"] = entry.id
            record["next"] = (
                "run the arena with --submission to measure this proposal on the fixed corpora"
            )
        proposals.append(record)
    return proposals


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--profile", choices=sorted(PROFILES), default="standard")
    parser.add_argument(
        "--corpora",
        default=",".join(DEFAULT_CORPORA),
        help="comma-separated corpus ids (digits,20newsgroups,repo-text,synthetic)",
    )
    parser.add_argument(
        "--algorithms",
        default="",
        help="comma-separated algorithm ids; default runs all registered entries",
    )
    parser.add_argument(
        "--submission",
        action="append",
        default=[],
        help="path to a data-only algorithm submission JSON; repeatable",
    )
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--report", default="")
    parser.add_argument("--task-key", default="")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--no-timings", action="store_true")
    parser.add_argument(
        "--check-submission",
        action="append",
        default=[],
        metavar="PATH",
        help="validate a data-only submission JSON and exit without running corpora; repeatable",
    )
    parser.add_argument("--schema", action="store_true", help="print submission schema path and exit")
    args = parser.parse_args(argv)

    if args.schema:
        print(ALGORITHM_SCHEMA)
        return 0
    try:
        if args.check_submission:
            proposals = check_submission(args.check_submission)
            print(
                json.dumps(
                    {
                        "schema": ALGORITHM_SCHEMA,
                        "valid": True,
                        "proposals": proposals,
                    },
                    indent=2,
                    allow_nan=False,
                )
            )
            return 0
        submissions = [load_submission(path) for path in args.submission]
        algorithms = [item for item in args.algorithms.split(",") if item]
        corpora = [item for item in args.corpora.split(",") if item]
        receipt = run_arena(
            profile=args.profile,
            corpora=corpora,
            algorithms=algorithms or None,
            submissions=submissions,
            k=args.k,
            seed=args.seed,
            include_timings=not args.no_timings,
            trials=args.trials,
            task_key=args.task_key,
            command="python -m experiments.algo_arena "
            + shlex.join(sys.argv[1:] if argv is None else argv),
        )
    except (ManifestError, ValueError, RuntimeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(receipt, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if args.report:
        write_report(receipt, args.report)
    ok = sum(1 for row in receipt["results"] if row["status"] == "ok")
    failed = len(receipt["results"]) - ok
    print(
        f"arena: {ok} ok, {failed} error across {len(receipt['corpora'])} corpora; "
        f"wrote {output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
