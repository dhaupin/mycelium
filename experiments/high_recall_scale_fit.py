"""T279-CORE-GZXBD: high-recall residual scale policy and fit precision limits.

This experiment-only harness checks whether two choices cap the 14-16 bit
gain of the opt-in ``e8-hp`` and ``e8-e8`` lanes:

1. Residual scale choice.  The product codecs set one per-vector scale from
   the largest residual coordinate (``max``).  Experiment-only prototype
   codecs (``experiments/scale_policy_core.py``) test scales fitted to the
   second, fourth, or eighth largest residual coordinate, which lets a few
   outlier coordinates clip while keeping the same byte width.
2. Fit storage precision.  Product fit parameters (E8 base block centers and
   scales) are float64.  ``experiments/fit_precision_core.py`` rounds them to
   float32, bfloat16, or float16 after fit and measures exact-order fidelity
   at 10, 14, and 16 residual bits.

Corpora are fixed: 64D real embeddings (20 Newsgroups LSA and standardized
digits) and a 128D SIFT1M subset.  Existing lanes, defaults, codecs, and
snapshot formats are unchanged; nothing here registers a product codec.

Run:
    PYTHONPATH=/tmp/h5pylib:. python3 experiments/high_recall_scale_fit.py \
        --sift /tmp/sift-128-euclidean.hdf5
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from scipy.spatial.distance import cdist

from experiments.fit_precision_core import (
    FIT_PRECISIONS,
    fit_codec_with_precision,
)
from experiments.high_recall_evidence import (
    REAL_ROW_CORPUS,
    SIFT_CORPUS,
    SIFT_ROW_CORPUS,
    _load_real_corpora,
    load_sift_corpus,
)
from experiments.near_exact_holdout import compare_predictions, top_k
from experiments.scale_policy_core import SCALE_POLICIES, ScaledResidualCodec
from mycelium.store.codec_registry import make_codec

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = (
    ROOT / "labs" / "data" / "high_recall_scale_fit_t279_gzxbd.json"
)
DEFAULT_REPORT = (
    ROOT
    / "labs"
    / "reports"
    / "T279_CORE_GZXBD_SCALE_FIT_LIMITS.md"
)
DEFAULT_SIFT = Path("/workspace/data/sift-128-euclidean.hdf5")
SCHEMA = "mycelium-high-recall-scale-fit@1"
TASK_KEY = "T279-CORE-GZXBD"
K = 10
WIDTHS = (10, 14, 16)
KERNELS = ("e8-hp", "e8-e8")
CODEC_BY_KERNEL = {
    "e8-hp": "packed-residual-e8-hp",
    "e8-e8": "packed-residual-e8-e8",
}
BASE_BITS = 6
PRECISION_LEAST_TO_MOST = ("float16", "bfloat16", "float32", "float64")
PRECISION_MOST_TO_LEAST = tuple(reversed(PRECISION_LEAST_TO_MOST))
WIDTHS_14_16 = (14, 16)


def _json_safe(value):
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.ndarray):
        return value.tolist()
    return value


def _scope_for_corpus(corpus: dict[str, Any]) -> str:
    return SIFT_ROW_CORPUS if corpus["id"] == SIFT_CORPUS else REAL_ROW_CORPUS


def _evaluate_fitted(codec, train, queries, truth):
    codes = codec.encode_batch(train)
    decoded = codec.decode_batch(codes)
    mse = float(np.mean(np.sum((train - decoded) ** 2, axis=1)))
    distances = cdist(queries, decoded, metric="sqeuclidean")
    predicted = top_k(distances, truth.shape[1])
    counts = compare_predictions(truth, predicted)
    return mse, counts


def _evaluate(corpora: list[dict[str, Any]]) -> tuple[list[dict], list[dict]]:
    scale_rows: list[dict[str, Any]] = []
    fit_rows: list[dict[str, Any]] = []
    for corpus in corpora:
        corpus_id = str(corpus["id"])
        scope = _scope_for_corpus(corpus)
        dim = int(corpus["dim"])
        for fold in corpus["folds"]:
            fold_index = int(fold["fold"])
            train = np.asarray(fold["train"], dtype=float)
            queries = np.asarray(fold["queries"], dtype=float)
            truth = np.asarray(fold["truth"], dtype=int)

            for kernel in KERNELS:
                codec_id = CODEC_BY_KERNEL[kernel]
                for width in WIDTHS:
                    product_nbytes = int(
                        make_codec(
                            codec_id, dim, BASE_BITS, int(width)
                        ).nbytes
                    )
                    for policy in SCALE_POLICIES:
                        codec = ScaledResidualCodec(
                            kernel=kernel,
                            dim=dim,
                            base_bits=BASE_BITS,
                            residual_bits=int(width),
                            scale_policy=policy,
                        )
                        codec.fit(train)
                        clip = codec.clip_stats(train)
                        mse, counts = _evaluate_fitted(
                            codec, train, queries, truth
                        )
                        nbytes = int(codec.nbytes)
                        if nbytes != product_nbytes:
                            raise ValueError(
                                f"{kernel} r{width} {policy}: prototype bytes "
                                f"{nbytes} != product bytes {product_nbytes}"
                            )
                        total = int(clip["total_coordinates"])
                        clipped = int(clip["clipped_coordinates"])
                        scale_rows.append(
                            {
                                "scope": scope,
                                "corpus": corpus_id,
                                "fold": fold_index,
                                "dim": dim,
                                "kernel": kernel,
                                "codec": codec_id,
                                "residual_bits": int(width),
                                "scale_policy": policy,
                                "bytes_per_vector": nbytes,
                                "mse": round(mse, 15),
                                "clipped_coordinates": clipped,
                                "total_coordinates": total,
                                "clipped_fraction": round(clipped / total, 12)
                                if total
                                else 0.0,
                                "max_abs_scaled": round(
                                    float(clip["max_abs_scaled"]), 12
                                ),
                                **counts,
                            }
                        )

                    for precision in FIT_PRECISIONS:
                        codec = make_codec(
                            codec_id, dim, BASE_BITS, int(width)
                        )
                        stats = fit_codec_with_precision(
                            codec, train, precision
                        )
                        mse, counts = _evaluate_fitted(
                            codec, train, queries, truth
                        )
                        fit_rows.append(
                            {
                                "scope": scope,
                                "corpus": corpus_id,
                                "fold": fold_index,
                                "dim": dim,
                                "kernel": kernel,
                                "codec": codec_id,
                                "residual_bits": int(width),
                                "precision": str(stats["precision"]),
                                "bytes_per_vector": int(codec.nbytes),
                                "mse": round(mse, 15),
                                "center_elements": int(stats["center_elements"]),
                                "scale_elements": int(stats["scale_elements"]),
                                "center_changed": int(stats["center_changed"]),
                                "scale_changed": int(stats["scale_changed"]),
                                "max_center_abs_delta": float(
                                    stats["max_center_abs_delta"]
                                ),
                                "max_scale_abs_delta": float(
                                    stats["max_scale_abs_delta"]
                                ),
                                "max_scale_rel_delta": float(
                                    stats["max_scale_rel_delta"]
                                ),
                                "fit_storage_bytes": int(stats["storage_bytes"]),
                                "fit_storage_bytes_float64": int(
                                    stats["storage_bytes_float64"]
                                ),
                                **counts,
                            }
                        )
    return scale_rows, fit_rows


def _aggregate_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n_queries = sum(int(row["n_queries"]) for row in rows)
    k = int(rows[0]["k"])
    top1 = sum(int(row["top1_hits"]) for row in rows)
    top10 = sum(int(row["top10_hits"]) for row in rows)
    zero = sum(int(row["zero_miss_queries"]) for row in rows)
    missed = sum(int(row["missed_queries"]) for row in rows)
    missed_neighbors = sum(int(row["missed_neighbors"]) for row in rows)
    exact = sum(int(row["exact_order_queries"]) for row in rows)
    exact_failures = sum(int(row["exact_order_failures"]) for row in rows)
    weighted_mse = sum(
        float(row["mse"]) * int(row["n_queries"]) for row in rows
    ) / max(1, n_queries)
    return {
        "n_queries": int(n_queries),
        "folds": len(rows),
        "k": k,
        "bytes_per_vector": int(rows[0]["bytes_per_vector"]),
        "top1_hits": int(top1),
        "top10_hits": int(top10),
        "recall_at_1": round(top1 / n_queries, 9) if n_queries else None,
        "recall_at_10": round(top10 / (n_queries * k), 9)
        if n_queries
        else None,
        "zero_miss_queries": int(zero),
        "missed_queries": int(missed),
        "missed_neighbors": int(missed_neighbors),
        "exact_order_queries": int(exact),
        "exact_order_failures": int(exact_failures),
        "mean_mse": round(weighted_mse, 15),
    }


def _aggregate_scale(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for scope in dict.fromkeys(str(row["scope"]) for row in rows):
        configs: dict[str, Any] = {}
        for kernel in KERNELS:
            for width in WIDTHS:
                for policy in SCALE_POLICIES:
                    matching = [
                        row
                        for row in rows
                        if row["scope"] == scope
                        and row["kernel"] == kernel
                        and row["residual_bits"] == width
                        and row["scale_policy"] == policy
                    ]
                    if not matching:
                        continue
                    aggregate = _aggregate_rows(matching)
                    clipped = sum(
                        int(row["clipped_coordinates"]) for row in matching
                    )
                    total = sum(
                        int(row["total_coordinates"]) for row in matching
                    )
                    config_id = f"{kernel}_r{width}_{policy}"
                    configs[config_id] = {
                        **aggregate,
                        "config_id": config_id,
                        "scope": scope,
                        "kernel": kernel,
                        "codec": CODEC_BY_KERNEL[kernel],
                        "residual_bits": int(width),
                        "scale_policy": policy,
                        "clipped_coordinates": int(clipped),
                        "total_coordinates": int(total),
                        "clipped_fraction": round(clipped / total, 12)
                        if total
                        else 0.0,
                        "max_abs_scaled": round(
                            max(float(row["max_abs_scaled"]) for row in matching),
                            12,
                        ),
                    }
        result[scope] = configs
    return result


def _aggregate_fit(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for scope in dict.fromkeys(str(row["scope"]) for row in rows):
        configs: dict[str, Any] = {}
        for kernel in KERNELS:
            for width in WIDTHS:
                for precision in PRECISION_LEAST_TO_MOST:
                    matching = [
                        row
                        for row in rows
                        if row["scope"] == scope
                        and row["kernel"] == kernel
                        and row["residual_bits"] == width
                        and row["precision"] == precision
                    ]
                    if not matching:
                        continue
                    aggregate = _aggregate_rows(matching)
                    first = matching[0]
                    center_elements = int(first["center_elements"])
                    scale_elements = int(first["scale_elements"])
                    n_folds = len(matching)
                    config_id = f"{kernel}_r{width}_{precision}"
                    storage_bytes = int(first["fit_storage_bytes"])
                    storage_bytes_f64 = int(
                        first["fit_storage_bytes_float64"]
                    )
                    configs[config_id] = {
                        **aggregate,
                        "config_id": config_id,
                        "scope": scope,
                        "kernel": kernel,
                        "codec": CODEC_BY_KERNEL[kernel],
                        "residual_bits": int(width),
                        "precision": precision,
                        "center_elements": center_elements,
                        "scale_elements": scale_elements,
                        "center_values_total": center_elements * n_folds,
                        "scale_values_total": scale_elements * n_folds,
                        "center_changed_total": sum(
                            int(row["center_changed"]) for row in matching
                        ),
                        "scale_changed_total": sum(
                            int(row["scale_changed"]) for row in matching
                        ),
                        "max_center_abs_delta": max(
                            float(row["max_center_abs_delta"])
                            for row in matching
                        ),
                        "max_scale_abs_delta": max(
                            float(row["max_scale_abs_delta"])
                            for row in matching
                        ),
                        "max_scale_rel_delta": max(
                            float(row["max_scale_rel_delta"])
                            for row in matching
                        ),
                        "fit_storage_bytes": storage_bytes,
                        "fit_storage_bytes_float64": storage_bytes_f64,
                        "fit_storage_saving_bytes": int(
                            storage_bytes_f64 - storage_bytes
                        ),
                    }
        result[scope] = configs
    return result


def _policy_metrics(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "bytes_per_vector": int(row["bytes_per_vector"]),
        "mean_mse": float(row["mean_mse"]),
        "recall_at_1": row["recall_at_1"],
        "recall_at_10": row["recall_at_10"],
        "missed_queries": int(row["missed_queries"]),
        "exact_order_failures": int(row["exact_order_failures"]),
        "clipped_fraction": float(row["clipped_fraction"]),
        "clipped_coordinates": int(row["clipped_coordinates"]),
        "total_coordinates": int(row["total_coordinates"]),
    }


def _build_scale_findings(
    scale_by_scope: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    by_scope: dict[str, dict[str, Any]] = {}
    total_cases = 0
    missed_wins = 0
    order_wins = 0
    mse_wins = 0
    mse_lowered_cases = 0
    pareto_wins = 0
    clip_mse_ratios_14_16: list[float] = []
    wins_14_16: list[str] = []
    total_14_16 = 0
    max_clip = 0.0
    clip_policies = tuple(
        policy for policy in SCALE_POLICIES if policy != "max"
    )
    for scope, configs in scale_by_scope.items():
        scope_findings: dict[str, Any] = {}
        for kernel in KERNELS:
            for width in WIDTHS:
                baseline = configs[f"{kernel}_r{width}_max"]
                policies = {
                    policy: _policy_metrics(
                        configs[f"{kernel}_r{width}_{policy}"]
                    )
                    for policy in SCALE_POLICIES
                }
                ranked = sorted(
                    SCALE_POLICIES,
                    key=lambda policy: (
                        policies[policy]["missed_queries"],
                        policies[policy]["exact_order_failures"],
                        policies[policy]["mean_mse"],
                        SCALE_POLICIES.index(policy),
                    ),
                )
                best_policy = ranked[0]
                base = policies["max"]
                best = policies[best_policy]
                base_mse = float(base["mean_mse"])
                reduction = (
                    round((base_mse - float(best["mean_mse"])) / base_mse * 100.0, 4)
                    if base_mse > 0
                    else 0.0
                )
                missed_delta = (
                    best["missed_queries"] - base["missed_queries"]
                )
                order_delta = (
                    best["exact_order_failures"]
                    - base["exact_order_failures"]
                )
                bytes_unchanged = all(
                    policies[policy]["bytes_per_vector"]
                    == base["bytes_per_vector"]
                    for policy in SCALE_POLICIES
                )
                base_mse_value = float(base["mean_mse"])
                lower_mse_policies = [
                    policy
                    for policy in clip_policies
                    if float(policies[policy]["mean_mse"]) < base_mse_value
                ]
                pareto_policies = [
                    policy
                    for policy in clip_policies
                    if policies[policy]["missed_queries"]
                    <= base["missed_queries"]
                    and policies[policy]["exact_order_failures"]
                    <= base["exact_order_failures"]
                    and float(policies[policy]["mean_mse"])
                    <= base_mse_value
                    and (
                        policies[policy]["missed_queries"]
                        < base["missed_queries"]
                        or policies[policy]["exact_order_failures"]
                        < base["exact_order_failures"]
                        or float(policies[policy]["mean_mse"])
                        < base_mse_value
                    )
                ]
                entry = {
                    "kernel": kernel,
                    "width_bits": int(width),
                    "baseline_policy": "max",
                    "baseline": base,
                    "best_policy": best_policy,
                    "best": best,
                    "mse_reduction_pct": reduction,
                    "missed_query_delta": int(missed_delta),
                    "exact_order_failure_delta": int(order_delta),
                    "bytes_unchanged": bool(bytes_unchanged),
                    "lower_mse_policies": lower_mse_policies,
                    "pareto_improving_policies": pareto_policies,
                    "policies": policies,
                }
                scope_findings[f"{kernel}_r{width}"] = entry
                total_cases += 1
                max_clip = max(
                    max_clip,
                    max(
                        float(policies[policy]["clipped_fraction"])
                        for policy in SCALE_POLICIES
                    ),
                )
                improved_missed = missed_delta < 0
                improved_order = order_delta < 0
                improved_mse = reduction > 0
                missed_wins += int(improved_missed)
                order_wins += int(improved_order)
                mse_wins += int(improved_mse)
                mse_lowered_cases += int(bool(lower_mse_policies))
                pareto_wins += int(bool(pareto_policies))
                if width in WIDTHS_14_16 and base_mse_value > 0:
                    for policy in clip_policies:
                        clip_mse_ratios_14_16.append(
                            float(policies[policy]["mean_mse"])
                            / base_mse_value
                        )
                if width in WIDTHS_14_16:
                    total_14_16 += 1
                    if improved_missed or improved_order or improved_mse:
                        wins_14_16.append(
                            f"{scope} {kernel} 6+{width} ({best_policy}): "
                            f"missed {base['missed_queries']}->"
                            f"{best['missed_queries']}, exact-order fail "
                            f"{base['exact_order_failures']}->"
                            f"{best['exact_order_failures']}, MSE "
                            f"{_format_mse_delta(reduction)}"
                        )
        by_scope[scope] = scope_findings
    ratio_min = min(clip_mse_ratios_14_16) if clip_mse_ratios_14_16 else None
    ratio_max = max(clip_mse_ratios_14_16) if clip_mse_ratios_14_16 else None
    ratio_text = (
        f"clipping raised MSE by {ratio_min:.1f}x to {ratio_max:.1f}x vs max"
        if ratio_min is not None and ratio_max is not None
        else "no clipping MSE ratio was measured"
    )
    summary = (
        f"Across {total_cases} scope/kernel/width cases, clipping-aware "
        f"scales lowered MSE in {mse_lowered_cases} cases and were no-worse "
        f"on missed queries, exact order, and MSE in {pareto_wins} cases. "
        f"The best clipping policy cut missed queries in {missed_wins} cases "
        f"and exact-order failures in {order_wins}. At 14-16 bits, "
        f"{len(wins_14_16)}/{total_14_16} cases improved on any metric, "
        f"{ratio_text}, and the largest clipped fraction was "
        f"{max_clip * 100.0:.4f}% of residual coordinates."
    )
    if pareto_wins:
        verdict = (
            "Outlier-clipping residual scales did not broadly lift the 14-16 "
            "bit ceiling: a clipping policy was no-worse on missed queries, "
            f"exact order, and MSE in {pareto_wins}/{total_cases} cases; "
            "elsewhere the max-error scale stayed best. Clipping keeps the "
            "same code bytes but is experiment-only; the product max-error "
            "scale and default lanes stay unchanged."
        )
    else:
        flipped = (
            f" A clipping policy changed near-tie missed or order counts in "
            f"{len(wins_14_16)} cases, but with an MSE penalty."
            if wins_14_16
            else ""
        )
        verdict = (
            "Outlier-clipping residual scales do not lift the 14-16 bit "
            "ceiling on this holdout. The current per-vector max-error scale "
            "had the lowest MSE in every case, and clipping the largest "
            "residual coordinates made missed queries, exact order, and MSE "
            "worse; clip error dominates MSE and does not shrink as residual "
            f"bits increase.{flipped} Keep the max-error scale; product codecs, "
            "lanes, defaults, and formats stay unchanged."
        )
    return {
        "by_scope": by_scope,
        "improved_14_16_cases": wins_14_16,
        "total_cases": int(total_cases),
        "mse_lowered_cases": int(mse_lowered_cases),
        "pareto_improved_cases": int(pareto_wins),
        "clip_mse_ratio_14_16_min": ratio_min,
        "clip_mse_ratio_14_16_max": ratio_max,
        "summary": summary,
        "verdict": verdict,
    }


def _fit_metrics(row: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    base_mse = float(baseline["mean_mse"])
    row_mse = float(row["mean_mse"])
    base_bytes = int(baseline["fit_storage_bytes"])
    storage_bytes = int(row["fit_storage_bytes"])
    missed_delta = int(row["missed_queries"]) - int(baseline["missed_queries"])
    order_delta = int(row["exact_order_failures"]) - int(
        baseline["exact_order_failures"]
    )
    return {
        "precision": str(row["precision"]),
        "fit_storage_bytes": storage_bytes,
        "fit_storage_ratio_vs_float64": round(storage_bytes / base_bytes, 6)
        if base_bytes
        else None,
        "mean_mse": row_mse,
        "mse_ratio_vs_float64": round(row_mse / base_mse, 6)
        if base_mse > 0
        else None,
        "recall_at_10": row["recall_at_10"],
        "missed_queries": int(row["missed_queries"]),
        "exact_order_failures": int(row["exact_order_failures"]),
        "missed_query_delta_vs_float64": missed_delta,
        "exact_order_failure_delta_vs_float64": order_delta,
        "preserves_baseline": bool(missed_delta <= 0 and order_delta <= 0),
        "max_center_abs_delta": float(row["max_center_abs_delta"]),
        "max_scale_abs_delta": float(row["max_scale_abs_delta"]),
        "max_scale_rel_delta": float(row["max_scale_rel_delta"]),
        "center_changed_total": int(row["center_changed_total"]),
        "scale_changed_total": int(row["scale_changed_total"]),
        "center_values_total": int(row["center_values_total"]),
        "scale_values_total": int(row["scale_values_total"]),
    }


def _build_fit_findings(
    fit_by_scope: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    by_scope: dict[str, dict[str, Any]] = {}
    low_precisions = ("float16", "bfloat16", "float32")
    stats: dict[str, dict[str, Any]] = {
        precision: {
            "changed_cases_14_16": 0,
            "added_missed_14_16": 0,
            "removed_missed_14_16": 0,
            "added_order_14_16": 0,
            "removed_order_14_16": 0,
            "preserved_cases_14_16": 0,
            "mse_ratio_min": None,
            "mse_ratio_max": None,
        }
        for precision in low_precisions
    }
    baseline_missed_14_16 = 0
    baseline_order_14_16 = 0
    for scope, configs in fit_by_scope.items():
        scope_findings: dict[str, Any] = {}
        for kernel in KERNELS:
            for width in WIDTHS:
                baseline = configs[f"{kernel}_r{width}_float64"]
                precisions = {
                    precision: _fit_metrics(
                        configs[f"{kernel}_r{width}_{precision}"], baseline
                    )
                    for precision in PRECISION_LEAST_TO_MOST
                }
                preserving = [
                    precision
                    for precision in PRECISION_LEAST_TO_MOST
                    if precisions[precision]["preserves_baseline"]
                ]
                scope_findings[f"{kernel}_r{width}"] = {
                    "kernel": kernel,
                    "width_bits": int(width),
                    "baseline_precision": "float64",
                    "baseline": precisions["float64"],
                    "precisions": precisions,
                    "least_precise_preserving_baseline": preserving[0]
                    if preserving
                    else None,
                }
                if width in WIDTHS_14_16:
                    baseline_missed_14_16 += int(baseline["missed_queries"])
                    baseline_order_14_16 += int(
                        baseline["exact_order_failures"]
                    )
                    for precision in low_precisions:
                        entry = precisions[precision]
                        bucket = stats[precision]
                        missed_delta = entry[
                            "missed_query_delta_vs_float64"
                        ]
                        order_delta = entry[
                            "exact_order_failure_delta_vs_float64"
                        ]
                        if missed_delta != 0 or order_delta != 0:
                            bucket["changed_cases_14_16"] += 1
                        if missed_delta > 0:
                            bucket["added_missed_14_16"] += missed_delta
                        elif missed_delta < 0:
                            bucket["removed_missed_14_16"] += -missed_delta
                        if order_delta > 0:
                            bucket["added_order_14_16"] += order_delta
                        elif order_delta < 0:
                            bucket["removed_order_14_16"] += -order_delta
                        if entry["preserves_baseline"]:
                            bucket["preserved_cases_14_16"] += 1
                        ratio = entry["mse_ratio_vs_float64"]
                        if ratio is not None:
                            low = bucket["mse_ratio_min"]
                            high = bucket["mse_ratio_max"]
                            bucket["mse_ratio_min"] = (
                                ratio if low is None else min(low, ratio)
                            )
                            bucket["mse_ratio_max"] = (
                                ratio if high is None else max(high, ratio)
                            )
        by_scope[scope] = scope_findings

    def _ratio_text(precision: str) -> str:
        bucket = stats[precision]
        if (
            bucket["mse_ratio_min"] is None
            or bucket["mse_ratio_max"] is None
        ):
            return "n/a"
        return (
            f"{bucket['mse_ratio_min']:.3f}x-"
            f"{bucket['mse_ratio_max']:.3f}x"
        )

    max_center = max(
        float(config_precision["max_center_abs_delta"])
        for scope in by_scope
        for config in by_scope[scope].values()
        for config_precision in config["precisions"].values()
    )
    max_scale_rel = max(
        float(config_precision["max_scale_rel_delta"])
        for scope in by_scope
        for config in by_scope[scope].values()
        for config_precision in config["precisions"].values()
    )
    summary = (
        f"At 14-16 bits, the float64 baseline had {baseline_missed_14_16} "
        f"missed queries and {baseline_order_14_16} exact-order failures "
        f"across the pooled cases. Versus float64 fit storage: float16 added "
        f"{stats['float16']['added_missed_14_16']} missed and "
        f"{stats['float16']['added_order_14_16']} exact-order failures while "
        f"removing {stats['float16']['removed_missed_14_16']} missed and "
        f"{stats['float16']['removed_order_14_16']} exact-order failures "
        f"({stats['float16']['changed_cases_14_16']} changed cases); "
        f"bfloat16 added {stats['bfloat16']['added_missed_14_16']} missed "
        f"and {stats['bfloat16']['added_order_14_16']} exact-order failures "
        f"while removing {stats['bfloat16']['removed_missed_14_16']} missed "
        f"and {stats['bfloat16']['removed_order_14_16']} exact-order failures "
        f"({stats['bfloat16']['changed_cases_14_16']} changed cases); "
        f"float32 added {stats['float32']['added_missed_14_16']} missed and "
        f"{stats['float32']['added_order_14_16']} exact-order failures while "
        f"removing {stats['float32']['removed_missed_14_16']} missed and "
        f"{stats['float32']['removed_order_14_16']} exact-order failures "
        f"({stats['float32']['changed_cases_14_16']} changed cases). "
        f"At 14-16 bits, MSE ratios versus float64 range "
        f"{_ratio_text('float16')} for float16, {_ratio_text('bfloat16')} "
        f"for bfloat16, and {_ratio_text('float32')} for float32. The largest "
        f"rounded center delta is {max_center:.6g} and the largest rounded "
        f"scale relative delta is {max_scale_rel:.6g}."
    )
    adds_any = any(
        stats[precision]["added_missed_14_16"] > 0
        or stats[precision]["added_order_14_16"] > 0
        for precision in low_precisions
    )
    removes_any = any(
        stats[precision]["removed_missed_14_16"] > 0
        or stats[precision]["removed_order_14_16"] > 0
        for precision in low_precisions
    )
    float32_clean = (
        stats["float32"]["added_missed_14_16"] == 0
        and stats["float32"]["added_order_14_16"] == 0
    )
    if adds_any and removes_any:
        verdict = (
            "Lower-precision fit storage changes near-tie exact order at "
            "14-16 bits in both directions: float16 and bfloat16 can add "
            "missed queries or exact-order failures versus float64, while "
            "other cases remove them, and MSE changes only slightly. Float32 "
            "fit storage "
            + (
                "added no missed queries or exact-order failures on this "
                "holdout, so float32 is the safe lower-precision option; "
                if float32_clean
                else "also changed exact-order outcomes on this holdout; "
            )
            + "to reproduce the float64 baseline exactly, keep float64 fit "
            "storage. No snapshot format change is made."
        )
    elif adds_any:
        verdict = (
            "Lower-precision fit storage limits exact order at 14-16 bits on "
            "this holdout: float16 and bfloat16 fit numbers add missed "
            "queries or exact-order failures versus float64. "
            + (
                "Float32 added none; "
                if float32_clean
                else "Float32 also changed outcomes; "
            )
            + "keep float64 fit storage for exact-order high-recall lanes; "
            "no snapshot format change is made."
        )
    else:
        verdict = (
            "Lower-precision fit storage did not add missed queries or "
            "exact-order failures at 14-16 bits on this holdout; fit storage "
            "precision is not the limiting factor in these measurements. "
            "Float64 remains the product baseline."
        )
    return {
        "baseline_precision": "float64",
        "preserves_baseline_rule": (
            "no more missed queries and no more exact-order failures than "
            "float64 on the same scope, kernel, and width"
        ),
        "baseline_missed_14_16": int(baseline_missed_14_16),
        "baseline_exact_order_failures_14_16": int(
            baseline_order_14_16
        ),
        "precision_stats_14_16": stats,
        "by_scope": by_scope,
        "summary": summary,
        "verdict": verdict,
    }


def _build_findings(
    scale_by_scope: dict[str, dict[str, Any]],
    fit_by_scope: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    return {
        "scale": _build_scale_findings(scale_by_scope),
        "fit_precision": _build_fit_findings(fit_by_scope),
    }


def _corpus_metadata(corpora: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        str(corpus["id"]): {
            "description": corpus["description"],
            "dim": int(corpus["dim"]),
            "full_documents": int(corpus.get("full_documents", 0)),
            "source_meta": corpus.get("source_meta", {}),
            "corpus_sha256": corpus.get("corpus_sha256"),
            "zero_rows_removed": int(corpus.get("zero_rows_removed", 0)),
            "folds": [fold["meta"] for fold in corpus["folds"]],
        }
        for corpus in corpora
    }


def _config_metadata() -> dict[str, list[dict[str, Any]]]:
    scale: list[dict[str, Any]] = []
    for kernel in KERNELS:
        for width in WIDTHS:
            for policy in SCALE_POLICIES:
                scale.append(
                    {
                        "config_id": f"{kernel}_r{width}_{policy}",
                        "kernel": kernel,
                        "codec": CODEC_BY_KERNEL[kernel],
                        "residual_bits": int(width),
                        "scale_policy": policy,
                    }
                )
    fit: list[dict[str, Any]] = []
    for kernel in KERNELS:
        for width in WIDTHS:
            for precision in PRECISION_LEAST_TO_MOST:
                fit.append(
                    {
                        "config_id": f"{kernel}_r{width}_{precision}",
                        "kernel": kernel,
                        "codec": CODEC_BY_KERNEL[kernel],
                        "residual_bits": int(width),
                        "precision": precision,
                    }
                )
    return {"scale": scale, "fit_precision": fit}


def _caveats() -> list[str]:
    return [
        "Finite holdout: full mode uses 5,100 real-data queries (20 "
        "Newsgroups LSA and standardized digits, three folds each) and 1,500 "
        "distinct SIFT subset queries (fast mode uses fewer); zero failures "
        "is sample evidence, not a proof of zero miss rate.",
        "SIFT uses a deterministic subset of 5,000 train rows per fold from "
        "SIFT1M and 500 test queries per fold (three folds); exact top-10 "
        "truth is recomputed inside the subset because the stored neighbors "
        "refer to the full 1M base.",
        "Queries stay unquantized and search is an exhaustive flat scan; "
        "index-specific recall, latency, and scaling are out of scope.",
        "The clipping scale policies are experiment-only prototypes. They "
        "keep the same code byte width and 4-byte float32 scale slot as the "
        "product codecs; the max policy matches product codes bit-for-bit. "
        "For e8-e8, the clipped-coordinate counter counts lattice units "
        "outside the symmetric limit before parity repair, so the max policy "
        "shows a small boundary fraction (about 0.1% at 64D, 0.04% at 128D) "
        "even though it matches the product codec; scalar e8-hp max reports "
        "zero clipped coordinates. No product codec, lane, default, or "
        "snapshot format changes.",
        "Fit precision is simulated by rounding the fitted E8 base block "
        "centers and scales before encode and decode. It does not change any "
        "snapshot format; fit metadata bytes count numbers only and exclude "
        "JSON, manifest, and envelope overhead.",
        "MSE is weighted by query count; bytes are fixed code bytes and do "
        "not include fit metadata or snapshot envelope overhead.",
        "Existing lanes, defaults, codecs, and snapshot formats are "
        "unchanged; no product lane is added by this experiment.",
    ]


def _format_mse_delta(reduction_pct: float) -> str:
    if abs(reduction_pct) < 1e-12:
        return "0.00%"
    if reduction_pct > 0:
        return f"-{reduction_pct:.2f}%"
    return f"+{abs(reduction_pct):.2f}%"


def _fit_cell(entry: dict[str, Any]) -> str:
    missed = entry["missed_query_delta_vs_float64"]
    order = entry["exact_order_failure_delta_vs_float64"]
    ratio = entry["mse_ratio_vs_float64"]
    ratio_text = "n/a" if ratio is None else f"{ratio:.3f}x"
    return f"{missed:+d}/{order:+d}, {ratio_text}"


def render_markdown(receipt: dict[str, Any]) -> str:
    """Render the T279 report; no line has trailing whitespace."""
    lines: list[str] = [
        "# T279 high-recall scale choice and fit precision limits",
        "",
        f"Schema: `{receipt['schema']}`",
        "",
        f"Task key: `{receipt['task_key']}`",
        "",
        f"Generated: {receipt['generated_at']}",
        "",
        f"Command: `{receipt['command']}`",
        "",
        f"Elapsed: {receipt['elapsed_seconds']:.2f} s ",
        "",
        "## Question",
        "",
        "Does residual scale choice (current per-vector max-error scale vs "
        "outlier-clipping scales) or lower-precision fit storage cap the "
        "14-16 bit gain of the opt-in `e8-hp` and `e8-e8` lanes? Existing "
        "lanes, defaults, codecs, and snapshot formats are unchanged; the "
        "scale policies and fit rounding are experiment-only.",
        "",
        "## Method",
        "",
        "- Corpora: 64D real embeddings (20 Newsgroups TF-IDF LSA and "
        "standardized sklearn digits; three disjoint query folds each) and a "
        "128D SIFT1M subset (5,000 sampled train rows and 500 test queries "
        "per fold, three folds; exact top-10 truth recomputed inside the "
        "sampled train rows).",
        "- Metrics: exact ordered top-10 equality, exact-order failures, "
        "missed queries (at least one true top-10 partner absent), set "
        "recall@10, recall@1, reconstruction MSE (weighted by query count), "
        "and clipped residual-coordinate fraction. Queries stay unquantized "
        "and search is an exhaustive flat scan.",
        "- Scale sweep: one per-vector scale is fitted to the k-th largest "
        "absolute residual coordinate, where `max` is k=1 (current product "
        "scale), `clip1` is k=2 (one outlier coordinate may clip), `clip3` "
        "is k=4, and `clip7` is k=8. The scale is still stored as a 4-byte "
        "float32; code bytes do not change. The prototype `max` policy is "
        "bit-identical to the product codecs.",
        "- Fit precision sweep: product codecs at the current max scale are "
        "fitted, then the E8 base block centers and scales are rounded to "
        "float64 (baseline), float32, bfloat16, or float16 before encode "
        "and decode. This simulates lower-precision fit storage without "
        "changing any format.",
        "",
        "## Results",
        "",
    ]
    for scope in receipt["by_scope"]["scale"]:
        lines += [
            f"### Scale policies: {scope}",
            "",
            "| kernel | width | policy | bytes | clipped coords | "
            "recall@10 | missed q | exact-order fail | mean MSE |",
            "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        configs = receipt["by_scope"]["scale"][scope]
        for width in WIDTHS:
            for kernel in KERNELS:
                for policy in SCALE_POLICIES:
                    row = configs[f"{kernel}_r{width}_{policy}"]
                    lines.append(
                        f"| `{kernel}` | 6+{width} | `{policy}` | "
                        f"{row['bytes_per_vector']} | "
                        f"{row['clipped_coordinates']}/{row['total_coordinates']} | "
                        f"{row['recall_at_10']:.6f} | "
                        f"{row['missed_queries']} | "
                        f"{row['exact_order_failures']} | "
                        f"{row['mean_mse']:.6g} |"
                    )
        lines.append("")
    for scope in receipt["by_scope"]["fit_precision"]:
        lines += [
            f"### Fit precision: {scope}",
            "",
            "| kernel | width | precision | fit numbers B | changed "
            "center/scale | recall@10 | missed q | exact-order fail | "
            "mean MSE |",
            "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        configs = receipt["by_scope"]["fit_precision"][scope]
        for width in WIDTHS:
            for kernel in KERNELS:
                for precision in PRECISION_MOST_TO_LEAST:
                    row = configs[f"{kernel}_r{width}_{precision}"]
                    lines.append(
                        f"| `{kernel}` | 6+{width} | `{precision}` | "
                        f"{row['fit_storage_bytes']} | "
                        f"{row['center_changed_total']}/"
                        f"{row['center_values_total']} & "
                        f"{row['scale_changed_total']}/"
                        f"{row['scale_values_total']} | "
                        f"{row['recall_at_10']:.6f} | "
                        f"{row['missed_queries']} | "
                        f"{row['exact_order_failures']} | "
                        f"{row['mean_mse']:.6g} |"
                    )
        lines.append("")

    findings = receipt["findings"]
    scale_findings = findings["scale"]
    lines += [
        "## Findings",
        "",
        "### Scale choice",
        "",
        f"**Verdict:** {scale_findings['verdict']}",
        "",
        f"**Summary:** {scale_findings['summary']}",
        "",
        "| scope | kernel | width | baseline (miss/fail/MSE) | best "
        "policy | best (miss/fail/MSE) | MSE change | best clipped |",
        "| --- | --- | ---: | --- | --- | --- | ---: | ---: |",
    ]
    for scope, scope_findings in scale_findings["by_scope"].items():
        for kernel in KERNELS:
            for width in WIDTHS:
                entry = scope_findings[f"{kernel}_r{width}"]
                base = entry["baseline"]
                best = entry["best"]
                lines.append(
                    f"| {scope} | `{kernel}` | 6+{width} | "
                    f"{base['missed_queries']}/{base['exact_order_failures']}/"
                    f"{base['mean_mse']:.3g} | `{entry['best_policy']}` | "
                    f"{best['missed_queries']}/{best['exact_order_failures']}/"
                    f"{best['mean_mse']:.3g} | "
                    f"{_format_mse_delta(entry['mse_reduction_pct'])} | "
                    f"{best['clipped_fraction'] * 100.0:.4f}% |"
                )
    fit_findings = findings["fit_precision"]
    lines += [
        "",
        "### Fit precision",
        "",
        f"**Verdict:** {fit_findings['verdict']}",
        "",
        f"**Summary:** {fit_findings['summary']}",
        "",
        "Preserves baseline means no more missed queries and no more "
        "exact-order failures than float64. Fit numbers B counts base "
        "centers plus scales only.",
        "",
        "| scope | kernel | width | float64 miss/fail | least-precise "
        "preserving | float16 (miss/fail delta, MSE x) | bfloat16 | float32 |",
        "| --- | --- | ---: | --- | --- | --- | --- | --- |",
    ]
    for scope, scope_findings in fit_findings["by_scope"].items():
        for kernel in KERNELS:
            for width in WIDTHS:
                entry = scope_findings[f"{kernel}_r{width}"]
                base = entry["baseline"]
                precisions = entry["precisions"]
                least = entry["least_precise_preserving_baseline"]
                lines.append(
                    f"| {scope} | `{kernel}` | 6+{width} | "
                    f"{base['missed_queries']}/{base['exact_order_failures']} | "
                    f"{'`' + least + '`' if least else 'none'} | "
                    f"{_fit_cell(precisions['float16'])} | "
                    f"{_fit_cell(precisions['bfloat16'])} | "
                    f"{_fit_cell(precisions['float32'])} |"
                )
    lines += ["", "## Caveats", ""] + [
        f"- {item}" for item in receipt["caveats"]
    ]
    lines += [
        "",
        "## Reproduce",
        "",
        "```bash",
        "PYTHONPATH=/tmp/h5pylib:. python3 experiments/high_recall_scale_fit.py \\",
        "    --sift /tmp/sift-128-euclidean.hdf5",
        "PYTHONPATH=. python3 -m pytest -q \\",
        "    tests/test_scale_policy_core.py \\",
        "    tests/test_fit_precision_core.py \\",
        "    tests/test_high_recall_scale_fit.py",
        "```",
        "",
    ]
    return "\n".join(line.rstrip() for line in lines)


def run(
    *,
    fast: bool = False,
    sift_path: Path | str = DEFAULT_SIFT,
    out: Path | str = DEFAULT_OUT,
    report: Path | str | None = DEFAULT_REPORT,
    command: str | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    real_corpora = _load_real_corpora(fast)
    sift_corpus = load_sift_corpus(sift_path, fast=fast)
    corpora = [*real_corpora, sift_corpus]
    scale_rows, fit_rows = _evaluate(corpora)
    scale_by_scope = _aggregate_scale(scale_rows)
    fit_by_scope = _aggregate_fit(fit_rows)
    findings = _build_findings(scale_by_scope, fit_by_scope)
    receipt: dict[str, Any] = _json_safe(
        {
            "schema": SCHEMA,
            "task_key": TASK_KEY,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": round(time.perf_counter() - started, 3),
            "command": command
            or (
                "PYTHONPATH=/tmp/h5pylib:. python3 "
                "experiments/high_recall_scale_fit.py"
            ),
            "fast": bool(fast),
            "k": K,
            "widths": list(WIDTHS),
            "kernels": list(KERNELS),
            "scale_policies": list(SCALE_POLICIES),
            "fit_precisions": list(FIT_PRECISIONS),
            "corpora": _corpus_metadata(corpora),
            "configs": _config_metadata(),
            "results": {"scale": scale_rows, "fit_precision": fit_rows},
            "by_scope": {
                "scale": scale_by_scope,
                "fit_precision": fit_by_scope,
            },
            "findings": findings,
            "caveats": _caveats(),
        }
    )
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
                "fast": bool(fast),
                "elapsed_seconds": receipt["elapsed_seconds"],
                "scale_verdict": findings["scale"]["verdict"],
                "fit_verdict": findings["fit_precision"]["verdict"],
            },
            indent=2,
        )
    )
    return receipt


def _command_from_args(args) -> str:
    parts = [
        "PYTHONPATH=/tmp/h5pylib:. python3 "
        "experiments/high_recall_scale_fit.py"
    ]
    if args.fast:
        parts.append("--fast")
    if args.sift:
        parts.append(f"--sift {args.sift}")
    if args.out != str(DEFAULT_OUT):
        parts.append(f"--out {args.out}")
    if args.no_report:
        parts.append("--no-report")
    elif args.report != str(DEFAULT_REPORT):
        parts.append(f"--report {args.report}")
    return " ".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "T279-CORE-GZXBD: high-recall residual scale policy and fit "
            "precision limits (experiment-only)."
        )
    )
    parser.add_argument(
        "--fast", action="store_true", help="small smoke split"
    )
    parser.add_argument(
        "--sift",
        help=(
            "path to the SIFT HDF5 file (default: "
            f"{DEFAULT_SIFT})"
        ),
    )
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    parser.add_argument(
        "--no-report", action="store_true", help="skip markdown report"
    )
    parser.add_argument(
        "--render-only",
        action="store_true",
        help="re-render the report from the receipt at --out",
    )
    args = parser.parse_args(argv)
    if args.render_only:
        receipt = json.loads(Path(args.out).read_text(encoding="utf-8"))
        if receipt.get("schema") != SCHEMA:
            raise ValueError(
                f"expected receipt schema {SCHEMA}, got {receipt.get('schema')!r}"
            )
        if not args.no_report:
            report_path = Path(args.report)
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(render_markdown(receipt), encoding="utf-8")
        print(json.dumps({"rendered": args.report, "out": args.out}, indent=2))
        return 0
    run(
        fast=args.fast,
        sift_path=args.sift or DEFAULT_SIFT,
        out=args.out,
        report=None if args.no_report else args.report,
        command=_command_from_args(args),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
