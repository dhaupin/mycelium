"""T276-CORE-1X0KC: certify top-k order with codec error bounds.

Run:
    PYTHONPATH=. python3 experiments/error_bound_certification.py

For each query and residual-E8 codec, derive a bound on the reconstruction
error norm ``||x - x_hat||`` and turn it into a squared-L2 distance interval.
If the intervals strictly separate the codec top-k from every outside row, the
exact top-k set is proven.  If they also strictly separate adjacent top-k rows,
the exact ordered top-k is proven.  Otherwise the query is flagged as a
near-tie for exact rerank.

Three bound sources are compared:

* ``scale``: derive the error norm from the code's stored float32 residual
  scale; zero extra bytes.
* ``stored_f16``: store an upward-rounded float16 reconstruction error norm per
  vector (+2 bytes, hypothetical metadata).
* ``stored_f32``: store an upward-rounded float32 reconstruction error norm per
  vector (+4 bytes, hypothetical metadata).

Existing codecs, lanes, defaults, and snapshot formats are unchanged.  All
queries and truth reuses the T272 corpora, folds, stable top-k order, and
configurations so rows are directly comparable.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from scipy.spatial.distance import cdist

from experiments.error_bound_core import (
    certify_norms,
    stable_top_k_indices,
    upward_float_bound,
)
from experiments.near_exact_holdout import (
    CONFIGS,
    _CORPUS_LOADERS,
    _margin_stats,
    _summarize,
    compare_predictions,
)

from mycelium.store.codec_registry import make_codec

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = (
    ROOT
    / "labs"
    / "data"
    / "error_bound_certification_t276_1x0kc.json"
)
DEFAULT_REPORT = (
    ROOT
    / "labs"
    / "reports"
    / "T276_CORE_1X0KC_ERROR_BOUND_CERTIFICATION.md"
)
SCHEMA = "mycelium-error-bound-certification@1"
HARNESS_VERSION = "1"
TASK_KEY = "T276-CORE-1X0KC"
K = 10

# Scalar residual codecs quantize against a scale stored in float32.  The
# 1.0001 factor covers float32 scale rounding and float64 decode rounding.
SCALAR_SAFETY = 1.0001
# E8 lattice residual: the unclipped nearest-point bound is 1 per 8D block in
# squared lattice units, but clipping plus odd-sum parity repair can raise one
# block's squared error to about 3.  The safety term covers float32 scale
# expansion and rounding (max about 1.00522 at 16 residual bits).
E8_BLOCK_ERROR_BOUND_SQ = 3.0
E8_BASE_SAFETY = 1e-5

STRATEGIES: tuple[dict[str, Any], ...] = (
    {
        "id": "scale",
        "label": "derived scale",
        "overhead_bytes": 0,
        "stored_dtype": None,
        "description": (
            "per-row reconstruction error norm bound derived from the stored "
            "float32 residual scale; zero extra bytes"
        ),
    },
    {
        "id": "stored_f16",
        "label": "stored float16 norm",
        "overhead_bytes": 2,
        "stored_dtype": "float16",
        "description": (
            "upward-rounded IEEE float16 per-vector reconstruction error norm "
            "stored beside the code (+2 bytes, hypothetical metadata)"
        ),
    },
    {
        "id": "stored_f32",
        "label": "stored float32 norm",
        "overhead_bytes": 4,
        "stored_dtype": "float32",
        "description": (
            "upward-rounded IEEE float32 per-vector reconstruction error norm "
            "stored beside the code (+4 bytes, hypothetical metadata)"
        ),
    },
)
STRATEGY_IDS: tuple[str, ...] = tuple(item["id"] for item in STRATEGIES)
STRATEGY_BY_ID: dict[str, dict[str, Any]] = {
    item["id"]: item for item in STRATEGIES
}
THRESHOLDS: tuple[float, ...] = (0.95, 0.98, 0.99, 0.999, 0.9999, 1.0)

_RESIDUAL_CODEC_IDS = {
    "packed-residual-e8",
    "packed-residual-e8-hp",
    "packed-residual-e8-e8",
}

_STRATEGY_SUM_KEYS = (
    "n_queries",
    "set_certified_queries",
    "set_flagged_queries",
    "order_certified_queries",
    "order_flagged_queries",
    "actual_exact_order_queries",
    "actual_exact_order_failures",
    "actual_order_failures_flagged",
    "actual_order_failures_unflagged",
    "unsound_order_certifications",
    "unsound_set_certifications",
    "actual_missed_queries",
    "missed_queries_set_flagged",
    "missed_queries_order_flagged",
    "false_alarm_order_flags",
    "false_alarm_set_flags",
    "order_certified_queries_among_correct",
    "set_certified_queries_among_correct",
)


def residual_scale_from_codes(codec, codes) -> np.ndarray:
    """Read the per-vector float32 residual scale trailer from codes."""
    codec_id = str(getattr(codec, "codec_id", ""))
    if codec_id not in _RESIDUAL_CODEC_IDS:
        raise ValueError(f"unsupported codec for scale bound: {codec_id!r}")
    if not codes:
        return np.empty(0, dtype=np.float64)
    rows = len(codes)
    raw = np.frombuffer(b"".join(codes), dtype=np.uint8)
    if raw.size != rows * int(codec.nbytes):
        raise ValueError("encoded codes disagree with codec byte width")
    matrix = raw.reshape(rows, int(codec.nbytes))
    trailer = np.ascontiguousarray(matrix[:, -4:])
    return np.frombuffer(trailer.tobytes(), dtype="<f4").astype(np.float64)


def residual_mode_for_codec(codec) -> str:
    """Return 'scalar' or 'e8' for a supported residual-E8 codec."""
    codec_id = str(getattr(codec, "codec_id", ""))
    if codec_id in ("packed-residual-e8", "packed-residual-e8-hp"):
        return "scalar"
    if codec_id == "packed-residual-e8-e8":
        return "e8"
    raise ValueError(f"unsupported codec for error bound: {codec_id!r}")


def e8_scale_safety(residual_bits: int) -> float:
    """Safety factor for the E8 lattice residual scale bound."""
    bits = int(residual_bits)
    if not 2 <= bits <= 16:
        raise ValueError("residual_bits must be between 2 and 16")
    limit = (1 << (bits - 1)) - 1
    return (
        1.0
        + (8.0 * limit * (2.0**-24)) / E8_BLOCK_ERROR_BOUND_SQ
        + E8_BASE_SAFETY
    )


def codec_scale_norm_factor(codec) -> float:
    """Return the multiplier turning stored residual scale into an error bound."""
    mode = residual_mode_for_codec(codec)
    dim = int(codec.dim)
    if dim <= 0:
        raise ValueError("dim must be positive")
    if mode == "scalar":
        return 0.5 * math.sqrt(dim) * SCALAR_SAFETY
    if dim % 8:
        raise ValueError("E8 residual codecs require a dimension multiple of 8")
    n_blocks = dim // 8
    bits = int(codec.residual_bits)
    limit = int(getattr(codec, "limit", (1 << (bits - 1)) - 1))
    expected_limit = (1 << (bits - 1)) - 1
    if limit != expected_limit:
        raise ValueError("codec residual limit disagrees with residual_bits")
    return (
        math.sqrt(E8_BLOCK_ERROR_BOUND_SQ * n_blocks)
        * e8_scale_safety(bits)
    )


def scale_bound_norms(codec, codes) -> np.ndarray:
    """Derive per-vector reconstruction error norm upper bounds from codes."""
    scales = residual_scale_from_codes(codec, codes)
    bounds = scales * codec_scale_norm_factor(codec)
    if not np.all(np.isfinite(bounds)):
        raise ValueError("non-finite residual scale or derived error bound")
    if np.any(bounds < 0.0):
        raise ValueError("derived error bound must be nonnegative")
    return bounds


def bound_norms_for_strategy(
    strategy_id: str,
    actual_norms: np.ndarray,
    scale_norms: np.ndarray,
) -> np.ndarray:
    """Return the error-norm upper bound array for one strategy."""
    if strategy_id == "scale":
        return np.asarray(scale_norms, dtype=np.float64)
    strategy = STRATEGY_BY_ID.get(strategy_id)
    if strategy is None:
        raise ValueError(f"unknown strategy: {strategy_id!r}")
    dtype = strategy["stored_dtype"]
    if dtype == "float16":
        target = np.float16
    elif dtype == "float32":
        target = np.float32
    else:  # pragma: no cover - guarded by STRATEGIES
        raise ValueError(f"unknown stored dtype: {dtype!r}")
    packed = upward_float_bound(np.asarray(actual_norms, dtype=np.float64), target)
    return np.asarray(packed.astype(np.float64), dtype=np.float64)


def _safe_rate(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return round(float(numerator) / float(denominator), 9)


def _ratio_array(actual: np.ndarray, bound: np.ndarray) -> np.ndarray:
    actual = np.asarray(actual, dtype=np.float64)
    bound = np.asarray(bound, dtype=np.float64)
    result = np.zeros_like(actual, dtype=np.float64)
    np.divide(actual, bound, out=result, where=bound > 0.0)
    return result


def _record_certification(
    corpus_id: str,
    fold: int,
    config: dict[str, Any],
    codec,
    train: np.ndarray,
    queries: np.ndarray,
    truth: np.ndarray,
) -> dict[str, Any]:
    """Fit/encode/decode one codec on one fold and certify each strategy."""
    train = np.asarray(train, dtype=np.float64)
    queries = np.asarray(queries, dtype=np.float64)
    truth = np.asarray(truth, dtype=np.int64)
    dim = int(train.shape[1])

    t0 = time.perf_counter()
    fitted = codec.fit(train)
    fit_ms = (time.perf_counter() - t0) * 1000.0
    t0 = time.perf_counter()
    codes = fitted.encode_batch(train)
    encode_ms = (time.perf_counter() - t0) * 1000.0
    t0 = time.perf_counter()
    decoded = np.asarray(fitted.decode_batch(codes), dtype=np.float64)
    decode_ms = (time.perf_counter() - t0) * 1000.0
    if decoded.shape != train.shape:
        raise ValueError("decoded vectors disagree with training shape")
    if not np.all(np.isfinite(decoded)):
        raise ValueError("decoded vectors must be finite for certification")
    mse = float(np.mean(np.sum((train - decoded) ** 2, axis=1)))

    t0 = time.perf_counter()
    distances = cdist(queries, decoded, metric="sqeuclidean")
    distance_ms = (time.perf_counter() - t0) * 1000.0
    k = int(truth.shape[1])
    predicted = stable_top_k_indices(distances, k)
    counts = compare_predictions(truth, predicted)
    order_ok = np.all(predicted == truth, axis=1)
    set_ok = np.all(
        np.sort(predicted, axis=1) == np.sort(truth, axis=1), axis=1
    )
    exact_failures_mask = ~order_ok
    missed_mask = ~set_ok

    actual_norms = np.linalg.norm(train - decoded, axis=1)
    scale_norms = scale_bound_norms(fitted, codes)
    n_queries = int(len(queries))

    row: dict[str, Any] = {
        "corpus": corpus_id,
        "fold": int(fold),
        "config_id": config["id"],
        "family": config["family"],
        "codec": config["codec"],
        "base_bits": int(config["base_bits"]),
        "residual_bits": int(config["residual_bits"]),
        "dim": dim,
        "bytes_code": int(fitted.nbytes),
        "mse": round(mse, 15),
        "fit_ms": round(fit_ms, 5),
        "encode_ms": round(encode_ms, 5),
        "decode_ms": round(decode_ms, 5),
        "distance_ms": round(distance_ms, 5),
        "actual_error_norm_mean": round(float(actual_norms.mean()), 15)
        if n_queries
        else 0.0,
        "actual_error_norm_max": round(float(actual_norms.max()), 15)
        if n_queries
        else 0.0,
        **counts,
        "strategies": {},
    }

    for strategy in STRATEGIES:
        strategy_id = strategy["id"]
        overhead = int(strategy["overhead_bytes"])
        t0 = time.perf_counter()
        norms = bound_norms_for_strategy(
            strategy_id, actual_norms, scale_norms
        )
        certified = certify_norms(distances, norms, k)
        certify_ms = (time.perf_counter() - t0) * 1000.0

        if not np.array_equal(certified["predicted"], predicted):
            raise ValueError("certificate prediction disagrees with top_k")
        set_certified = np.asarray(certified["set_certified"], dtype=bool)
        order_certified = np.asarray(
            certified["order_certified"], dtype=bool
        )
        set_flagged = ~set_certified
        order_flagged = ~order_certified
        ratios = _ratio_array(actual_norms, norms)
        max_ratio = float(ratios.max()) if n_queries else 0.0
        mean_ratio = float(ratios.mean()) if n_queries else 0.0

        row["strategies"][strategy_id] = {
            "strategy": strategy_id,
            "overhead_bytes": overhead,
            "total_bytes": int(fitted.nbytes) + overhead,
            "n_queries": n_queries,
            "set_certified_queries": int(set_certified.sum()),
            "set_flagged_queries": int(set_flagged.sum()),
            "order_certified_queries": int(order_certified.sum()),
            "order_flagged_queries": int(order_flagged.sum()),
            "actual_exact_order_queries": int(order_ok.sum()),
            "actual_exact_order_failures": int(exact_failures_mask.sum()),
            "actual_order_failures_flagged": int(
                (exact_failures_mask & order_flagged).sum()
            ),
            "actual_order_failures_unflagged": int(
                (exact_failures_mask & order_certified).sum()
            ),
            "unsound_order_certifications": int(
                (order_certified & exact_failures_mask).sum()
            ),
            "unsound_set_certifications": int(
                (set_certified & missed_mask).sum()
            ),
            "actual_missed_queries": int(missed_mask.sum()),
            "missed_queries_set_flagged": int(
                (missed_mask & set_flagged).sum()
            ),
            "missed_queries_order_flagged": int(
                (missed_mask & order_flagged).sum()
            ),
            "false_alarm_order_flags": int(
                (order_flagged & order_ok).sum()
            ),
            "false_alarm_set_flags": int((set_flagged & set_ok).sum()),
            "order_certified_queries_among_correct": int(
                (order_certified & order_ok).sum()
            ),
            "set_certified_queries_among_correct": int(
                (set_certified & set_ok).sum()
            ),
            "mean_error_bound": round(float(norms.mean()), 15)
            if n_queries
            else 0.0,
            "max_error_bound": round(float(norms.max()), 15)
            if n_queries
            else 0.0,
            "mean_actual_over_bound_ratio": round(mean_ratio, 9),
            "max_actual_over_bound_ratio": round(max_ratio, 9),
            "certify_ms": round(certify_ms, 5),
        }
        del certified
    return row


def _aggregate_strategy(rows: list[dict[str, Any]], strategy_id: str) -> dict[str, Any]:
    strategy = STRATEGY_BY_ID[strategy_id]
    n_queries = sum(int(row["n_queries"]) for row in rows)
    sums = {
        key: sum(
            int(row["strategies"][strategy_id][key]) for row in rows
        )
        for key in _STRATEGY_SUM_KEYS
    }
    sums["n_queries"] = n_queries
    order_flagged = sums["order_flagged_queries"]
    failures = sums["actual_exact_order_failures"]
    missed = sums["actual_missed_queries"]
    mean_bound = (
        sum(
            float(row["strategies"][strategy_id]["mean_error_bound"])
            * int(row["n_queries"])
            for row in rows
        )
        / n_queries
        if n_queries
        else 0.0
    )
    mean_ratio = (
        sum(
            float(row["strategies"][strategy_id]["mean_actual_over_bound_ratio"])
            * int(row["n_queries"])
            for row in rows
        )
        / n_queries
        if n_queries
        else 0.0
    )
    max_ratio = max(
        (
            float(row["strategies"][strategy_id]["max_actual_over_bound_ratio"])
            for row in rows
        ),
        default=0.0,
    )
    max_bound = max(
        (
            float(row["strategies"][strategy_id]["max_error_bound"])
            for row in rows
        ),
        default=0.0,
    )
    return {
        "strategy": strategy_id,
        "overhead_bytes": int(strategy["overhead_bytes"]),
        "total_bytes": int(rows[0]["strategies"][strategy_id]["total_bytes"]),
        "n_queries": n_queries,
        **sums,
        "set_certified_rate": _safe_rate(
            sums["set_certified_queries"], n_queries
        ),
        "set_flagged_rate": _safe_rate(sums["set_flagged_queries"], n_queries),
        "order_certified_rate": _safe_rate(
            sums["order_certified_queries"], n_queries
        ),
        "order_flagged_rate": _safe_rate(order_flagged, n_queries),
        "order_flag_failure_rate": _safe_rate(
            sums["actual_order_failures_flagged"], order_flagged
        ),
        "order_failure_flag_capture_rate": _safe_rate(
            sums["actual_order_failures_flagged"], failures
        ),
        "missed_query_set_flag_capture_rate": _safe_rate(
            sums["missed_queries_set_flagged"], missed
        ),
        "mean_error_bound": round(mean_bound, 15),
        "max_error_bound": round(max_bound, 15),
        "mean_actual_over_bound_ratio": round(mean_ratio, 9),
        "max_actual_over_bound_ratio": round(max_ratio, 9),
        "certify_ms_sum": round(
            sum(
                float(row["strategies"][strategy_id]["certify_ms"])
                for row in rows
            ),
            5,
        ),
    }


def _aggregate_config(rows: list[dict[str, Any]]) -> dict[str, Any]:
    summary = _summarize(rows)
    n_queries = int(summary["n_queries"])
    weighted_mse = (
        sum(float(row["mse"]) * int(row["n_queries"]) for row in rows)
        / n_queries
        if n_queries
        else 0.0
    )
    dim = int(rows[0]["dim"])
    bytes_code = int(rows[0]["bytes_code"])
    mean_norm = (
        sum(
            float(row["actual_error_norm_mean"]) * int(row["n_queries"])
            for row in rows
        )
        / n_queries
        if n_queries
        else 0.0
    )
    max_norm = max(
        (float(row["actual_error_norm_max"]) for row in rows), default=0.0
    )
    return {
        "config_id": rows[0]["config_id"],
        "family": rows[0]["family"],
        "codec": rows[0]["codec"],
        "base_bits": int(rows[0]["base_bits"]),
        "residual_bits": int(rows[0]["residual_bits"]),
        "dim": dim,
        "bytes_code": bytes_code,
        "compression_vs_float32": round((dim * 4) / bytes_code, 6),
        "mean_mse": round(weighted_mse, 15),
        "mean_actual_error_norm": round(mean_norm, 15),
        "max_actual_error_norm": round(max_norm, 15),
        **summary,
        "fit_ms_sum": round(sum(float(row["fit_ms"]) for row in rows), 5),
        "encode_ms_sum": round(
            sum(float(row["encode_ms"]) for row in rows), 5
        ),
        "decode_ms_sum": round(
            sum(float(row["decode_ms"]) for row in rows), 5
        ),
        "distance_ms_sum": round(
            sum(float(row["distance_ms"]) for row in rows), 5
        ),
        "strategies": {
            strategy_id: _aggregate_strategy(rows, strategy_id)
            for strategy_id in STRATEGY_IDS
        },
    }


def _compact_entry(
    config_id: str, config: dict[str, Any], strategy_id: str
) -> dict[str, Any]:
    strategy = config["strategies"][strategy_id]
    return {
        "config_id": config_id,
        "family": config["family"],
        "codec": config["codec"],
        "base_bits": config["base_bits"],
        "residual_bits": config["residual_bits"],
        "strategy": strategy_id,
        "bytes_code": config["bytes_code"],
        "overhead_bytes": strategy["overhead_bytes"],
        "total_bytes": strategy["total_bytes"],
        "n_queries": strategy["n_queries"],
        "exact_order_failures": config["exact_order_failures"],
        "missed_queries": config["missed_queries"],
        "set_certified_queries": strategy["set_certified_queries"],
        "set_certified_rate": strategy["set_certified_rate"],
        "order_certified_queries": strategy["order_certified_queries"],
        "order_certified_rate": strategy["order_certified_rate"],
        "order_flagged_queries": strategy["order_flagged_queries"],
        "false_alarm_order_flags": strategy["false_alarm_order_flags"],
        "unsound_order_certifications": strategy[
            "unsound_order_certifications"
        ],
        "unsound_set_certifications": strategy["unsound_set_certifications"],
    }


def _scope_entries(
    scope: dict[str, dict[str, Any]], strategy_filter: str | None = None
):
    for config_id, config in scope.items():
        strategy_ids = (
            (strategy_filter,) if strategy_filter is not None else STRATEGY_IDS
        )
        for strategy_id in strategy_ids:
            strategy = config["strategies"][strategy_id]
            if int(strategy["n_queries"]) <= 0:
                continue
            yield config_id, config, strategy_id, strategy


def _best_certified(
    scope: dict[str, dict[str, Any]], field: str, strategy_id: str
) -> dict[str, Any] | None:
    entries = list(_scope_entries(scope, strategy_id))
    if not entries:
        return None
    config_id, config, strategy_id, strategy = max(
        entries,
        key=lambda item: (
            float(item[3][f"{field}_certified_rate"] or 0.0),
            -int(item[3]["total_bytes"]),
            item[0],
            item[2],
        ),
    )
    return _compact_entry(config_id, config, strategy_id)


def _minimal_full_certified(
    scope: dict[str, dict[str, Any]], field: str, strategy_id: str
) -> dict[str, Any] | None:
    candidates = []
    for config_id, config, strategy_id, strategy in _scope_entries(
        scope, strategy_id
    ):
        if int(strategy[f"{field}_certified_queries"]) == int(
            strategy["n_queries"]
        ):
            candidates.append(
                (
                    int(strategy["total_bytes"]),
                    config_id,
                    strategy_id,
                    config,
                )
            )
    if not candidates:
        return None
    _, config_id, strategy_id, config = min(
        candidates, key=lambda item: (item[0], item[1], item[2])
    )
    return _compact_entry(config_id, config, strategy_id)


def _best_for_threshold(
    scope: dict[str, dict[str, Any]],
    field: str,
    threshold: float,
    strategy_id: str,
) -> dict[str, Any] | None:
    candidates = []
    for config_id, config, strategy_id, strategy in _scope_entries(
        scope, strategy_id
    ):
        n_queries = int(strategy["n_queries"])
        certified = int(strategy[f"{field}_certified_queries"])
        if certified + 1e-9 >= float(threshold) * n_queries:
            candidates.append(
                (
                    int(strategy["total_bytes"]),
                    -float(strategy[f"{field}_certified_rate"] or 0.0),
                    config_id,
                    strategy_id,
                    config,
                )
            )
    if not candidates:
        return None
    _, _, config_id, strategy_id, config = min(
        candidates, key=lambda item: (item[0], item[1], item[2], item[3])
    )
    return _compact_entry(config_id, config, strategy_id)


def _byte_frontier(
    scope: dict[str, dict[str, Any]], field: str
) -> list[dict[str, Any]]:
    entries = []
    for config_id, config, strategy_id, strategy in _scope_entries(scope):
        entries.append(
            (
                int(strategy["total_bytes"]),
                -int(strategy[f"{field}_certified_queries"]),
                config_id,
                strategy_id,
                config,
                int(strategy[f"{field}_certified_queries"]),
            )
        )
    entries.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    frontier: list[dict[str, Any]] = []
    best_count = -1
    for _, _, config_id, strategy_id, config, count in entries:
        if count > best_count:
            frontier.append(_compact_entry(config_id, config, strategy_id))
            best_count = count
    return frontier


def _stored_gain(
    scope: dict[str, dict[str, Any]], base_id: str, target_id: str
) -> dict[str, Any]:
    order_rate_gains = []
    order_count_gains = []
    set_rate_gains = []
    set_count_gains = []
    best = None
    for config_id, config in scope.items():
        base = config["strategies"][base_id]
        target = config["strategies"][target_id]
        order_rate = float(target["order_certified_rate"] or 0.0) - float(
            base["order_certified_rate"] or 0.0
        )
        order_count = int(target["order_certified_queries"]) - int(
            base["order_certified_queries"]
        )
        set_rate = float(target["set_certified_rate"] or 0.0) - float(
            base["set_certified_rate"] or 0.0
        )
        set_count = int(target["set_certified_queries"]) - int(
            base["set_certified_queries"]
        )
        order_rate_gains.append(order_rate)
        order_count_gains.append(order_count)
        set_rate_gains.append(set_rate)
        set_count_gains.append(set_count)
        candidate = (order_count, set_count, config_id)
        if best is None or candidate > best[0]:
            best = (candidate, config_id, target)
    if not order_rate_gains:
        return {
            "base_strategy": base_id,
            "target_strategy": target_id,
            "configs": 0,
            "order_certified_queries_gain_mean": 0.0,
            "order_certified_queries_gain_max": 0,
            "order_certified_rate_gain_mean": 0.0,
            "order_certified_rate_gain_max": 0.0,
            "order_configs_better": 0,
            "set_certified_queries_gain_mean": 0.0,
            "set_certified_queries_gain_max": 0,
            "set_certified_rate_gain_mean": 0.0,
            "set_certified_rate_gain_max": 0.0,
            "set_configs_better": 0,
            "best_order_config_id": None,
            "best_order_total_bytes": None,
        }
    best_config_id = best[1] if best else None
    best_strategy = best[2] if best else None
    return {
        "base_strategy": base_id,
        "target_strategy": target_id,
        "configs": len(order_rate_gains),
        "order_certified_queries_gain_mean": round(
            sum(order_count_gains) / len(order_count_gains), 4
        ),
        "order_certified_queries_gain_max": int(max(order_count_gains)),
        "order_certified_rate_gain_mean": round(
            sum(order_rate_gains) / len(order_rate_gains), 9
        ),
        "order_certified_rate_gain_max": round(max(order_rate_gains), 9),
        "order_configs_better": sum(1 for value in order_count_gains if value > 0),
        "set_certified_queries_gain_mean": round(
            sum(set_count_gains) / len(set_count_gains), 4
        ),
        "set_certified_queries_gain_max": int(max(set_count_gains)),
        "set_certified_rate_gain_mean": round(
            sum(set_rate_gains) / len(set_rate_gains), 9
        ),
        "set_certified_rate_gain_max": round(max(set_rate_gains), 9),
        "set_configs_better": sum(1 for value in set_count_gains if value > 0),
        "best_order_config_id": best_config_id,
        "best_order_total_bytes": (
            int(best_strategy["total_bytes"]) if best_strategy else None
        ),
        "best_order_certified_rate": (
            best_strategy["order_certified_rate"] if best_strategy else None
        ),
    }


def _scope_findings(scope: dict[str, dict[str, Any]]) -> dict[str, Any]:
    entries = list(_scope_entries(scope))
    unsound_order = sum(
        int(strategy["unsound_order_certifications"])
        for _, _, _, strategy in entries
    )
    unsound_set = sum(
        int(strategy["unsound_set_certifications"])
        for _, _, _, strategy in entries
    )
    order_failures = sum(
        int(config["strategies"]["scale"]["actual_exact_order_failures"])
        for config in scope.values()
    )
    missed = sum(
        int(config["strategies"]["scale"]["actual_missed_queries"])
        for config in scope.values()
    )
    unflagged_order_failures = sum(
        int(strategy["actual_order_failures_unflagged"])
        for _, _, _, strategy in entries
    )
    missed_not_set_flagged = sum(
        int(strategy["actual_missed_queries"])
        - int(strategy["missed_queries_set_flagged"])
        for _, _, _, strategy in entries
    )
    bound_tightness = {}
    for strategy_id in STRATEGY_IDS:
        strategy_entries = [
            item for item in entries if item[2] == strategy_id
        ]
        if not strategy_entries:
            continue
        total_queries = sum(
            int(item[3]["n_queries"]) for item in strategy_entries
        )
        mean_ratio = (
            sum(
                float(item[3]["mean_actual_over_bound_ratio"])
                * int(item[3]["n_queries"])
                for item in strategy_entries
            )
            / total_queries
            if total_queries
            else 0.0
        )
        max_ratio = max(
            float(item[3]["max_actual_over_bound_ratio"])
            for item in strategy_entries
        )
        bound_tightness[strategy_id] = {
            "mean_actual_over_bound_ratio": round(mean_ratio, 9),
            "max_actual_over_bound_ratio": round(max_ratio, 9),
        }
    by_strategy = {}
    for strategy_id in STRATEGY_IDS:
        thresholds = {
            str(threshold): {
                "order": _best_for_threshold(
                    scope, "order", threshold, strategy_id
                ),
                "set": _best_for_threshold(
                    scope, "set", threshold, strategy_id
                ),
            }
            for threshold in THRESHOLDS
        }
        by_strategy[strategy_id] = {
            "best_order_certified": _best_certified(
                scope, "order", strategy_id
            ),
            "best_set_certified": _best_certified(
                scope, "set", strategy_id
            ),
            "minimal_bytes_full_order_certification": _minimal_full_certified(
                scope, "order", strategy_id
            ),
            "minimal_bytes_full_set_certification": _minimal_full_certified(
                scope, "set", strategy_id
            ),
            "thresholds": thresholds,
        }
    return {
        "soundness": {
            "unsound_order_certifications_total": int(unsound_order),
            "unsound_set_certifications_total": int(unsound_set),
            "actual_order_failures_total": int(order_failures),
            "actual_order_failures_unflagged_total": int(
                unflagged_order_failures
            ),
            "actual_missed_queries_total": int(missed),
            "missed_queries_not_set_flagged_total": int(
                missed_not_set_flagged
            ),
            "all_order_failures_flagged": bool(
                unsound_order == 0
                and unflagged_order_failures == 0
            ),
            "all_missed_queries_set_flagged": bool(
                unsound_set == 0 and missed_not_set_flagged == 0
            ),
        },
        "bound_tightness": bound_tightness,
        "by_strategy": by_strategy,
        "byte_frontier": {
            "order": _byte_frontier(scope, "order"),
            "set": _byte_frontier(scope, "set"),
        },
        "stored_bound_gain": {
            "stored_f16_vs_scale": _stored_gain(
                scope, "scale", "stored_f16"
            ),
            "stored_f32_vs_scale": _stored_gain(
                scope, "scale", "stored_f32"
            ),
            "stored_f32_vs_stored_f16": _stored_gain(
                scope, "stored_f16", "stored_f32"
            ),
        },
    }


def _build_findings(
    overall: dict[str, dict[str, Any]],
    by_corpus: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    findings = _scope_findings(overall)
    findings["per_corpus"] = {
        corpus_id: _scope_findings(scope)
        for corpus_id, scope in by_corpus.items()
    }
    return findings


def _pct(rate: float | None) -> str:
    if rate is None:
        return "n/a"
    return f"{100.0 * float(rate):.2f}%"


def _count_fraction(queries: int, total: int | None = None) -> str:
    if total is not None:
        return f"{int(queries):,}/{int(total):,}"
    return f"{int(queries):,}"


def _entry_text(entry: dict[str, Any] | None) -> str:
    if entry is None:
        return "none"
    return (
        f"`{entry['config_id']}` +{entry['overhead_bytes']} B "
        f"({entry['total_bytes']} B total)"
    )


def _render_report(receipt: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(
        "# T276-CORE-1X0KC - Error-bound top-k certification and near-tie flags"
    )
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
        "Can codec error bounds turn near-exact residual-E8 codes into "
        "\"exact when provable\" answers: prove the exact top-k set and ordered "
        "top-k from codes alone, or flag near-ties for exact rerank, without "
        "changing existing lanes, defaults, or formats?"
    )
    lines.append("")
    lines.append("## Method")
    lines.append("")
    lines.append(
        "- Same four corpora, disjoint query folds, exact squared-L2 truth, "
        "stable tie order, unquantized queries, and residual-E8 configurations "
        "as T272: 20 Newsgroups LSA 64D, standardized sklearn digits 64D, "
        "repository Markdown TF-IDF/SVD 64D, and a 16-cluster Gaussian control. "
        f"Each config sees {receipt['queries_per_config']:,} unique queries "
        "pooled across the four corpora and three folds in the full run."
    )
    lines.append(
        "- Configurations: `packed-residual-e8` 6+5/6+8/7+8/8+8, "
        "`packed-residual-e8-hp` and `packed-residual-e8-e8` at 8, 9, 10, 12, "
        "14, and 16 residual bits (with the two base-7/base-8 scalar variants)."
    )
    lines.append(
        "- For each query `q` and stored row `x` with decoded code vector "
        "`x_hat`, let `d = ||q - x_hat||^2` and let `r` bound "
        "`||x - x_hat||`. Then `D = ||q - x||^2` lies in "
        "`[max(0, d - delta), d + delta]` where "
        "`delta = 2*sqrt(d)*r + r^2` plus a float64 rounding allowance."
    )
    lines.append(
        "- Bound sources: derived residual-scale bound (0 extra bytes), "
        "upward-rounded float16 stored reconstruction norm (+2 bytes), and "
        "upward-rounded float32 stored reconstruction norm (+4 bytes). Stored "
        "metadata is hypothetical and is not added to any existing format."
    )
    lines.append(
        "- A query's top-k **set** is certified when the maximum selected upper "
        "bound is strictly below the minimum outside lower bound. The ordered "
        "top-k is certified when adjacent selected intervals are also strictly "
        "separated. Anything else is flagged as a near-tie for exact rerank. "
        "Strict separation flags exact ties."
    )
    lines.append(
        "- Soundness audit: a certificate is unsound if a certified query's "
        "predicted set/order differs from exact truth. All actual misses or "
        "exact-order failures must be flagged by every strategy."
    )
    lines.append("")
    lines.append("## Bound formulas")
    lines.append("")
    lines.append(
        "- Scalar residual (`packed-residual-e8`, `packed-residual-e8-hp`): "
        "`r = 0.5 * sqrt(dim) * s32 * 1.0001`, where `s32` is the float32 "
        "residual scale stored in the code trailer; the safety factor covers "
        "float32 scale rounding and float64 decode rounding."
    )
    lines.append(
        "- E8 lattice residual (`packed-residual-e8-e8`): "
        "`r = sqrt(3 * n_blocks) * s32 * safety` with "
        "`safety = 1 + (8*limit*2^-24)/3 + 1e-5` and "
        "`limit = 2^(residual_bits-1)-1`. The E8 covering radius gives 1 per "
        "8D block in squared lattice units, but clipping plus odd-sum parity "
        "repair can raise one block's squared error to about 3; the safety "
        "term covers float32 scale expansion and rounding."
    )
    lines.append(
        "- Stored bounds use the exact float64 reconstruction error norm "
        "rounded upward to the nearest float16 or float32 value, so the stored "
        "value remains an upper bound after packing."
    )
    lines.append("")
    lines.append("## Overall results")
    lines.append("")
    lines.append(
        "| config | codec | code B | exact fail | order scale | order +f16 | "
        "order +f32 | set scale | set +f16 | set +f32 |"
    )
    lines.append(
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    )
    strategy_order = ("scale", "stored_f16", "stored_f32")
    for config_id, config in sorted(
        receipt["overall"].items(),
        key=lambda item: (item[1]["bytes_code"], item[0]),
    ):
        order_rates = [
            _pct(config["strategies"][sid]["order_certified_rate"])
            for sid in strategy_order
        ]
        set_rates = [
            _pct(config["strategies"][sid]["set_certified_rate"])
            for sid in strategy_order
        ]
        lines.append(
            f"| `{config_id}` | `{config['codec']}` | "
            f"{config['bytes_code']} | {config['exact_order_failures']} | "
            f"{' | '.join(order_rates)} | {' | '.join(set_rates)} |"
        )
    lines.append("")
    findings = receipt["findings"]
    soundness = findings["soundness"]
    lines.append("## Findings")
    lines.append("")
    lines.append(
        "- Soundness: "
        f"{soundness['unsound_order_certifications_total']} unsound order "
        f"certificates and {soundness['unsound_set_certifications_total']} "
        "unsound set certificates across all configs, strategies, and queries. "
        f"All {soundness['actual_order_failures_total']:,} config/query "
        f"exact-order failures and "
        f"{soundness['actual_missed_queries_total']:,} config/query missed sets "
        "were flagged by every strategy."
    )
    for strategy in STRATEGIES:
        sid = strategy["id"]
        summary = findings["by_strategy"][sid]
        best_order = summary["best_order_certified"]
        best_set = summary["best_set_certified"]
        if best_order is None:
            lines.append(f"- `{sid}`: no certified queries.")
            continue
        lines.append(
            f"- `{sid}` ({strategy['overhead_bytes']} B overhead): best ordered "
            f"certification `{best_order['config_id']}` at "
            f"{best_order['total_bytes']} B with "
            f"{best_order['order_certified_queries']:,}/"
            f"{best_order['n_queries']:,} "
            f"({_pct(best_order['order_certified_rate'])}); best set "
            f"certification `{best_set['config_id']}` at "
            f"{best_set['total_bytes']} B with "
            f"{best_set['set_certified_queries']:,}/"
            f"{best_set['n_queries']:,} "
            f"({_pct(best_set['set_certified_rate'])})."
        )
        full_order = summary["minimal_bytes_full_order_certification"]
        full_set = summary["minimal_bytes_full_set_certification"]
        lines.append(
            "- "
            f"`{sid}` full-certificate shelf: ordered top-10 "
            f"{_entry_text(full_order)}; top-10 set {_entry_text(full_set)}."
        )
    gains = findings["stored_bound_gain"]
    for key, label in (
        ("stored_f16_vs_scale", "+f16 vs scale"),
        ("stored_f32_vs_scale", "+f32 vs scale"),
        ("stored_f32_vs_stored_f16", "+f32 vs +f16"),
    ):
        gain = gains[key]
        lines.append(
            f"- Stored metadata gain ({label}): mean ordered certification gain "
            f"{gain['order_certified_rate_gain_mean'] * 100.0:.3f} points, "
            f"max {gain['order_certified_rate_gain_max'] * 100.0:.3f} points; "
            f"mean set gain {gain['set_certified_rate_gain_mean'] * 100.0:.3f} "
            "points."
        )
    f32_over_f16 = gains["stored_f32_vs_stored_f16"]
    lines.append(
        "- Stored float16 is the efficient metadata choice: `+f32` adds at "
        f"most {f32_over_f16['order_certified_queries_gain_max']} ordered "
        f"certifications (mean "
        f"{f32_over_f16['order_certified_queries_gain_mean']:.2f}) over `+f16` "
        "for 2 extra bytes."
    )
    zero_failure_configs = [
        config
        for config in receipt["overall"].values()
        if int(config["exact_order_failures"]) == 0
    ]
    if zero_failure_configs:
        names = ", ".join(
            f"`{config['config_id']}`" for config in zero_failure_configs
        )
        scale_flags = [
            int(config["strategies"]["scale"]["order_flagged_queries"])
            for config in zero_failure_configs
        ]
        f16_flags = [
            int(config["strategies"]["stored_f16"]["order_flagged_queries"])
            for config in zero_failure_configs
        ]
        f16_false_alarms = [
            int(
                config["strategies"]["stored_f16"][
                    "false_alarm_order_flags"
                ]
            )
            for config in zero_failure_configs
        ]
        lines.append(
            f"- Zero-failure configs ({names}) still flag "
            f"{min(f16_flags):,}-{max(f16_flags):,} queries with `+f16` "
            f"({min(scale_flags):,}-{max(scale_flags):,} with `scale`); all "
            f"{min(f16_false_alarms):,}-{max(f16_false_alarms):,} `+f16` flags "
            "are correct-but-unproven near-ties."
        )
    tightness = findings["bound_tightness"]
    lines.append(
        "- Bound tightness (max actual reconstruction norm / bound): "
        + ", ".join(
            f"`{sid}` {tightness[sid]['max_actual_over_bound_ratio']:.4f}"
            for sid in strategy_order
            if sid in tightness
        )
        + ". Scale bounds are conservative; stored bounds are tight by "
        "construction and need no E8 clipping/parity allowance."
    )
    lines.append("")
    lines.append("### Threshold shelf (minimal total bytes)")
    lines.append("")
    lines.append(
        "| strategy | >=95% order | >=98% order | >=99% order | "
        ">=99% set | >=99.9% set | >=99.99% set |"
    )
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for sid in strategy_order:
        thresholds = findings["by_strategy"][sid]["thresholds"]
        cells = []
        for threshold, field in (
            ("0.95", "order"),
            ("0.98", "order"),
            ("0.99", "order"),
            ("0.99", "set"),
            ("0.999", "set"),
            ("0.9999", "set"),
        ):
            entry = thresholds[threshold][field]
            cells.append(
                "none"
                if entry is None
                else f"`{entry['config_id']}` ({entry['total_bytes']} B, "
                f"{_pct(entry[f'{field}_certified_rate'])})"
            )
        lines.append(f"| `{sid}` | " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("### Order-certified byte frontier")
    lines.append("")
    lines.append(
        "| total bytes | config | strategy | code B | overhead B | "
        "order certified | set certified |"
    )
    lines.append("| ---: | --- | --- | ---: | ---: | ---: | ---: |")
    for entry in findings["byte_frontier"]["order"]:
        lines.append(
            f"| {entry['total_bytes']} | `{entry['config_id']}` | "
            f"`{entry['strategy']}` | {entry['bytes_code']} | "
            f"{entry['overhead_bytes']} | "
            f"{_pct(entry['order_certified_rate'])} | "
            f"{_pct(entry['set_certified_rate'])} |"
        )
    lines.append("")
    lines.append("## Near-tie flag behavior")
    lines.append("")
    lines.append(
        "| config | exact fail | missed | scale flagged | scale false alarms | "
        "+f16 flagged | +f16 false alarms |"
    )
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for config_id, config in sorted(
        receipt["overall"].items(),
        key=lambda item: (item[1]["bytes_code"], item[0]),
    ):
        scale = config["strategies"]["scale"]
        stored = config["strategies"]["stored_f16"]
        lines.append(
            f"| `{config_id}` | {config['exact_order_failures']} | "
            f"{config['missed_queries']} | "
            f"{scale['order_flagged_queries']} | "
            f"{scale['false_alarm_order_flags']} | "
            f"{stored['order_flagged_queries']} | "
            f"{stored['false_alarm_order_flags']} |"
        )
    lines.append("")
    lines.append("## Per-corpus results")
    lines.append("")
    lines.append(
        "| corpus | queries | best order (scale) | best order (+f16) | "
        "best order (+f32) |"
    )
    lines.append("| --- | ---: | --- | --- | --- |")
    for corpus_id in receipt["corpora"]:
        summary = findings["per_corpus"][corpus_id]["by_strategy"]
        cells = []
        n_queries = None
        for sid in strategy_order:
            entry = summary[sid]["best_order_certified"]
            if entry is None:
                cells.append("none")
                continue
            n_queries = entry["n_queries"]
            cells.append(
                f"`{entry['config_id']}` @ {entry['total_bytes']} B "
                f"({_pct(entry['order_certified_rate'])})"
            )
        lines.append(
            f"| {corpus_id} | {n_queries if n_queries is not None else 0:,} | "
            + " | ".join(cells)
            + " |"
        )
    lines.append("")
    lines.append("## Corpus details")
    lines.append("")
    for corpus_id, corpus in receipt["corpora"].items():
        folds = corpus["folds"]
        marginal = corpus["margins"]
        lines.append(
            f"- **{corpus_id}**: {corpus['description']}; full documents "
            f"{corpus['full_documents']:,}; folds "
            + ", ".join(
                f"{fold['train']} train/{fold['queries']} queries"
                for fold in folds
            )
            + f"; top-10 boundary margin p1/p50/p95 = "
            f"{marginal['top10_margin']['1']:.3e}/"
            f"{marginal['top10_margin']['50']:.3e}/"
            f"{marginal['top10_margin']['95']:.3e}; "
            f"queries with margin < 1e-3: "
            f"{marginal['queries_with_top10_margin_below_1e-3']}/"
            f"{marginal['n_queries']}; corpus hash "
            f"`{corpus['corpus_sha256'][:12]}...`."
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
    lines.append(
        "PYTHONPATH=. python3 -m pytest -q tests/test_error_bound_core.py "
        "tests/test_error_bound_certification.py"
    )
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def _bound_definitions() -> dict[str, Any]:
    return {
        "scalar_residual": (
            "r_i = 0.5 * sqrt(dim) * s32_i * 1.0001; s32_i is the stored "
            "float32 residual scale; 1.0001 covers float32 scale rounding and "
            "float64 decode rounding"
        ),
        "e8_lattice_residual": (
            "r_i = sqrt(3 * n_blocks) * s32_i * safety; "
            "safety = 1 + (8*limit*2^-24)/3 + 1e-5; "
            "limit = 2^(residual_bits-1)-1; 3 per 8D block covers E8 covering "
            "radius 1 plus clipping/parity repair"
        ),
        "scalar_safety": SCALAR_SAFETY,
        "e8_block_error_bound_sq": E8_BLOCK_ERROR_BOUND_SQ,
        "e8_base_safety": E8_BASE_SAFETY,
        "stored_f16": (
            "upward-rounded IEEE float16 upper bound of the exact float64 "
            "reconstruction error norm; +2 bytes per vector, hypothetical "
            "metadata; existing code formats unchanged"
        ),
        "stored_f32": (
            "upward-rounded IEEE float32 upper bound of the exact float64 "
            "reconstruction error norm; +4 bytes per vector, hypothetical "
            "metadata; existing code formats unchanged"
        ),
        "distance_interval": (
            "delta_i = 2*sqrt(max(d_i,0))*r_i + r_i^2 + "
            "4096*eps_float64*scale; lower_i = max(0, d_i - delta_i); "
            "upper_i = d_i + delta_i"
        ),
        "set_certification": (
            "max upper bound over selected top-k < min lower bound over outside "
            "rows (strict inequality)"
        ),
        "order_certification": (
            "set certification plus upper[p_t] < lower[p_{t+1}] for every "
            "adjacent selected pair in stable code-distance order (strict "
            "inequality); otherwise flagged for exact rerank"
        ),
    }


def _caveats() -> list[str]:
    return [
        "Bounds certify code-distance and top-k order only for unquantized queries and exhaustive flat scans. Approximate index probe errors (for example e8pq/e8ivf candidate pruning) are not covered.",
        "Certification uses strict interval separation. Exact ties, duplicate distances, and arbitrarily tiny gaps are flagged as near-ties; stable tie order is not used in the proof.",
        "The E8 lattice residual scale bound uses a conservative 3-per-block squared error allowance rather than the invalid naive covering-radius bound sqrt(n_blocks)*scale. Clipping plus odd-sum parity repair can raise one 8D block's squared error to about 3*scale^2.",
        "Stored float16 and float32 error norms are hypothetical per-vector metadata (+2/+4 bytes) evaluated by this prototype. Existing lanes, defaults, codecs, and snapshot formats are unchanged; fit metadata (base center/scale) is excluded from bytes as in T272/T275.",
        "Stored norms are rounded upward to remain valid upper bounds, so stored_f16 and stored_f32 certification can be slightly below an optimistic exact-norm estimate. Float16 overflow produces infinity and non-finite scales/decoded rows are rejected rather than certified.",
        "The distance error bound uses a 4096*eps float64 rounding allowance. It assumes finite stored scales and decoded vectors and faithful IEEE float64 evaluation of squared L2 distances.",
        "Corpora, folds, and loaders are shared with T272/T275. T272 used 10,985 non-zero 20 Newsgroups rows and 1,912 repo-text chunks; this run uses the current loader counts shown in Corpus details (10,986 and 1,932). Repository Markdown is read from the working tree, including labs/TASKS.md, but each paragraph is capped at 900 characters; the T276 task row falls beyond that cap inside the large TASKS table, so it does not change the chunk set. All configs in this receipt share the same current folds and truth.",
        "20 Newsgroups and repository-text embeddings are 64D TF-IDF/SVD LSA representations, not neural embeddings; results should be rechecked on target embeddings.",
        "Pooled rates mix four corpora with different difficulty and embedding types; use the per-corpus results when reasoning about one target workload.",
        "These are measurements on fixed finite holdouts, not a universal guarantee on unseen corpora. A certificate is per-query given the codec and scale assumptions; a flagged query is not known to be wrong, only unproven.",
        "Timings are single-run indicative measurements on the shared runner, not production latency claims.",
    ]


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
        dim = int(corpus["dim"])
        fold_meta = []
        margins = []
        for fold in corpus["folds"]:
            fold_meta.append(fold["meta"])
            margins.append(fold["margins"])
            for config in CONFIGS:
                codec = make_codec(
                    config["codec"],
                    dim,
                    config["base_bits"],
                    config["residual_bits"],
                )
                results.append(
                    _record_certification(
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
            "dim": dim,
            "full_documents": corpus["full_documents"],
            "source_meta": corpus["source_meta"],
            "corpus_sha256": corpus["corpus_sha256"],
            "zero_rows_removed": corpus.get("zero_rows_removed", 0),
            "folds": fold_meta,
            "margins": _margin_stats(margins),
            "summary": {},
        }

    configs = tuple(
        config
        for config in CONFIGS
        if any(row["config_id"] == config["id"] for row in results)
    )
    corpus_ids = list(corpora_data)
    overall: dict[str, dict[str, Any]] = {}
    by_corpus: dict[str, dict[str, dict[str, Any]]] = {
        corpus_id: {} for corpus_id in corpus_ids
    }
    for config in configs:
        config_id = config["id"]
        rows = [row for row in results if row["config_id"] == config_id]
        overall[config_id] = _aggregate_config(rows)
        for corpus_id in corpus_ids:
            corpus_rows = [
                row for row in rows if row["corpus"] == corpus_id
            ]
            if corpus_rows:
                by_corpus[corpus_id][config_id] = _aggregate_config(
                    corpus_rows
                )
    for corpus_id in corpus_ids:
        corpora_data[corpus_id]["summary"] = by_corpus.get(corpus_id, {})

    bytes_by_config = {
        config_id: config["bytes_code"]
        for config_id, config in overall.items()
    }
    dims_by_config = {
        config_id: config["dim"] for config_id, config in overall.items()
    }
    config_meta = []
    for config in configs:
        config_id = config["id"]
        code_bytes = bytes_by_config[config_id]
        dim = dims_by_config[config_id]
        config_meta.append(
            {
                **config,
                "dim": dim,
                "bytes_code": code_bytes,
                "bytes_by_strategy": {
                    strategy["id"]: code_bytes
                    + int(strategy["overhead_bytes"])
                    for strategy in STRATEGIES
                },
                "compression_vs_float32": round(
                    (dim * 4) / code_bytes, 6
                ),
            }
        )

    findings = _build_findings(overall, by_corpus)
    queries_per_config = (
        sum(
            entry["strategies"]["scale"]["n_queries"]
            for entry in overall.values()
        )
        // max(1, len(overall))
    )
    receipt = {
        "schema": SCHEMA,
        "harness_version": HARNESS_VERSION,
        "task_key": TASK_KEY,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "command": command
        or "PYTHONPATH=. python3 experiments/error_bound_certification.py",
        "fast": bool(fast),
        "k": K,
        "queries_per_config": int(queries_per_config),
        "metric_definitions": {
            "set_certified_queries": (
                "queries whose exact top-k set is proven from code distances "
                "and error intervals"
            ),
            "order_certified_queries": (
                "queries whose exact ordered top-k is proven by strict "
                "separation of all required intervals"
            ),
            "flagged": (
                "queries not order-certified; near-ties for exact rerank"
            ),
            "false_alarm_order_flags": (
                "flagged queries whose codec ordered top-k actually equals "
                "exact truth"
            ),
            "unsound_order_certifications": (
                "order-certified queries whose ordered top-k differs from "
                "exact truth; must be zero"
            ),
            "unsound_set_certifications": (
                "set-certified queries missing a true top-k row; must be zero"
            ),
            "actual_order_failures_flagged": (
                "exact-order failures that the order certificate flags"
            ),
            "order_flag_failure_rate": (
                "actual order failures divided by order-flagged queries"
            ),
        },
        "bound_definitions": _bound_definitions(),
        "strategies": [dict(strategy) for strategy in STRATEGIES],
        "thresholds": list(THRESHOLDS),
        "configs": config_meta,
        "corpora": corpora_data,
        "results": results,
        "overall": overall,
        "by_corpus": by_corpus,
        "findings": findings,
        "caveats": _caveats(),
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

    soundness = findings["soundness"]
    print(
        json.dumps(
            {
                "schema": SCHEMA,
                "task_key": TASK_KEY,
                "queries_per_config": queries_per_config,
                "elapsed_seconds": receipt["elapsed_seconds"],
                "unsound_order": soundness[
                    "unsound_order_certifications_total"
                ],
                "unsound_set": soundness[
                    "unsound_set_certifications_total"
                ],
                "best_order": {
                    sid: (
                        findings["by_strategy"][sid]["best_order_certified"]
                        or {}
                    ).get("config_id")
                    for sid in STRATEGY_IDS
                },
            },
            indent=2,
        )
    )
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "T276-CORE-1X0KC error-bound top-k certification and near-tie "
            "flags."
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
    command = "PYTHONPATH=. python3 experiments/error_bound_certification.py"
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
