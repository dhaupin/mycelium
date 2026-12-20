"""T277-CORE-JB37J: high-recall Hadamard mixing and per-block residual widths.

Run:
    PYTHONPATH=. python3 experiments/high_recall_mixing_widths.py

The harness asks two questions on the T272 four-corpus multi-fold holdout:

1. Does the opt-in seeded Hadamard mixing transform improve the high-recall
   ``packed-residual-e8-hp`` and ``packed-residual-e8-e8`` codecs at fixed
   bytes?
2. Can an experiment-only per-block residual width prototype reach near-exact
   top-10 order with fewer average bytes than uniform 6+16 (181 B scalar /
   182 B E8 residual)?

Queries stay unquantized. Truth is exact squared L2 in original space with
stable tie order by training row index. The same orthogonal transform is
applied to training rows and queries before fit, encode, and search. Existing
lanes, defaults, codecs, and snapshot formats are unchanged.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from scipy.spatial.distance import cdist

from experiments.mixing_width_core import (
    BLOCK_WIDTHS,
    BlockWidthResidualCodec,
)
from experiments.near_exact_holdout import (
    _CORPUS_LOADERS,
    _margin_stats,
    clopper_pearson_upper,
    compare_predictions,
    top_k,
)
from mycelium.store.codec_registry import make_codec
from mycelium.store.transforms import HadamardTransform, IdentityTransform

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "labs" / "data" / "high_recall_mixing_widths_t277_jb37j.json"
DEFAULT_REPORT = (
    ROOT
    / "labs"
    / "reports"
    / "T277_CORE_JB37J_HIGH_RECALL_MIXING_WIDTHS.md"
)
SCHEMA = "mycelium-high-recall-mixing-widths@1"
HARNESS_VERSION = "1"
TASK_KEY = "T277-CORE-JB37J"
K = 10
CONFIDENCE = 0.95

FULL_HADAMARD_SEEDS = (1, 7, 42, 123)
FAST_HADAMARD_SEEDS = (7,)
FULL_RESIDUAL_BITS = (8, 10, 12, 14, 16)
FULL_BLOCK_AVG_BITS = (10, 12, 13, 14, 15)
BASE_BITS = 6
TARGET_THRESHOLDS = (0.999, 0.9999)


def build_configs() -> tuple[dict[str, Any], ...]:
    """Return the fixed full config matrix: 10 uniform + 5 block-width."""
    configs: list[dict[str, Any]] = []
    for family, prefix, codec in (
        ("hp_scalar", "hp_scalar", "packed-residual-e8-hp"),
        ("hp_e8_lattice", "hp_e8", "packed-residual-e8-e8"),
    ):
        for residual_bits in FULL_RESIDUAL_BITS:
            configs.append(
                {
                    "id": f"{prefix}_b{BASE_BITS}_r{residual_bits}",
                    "family": family,
                    "kind": "uniform",
                    "codec": codec,
                    "base_bits": BASE_BITS,
                    "residual_bits": residual_bits,
                    "note": (
                        "high-precision scalar residual"
                        if family == "hp_scalar"
                        else "high-precision E8 lattice residual"
                    ),
                }
            )
    for avg_bits in FULL_BLOCK_AVG_BITS:
        configs.append(
            {
                "id": f"block_scalar_b{BASE_BITS}_avg{avg_bits}",
                "family": "block_width_prototype",
                "kind": "block_width",
                "codec": "block-width-residual-e8",
                "base_bits": BASE_BITS,
                "residual_bits": avg_bits,
                "target_avg_bits": avg_bits,
                "target_bits": avg_bits * 64,
                "note": "prototype per-block scalar residual widths",
            }
        )
    return tuple(configs)


CONFIGS: tuple[dict[str, Any], ...] = build_configs()


def build_transform_specs(fast: bool = False) -> list[dict[str, Any]]:
    """Return transform metadata in deterministic order."""
    seeds = FAST_HADAMARD_SEEDS if fast else FULL_HADAMARD_SEEDS
    specs: list[dict[str, Any]] = [
        {"id": "identity", "kind": "identity", "seed": 0}
    ]
    for seed in seeds:
        specs.append(
            {"id": f"hadamard-s{seed}", "kind": "hadamard", "seed": int(seed)}
        )
    return specs


def make_transform(spec: dict[str, Any], dim: int):
    if spec["kind"] == "identity":
        return IdentityTransform(dim)
    if spec["kind"] == "hadamard":
        return HadamardTransform(dim, int(spec["seed"]))
    raise ValueError(f"unknown transform kind: {spec['kind']!r}")


def make_codec_for_config(config: dict[str, Any], dim: int):
    """Create a fresh codec instance for one config and dimension."""
    if config["kind"] == "uniform":
        return make_codec(
            config["codec"],
            dim,
            config["base_bits"],
            config["residual_bits"],
        )
    if config["kind"] == "block_width":
        return BlockWidthResidualCodec(
            dim=dim,
            base_bits=config["base_bits"],
            target_bits=config["target_bits"],
        )
    raise ValueError(f"unknown config kind: {config['kind']!r}")


def _config_display(config: dict[str, Any], dim: int) -> dict[str, Any]:
    display = dict(config)
    codec = make_codec_for_config(config, dim)
    if config["kind"] == "uniform":
        display["bytes_code_fixed"] = int(codec.nbytes)
        display["compression_vs_float32"] = round(
            (dim * 4) / int(codec.nbytes), 6
        )
        display["bytes_code_formula"] = (
            "fixed-width product codec bytes: base E8 6-bit code (49 B at "
            "64D) + packed residual + 4 B float32 scale"
        )
    else:
        display["base_nbytes"] = int(codec.base_nbytes)
        display["header_nbytes"] = int(codec.header_nbytes)
        display["scale_bytes"] = int(codec.scale_bytes)
        display["ladder"] = [int(width) for width in BLOCK_WIDTHS]
        display["n_blocks"] = int(dim // 8)
        display["bytes_code_formula"] = (
            "base_nbytes + header_nbytes + scale_bytes + sum(width_b); "
            "one width_b in ladder per 8D block; 3-bit width header per block; "
            "one shared float32 scale per vector"
        )
    return display


def _mean_bytes_by_width(codes: list[bytes]) -> tuple[float, int, int]:
    lengths = np.asarray([len(code) for code in codes], dtype=np.int64)
    if lengths.size == 0:
        raise ValueError("cannot measure bytes for an empty code batch")
    return float(lengths.mean()), int(lengths.min()), int(lengths.max())


def _record_result(
    corpus_id: str,
    fold_id: int,
    config: dict[str, Any],
    transform_id: str,
    train: np.ndarray,
    queries: np.ndarray,
    truth: np.ndarray,
    transformed_train: np.ndarray,
    transformed_queries: np.ndarray,
) -> dict[str, Any]:
    dim = int(train.shape[1])
    codec = make_codec_for_config(config, dim)
    t0 = time.perf_counter()
    fitted = codec.fit(transformed_train)
    fit_ms = (time.perf_counter() - t0) * 1000.0

    t0 = time.perf_counter()
    codes = fitted.encode_batch(transformed_train)
    encode_ms = (time.perf_counter() - t0) * 1000.0

    t0 = time.perf_counter()
    decoded = np.asarray(fitted.decode_batch(codes), dtype=float)
    decode_ms = (time.perf_counter() - t0) * 1000.0

    if decoded.shape != transformed_train.shape:
        raise ValueError(
            f"decoded shape {decoded.shape} != {transformed_train.shape}"
        )
    if not np.all(np.isfinite(decoded)):
        raise ValueError(f"non-finite decoded rows for {config['id']}")

    mean_bytes, min_bytes, max_bytes = _mean_bytes_by_width(codes)
    if config["kind"] == "uniform":
        fixed_bytes = int(fitted.nbytes)
        if min_bytes != fixed_bytes or max_bytes != fixed_bytes:
            raise ValueError(
                f"uniform codec {config['id']} emitted {min_bytes}-{max_bytes} B, "
                f"expected {fixed_bytes} B"
            )
        bytes_code: int | float = fixed_bytes
    else:
        bytes_code = round(mean_bytes, 4)

    diff = transformed_train - decoded
    mse = float(np.mean(np.sum(diff**2, axis=1)))
    norms = np.linalg.norm(diff, axis=1)

    t0 = time.perf_counter()
    distances = cdist(transformed_queries, decoded, metric="sqeuclidean")
    predicted = top_k(distances, truth.shape[1])
    distance_ms = (time.perf_counter() - t0) * 1000.0
    counts = compare_predictions(truth, predicted)
    n_queries = int(counts["n_queries"])
    k = int(counts["k"])

    return {
        "corpus": corpus_id,
        "fold": int(fold_id),
        "config_id": config["id"],
        "family": config["family"],
        "kind": config["kind"],
        "codec": config["codec"],
        "base_bits": int(config["base_bits"]),
        "residual_bits": int(config["residual_bits"]),
        "transform": transform_id,
        "train": int(train.shape[0]),
        "queries": int(queries.shape[0]),
        "dim": dim,
        "k": int(truth.shape[1]),
        "bytes_code": bytes_code,
        "bytes_code_mean": round(mean_bytes, 4),
        "bytes_code_min": min_bytes,
        "bytes_code_max": max_bytes,
        "bytes_code_fixed": bool(config["kind"] == "uniform"),
        "compression_vs_float32": round((dim * 4) / mean_bytes, 6),
        "mse": round(mse, 15),
        "mean_error_norm": round(float(np.mean(norms)), 12),
        "max_error_norm": round(float(np.max(norms)), 12),
        "fit_ms": round(fit_ms, 4),
        "encode_ms": round(encode_ms, 4),
        "decode_ms": round(decode_ms, 4),
        "distance_ms": round(distance_ms, 4),
        "recall_at_1": round(counts["top1_hits"] / n_queries, 9),
        "recall_at_10": round(counts["top10_hits"] / (n_queries * k), 9),
        "exact_set_rate": round(counts["zero_miss_queries"] / n_queries, 9),
        "exact_order_rate": round(counts["exact_order_queries"] / n_queries, 9),
        **counts,
    }


def _aggregate_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n_queries = sum(int(row["n_queries"]) for row in rows)
    n_train = sum(int(row["train"]) for row in rows)
    k = int(rows[0]["k"])
    hits = sum(int(row["top10_hits"]) for row in rows)
    top1 = sum(int(row["top1_hits"]) for row in rows)
    zero = sum(int(row["zero_miss_queries"]) for row in rows)
    missed = sum(int(row["missed_queries"]) for row in rows)
    missed_neighbors = sum(int(row["missed_neighbors"]) for row in rows)
    exact = sum(int(row["exact_order_queries"]) for row in rows)
    failures = sum(int(row["exact_order_failures"]) for row in rows)

    def weighted(field: str, weight_field: str) -> float:
        total = sum(int(row[weight_field]) for row in rows)
        if total <= 0:
            return 0.0
        return sum(
            float(row[field]) * int(row[weight_field]) for row in rows
        ) / total

    mean_mse = weighted("mse", "n_queries")
    mean_error = weighted("mean_error_norm", "n_queries")
    mean_bytes = weighted("bytes_code_mean", "train")
    first = rows[0]
    return {
        "config_id": first["config_id"],
        "family": first["family"],
        "kind": first["kind"],
        "codec": first["codec"],
        "base_bits": int(first["base_bits"]),
        "residual_bits": int(first["residual_bits"]),
        "transform": first["transform"],
        "n_queries": int(n_queries),
        "n_rows": len(rows),
        "n_train_rows": int(n_train),
        "k": k,
        "bytes_code": (
            int(round(mean_bytes))
            if first["kind"] == "uniform"
            else round(mean_bytes, 4)
        ),
        "bytes_code_mean": round(mean_bytes, 4),
        "bytes_code_min": min(int(row["bytes_code_min"]) for row in rows),
        "bytes_code_max": max(int(row["bytes_code_max"]) for row in rows),
        "bytes_code_fixed": bool(first["bytes_code_fixed"]),
        "compression_vs_float32": round(
            (int(first["dim"]) * 4) / mean_bytes, 6
        ),
        "mse": round(mean_mse, 15),
        "mean_error_norm": round(mean_error, 12),
        "max_error_norm": round(
            max(float(row["max_error_norm"]) for row in rows), 12
        ),
        "recall_at_1": round(top1 / n_queries, 9) if n_queries else None,
        "recall_at_10": round(hits / (n_queries * k), 9) if n_queries else None,
        "zero_miss_queries": int(zero),
        "zero_miss_rate": round(zero / n_queries, 9) if n_queries else None,
        "exact_set_rate": round(zero / n_queries, 9) if n_queries else None,
        "missed_queries": int(missed),
        "missed_query_rate": round(missed / n_queries, 9) if n_queries else None,
        "missed_query_upper_95": round(
            clopper_pearson_upper(missed, n_queries), 12
        ),
        "missed_neighbors": int(missed_neighbors),
        "exact_order_queries": int(exact),
        "exact_order_rate": round(exact / n_queries, 9) if n_queries else None,
        "exact_order_failures": int(failures),
        "exact_order_failure_upper_95": round(
            clopper_pearson_upper(failures, n_queries), 12
        ),
        "fit_ms_sum": round(sum(float(row["fit_ms"]) for row in rows), 4),
        "encode_ms_sum": round(sum(float(row["encode_ms"]) for row in rows), 4),
        "decode_ms_sum": round(sum(float(row["decode_ms"]) for row in rows), 4),
        "distance_ms_sum": round(
            sum(float(row["distance_ms"]) for row in rows), 4
        ),
    }


def _compact(row: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "config_id",
        "family",
        "kind",
        "codec",
        "base_bits",
        "residual_bits",
        "transform",
        "bytes_code",
        "bytes_code_mean",
        "bytes_code_min",
        "bytes_code_max",
        "bytes_code_fixed",
        "n_queries",
        "recall_at_1",
        "recall_at_10",
        "zero_miss_queries",
        "missed_queries",
        "missed_query_rate",
        "exact_order_queries",
        "exact_order_rate",
        "exact_order_failures",
        "mse",
    )
    return {key: row[key] for key in keys if key in row}


def _row_sort_accuracy(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        int(row["exact_order_failures"]),
        int(row["missed_queries"]),
        float(row["bytes_code_mean"]),
        int(row["n_queries"]) * -1,
        row["config_id"],
        row["transform"],
    )


def _row_sort_bytes(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        float(row["bytes_code_mean"]),
        int(row["exact_order_failures"]),
        int(row["missed_queries"]),
        row["config_id"],
        row["transform"],
    )


def _meets_threshold(row: dict[str, Any], threshold: float) -> bool:
    n = int(row["n_queries"])
    exact = int(row["exact_order_queries"])
    if n <= 0:
        return False
    # Avoid float rounding at the exact threshold boundary.
    scaled = exact * 10_000
    required = int(round(threshold * 10_000)) * n
    return scaled >= required


def _minimal_under(
    rows: list[dict[str, Any]], predicate
) -> dict[str, Any] | None:
    candidates = [row for row in rows if predicate(row)]
    if not candidates:
        return None
    return _compact(min(candidates, key=_row_sort_bytes))


def _hadamard_summary(
    scope_rows: dict[str, dict[str, dict[str, Any]]],
    configs: tuple[dict[str, Any], ...],
) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for config in configs:
        if config["kind"] != "uniform":
            continue
        cid = config["id"]
        rows = scope_rows.get(cid, {})
        baseline = rows.get("identity")
        if baseline is None:
            continue
        hadamard_rows = {
            tid: row for tid, row in rows.items() if tid != "identity"
        }
        improved: list[str] = []
        tied: list[str] = []
        worse: list[str] = []
        mse_improved: list[str] = []
        entries: dict[str, Any] = {}
        for tid, row in sorted(hadamard_rows.items()):
            delta_failures = int(row["exact_order_failures"]) - int(
                baseline["exact_order_failures"]
            )
            delta_missed = int(row["missed_queries"]) - int(
                baseline["missed_queries"]
            )
            delta_rate = (
                float(row["exact_order_rate"])
                - float(baseline["exact_order_rate"])
            )
            mse_ratio = (
                float(row["mse"]) / float(baseline["mse"])
                if float(baseline["mse"]) > 0
                else None
            )
            if delta_failures < 0:
                improved.append(tid)
            elif delta_failures == 0:
                tied.append(tid)
            else:
                worse.append(tid)
            if float(row["mse"]) < float(baseline["mse"]):
                mse_improved.append(tid)
            entries[tid] = {
                **compact_for_hadamard(row),
                "exact_order_failures_delta": int(delta_failures),
                "missed_queries_delta": int(delta_missed),
                "exact_order_rate_delta": round(float(delta_rate), 9),
                "mse_ratio_vs_identity": (
                    None if mse_ratio is None else round(float(mse_ratio), 9)
                ),
            }
        best_tid = (
            min(
                rows,
                key=lambda tid: (
                    int(rows[tid]["exact_order_failures"]),
                    int(rows[tid]["missed_queries"]),
                    float(rows[tid]["mse"]),
                    float(rows[tid]["bytes_code_mean"]),
                    tid,
                ),
            )
            if rows
            else None
        )
        best_mse_tid = (
            min(
                hadamard_rows,
                key=lambda tid: (
                    float(hadamard_rows[tid]["mse"]),
                    int(hadamard_rows[tid]["exact_order_failures"]),
                    int(hadamard_rows[tid]["missed_queries"]),
                    tid,
                ),
            )
            if hadamard_rows
            else None
        )
        summary[cid] = {
            "identity": compact_for_hadamard(baseline),
            "best_transform": (
                compact_for_hadamard(rows[best_tid])
                if best_tid is not None
                else None
            ),
            "best_hadamard_by_mse": (
                compact_for_hadamard(hadamard_rows[best_mse_tid])
                if best_mse_tid is not None
                else None
            ),
            "hadamard_count": len(hadamard_rows),
            "hadamard_transforms": entries,
            "hadamard_improved_exact_order": sorted(improved),
            "hadamard_tied_exact_order": sorted(tied),
            "hadamard_worse_exact_order": sorted(worse),
            "hadamard_mse_improved": sorted(mse_improved),
        }
    return summary


def compact_for_hadamard(row: dict[str, Any]) -> dict[str, Any]:
    """Compact row plus identity/baseline comparison fields."""
    return {
        **_compact(row),
        "exact_order_failures": int(row["exact_order_failures"]),
        "exact_order_queries": int(row["exact_order_queries"]),
        "exact_order_rate": float(row["exact_order_rate"]),
        "missed_queries": int(row["missed_queries"]),
        "mse": float(row["mse"]),
    }


def _block_width_entries(
    scope_rows: dict[str, dict[str, dict[str, Any]]],
    configs: tuple[dict[str, Any], ...],
) -> list[dict[str, Any]]:
    uniform_r16 = {
        config["codec"]: config["id"]
        for config in configs
        if config["kind"] == "uniform"
        and int(config["residual_bits"]) == 16
    }
    scalar_r16_id = uniform_r16.get("packed-residual-e8-hp")
    e8_r16_id = uniform_r16.get("packed-residual-e8-e8")
    scalar_refs = scope_rows.get(scalar_r16_id, {}) if scalar_r16_id else {}
    e8_refs = scope_rows.get(e8_r16_id, {}) if e8_r16_id else {}
    entries: list[dict[str, Any]] = []
    for config in configs:
        if config["kind"] != "block_width":
            continue
        for tid, row in sorted(scope_rows.get(config["id"], {}).items()):
            scalar_ref = scalar_refs.get(tid)
            e8_ref = e8_refs.get(tid)
            ref_min_bytes = min(
                [
                    float(ref["bytes_code_mean"])
                    for ref in (scalar_ref, e8_ref)
                    if ref is not None
                ],
                default=None,
            )
            entry = {
                **compact_for_hadamard(row),
                "config_id": config["id"],
                "target_avg_bits": int(config["target_avg_bits"]),
                "target_bits": int(config["target_bits"]),
                "uniform_scalar_r16_bytes": (
                    None
                    if scalar_ref is None
                    else float(scalar_ref["bytes_code_mean"])
                ),
                "uniform_e8_r16_bytes": (
                    None
                    if e8_ref is None
                    else float(e8_ref["bytes_code_mean"])
                ),
                "uniform_scalar_r16_exact_order_failures": (
                    None
                    if scalar_ref is None
                    else int(scalar_ref["exact_order_failures"])
                ),
                "uniform_e8_r16_exact_order_failures": (
                    None
                    if e8_ref is None
                    else int(e8_ref["exact_order_failures"])
                ),
                "uniform_scalar_r16_exact_order_rate": (
                    None
                    if scalar_ref is None
                    else float(scalar_ref["exact_order_rate"])
                ),
                "uniform_e8_r16_exact_order_rate": (
                    None
                    if e8_ref is None
                    else float(e8_ref["exact_order_rate"])
                ),
                "beats_uniform_r16_bytes": bool(
                    ref_min_bytes is not None
                    and float(row["bytes_code_mean"]) < ref_min_bytes - 1e-9
                ),
            }
            entries.append(entry)
    entries.sort(key=_row_sort_bytes)
    return entries


def _block_width_summary(
    scope_rows: dict[str, dict[str, dict[str, Any]]],
    configs: tuple[dict[str, Any], ...],
) -> dict[str, Any]:
    entries = _block_width_entries(scope_rows, configs)
    scalar_refs = [
        row
        for config in configs
        if config["kind"] == "uniform"
        and config["codec"] == "packed-residual-e8-hp"
        and int(config["residual_bits"]) == 16
        for row in scope_rows.get(config["id"], {}).values()
    ]
    e8_refs = [
        row
        for config in configs
        if config["kind"] == "uniform"
        and config["codec"] == "packed-residual-e8-e8"
        and int(config["residual_bits"]) == 16
        for row in scope_rows.get(config["id"], {}).values()
    ]
    scalar_ref = min(scalar_refs, key=_row_sort_bytes) if scalar_refs else None
    e8_ref = min(e8_refs, key=_row_sort_bytes) if e8_refs else None
    summary: dict[str, Any] = {
        "entries": entries,
        "minimal_bytes_zero_miss": _minimal_under(
            entries, lambda row: int(row["missed_queries"]) == 0
        ),
        "minimal_bytes_exact_order": _minimal_under(
            entries, lambda row: int(row["exact_order_failures"]) == 0
        ),
        "minimal_bytes_999_exact_order": _minimal_under(
            entries, lambda row: _meets_threshold(row, 0.999)
        ),
        "minimal_bytes_9999_exact_order": _minimal_under(
            entries, lambda row: _meets_threshold(row, 0.9999)
        ),
        "best_by_exact_order": (
            _compact(min(entries, key=_row_sort_accuracy)) if entries else None
        ),
        "best_by_bytes": entries[0] if entries else None,
        "uniform_scalar_r16_reference": (
            compact_for_hadamard(scalar_ref) if scalar_ref is not None else None
        ),
        "uniform_e8_r16_reference": (
            compact_for_hadamard(e8_ref) if e8_ref is not None else None
        ),
        "beats_uniform_r16_bytes_and_zero_miss": any(
            row["beats_uniform_r16_bytes"] and int(row["missed_queries"]) == 0
            for row in entries
        ),
        "beats_uniform_r16_bytes_and_exact_order": any(
            row["beats_uniform_r16_bytes"]
            and int(row["exact_order_failures"]) == 0
            for row in entries
        ),
        "beats_uniform_r16_bytes_and_999_exact_order": any(
            row["beats_uniform_r16_bytes"]
            and _meets_threshold(row, 0.999)
            for row in entries
        ),
    }
    return summary


def _all_scope_rows(
    scope_rows: dict[str, dict[str, dict[str, Any]]]
) -> list[dict[str, Any]]:
    return [
        row
        for transform_rows in scope_rows.values()
        for row in transform_rows.values()
    ]


def _frontier(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_bytes = sorted(rows, key=_row_sort_bytes)
    frontier_exact: list[dict[str, Any]] = []
    best_failures = None
    for row in by_bytes:
        failures = int(row["exact_order_failures"])
        if best_failures is None or failures < best_failures:
            frontier_exact.append(compact_for_hadamard(row))
            best_failures = failures
    frontier_zero: list[dict[str, Any]] = []
    best_missed: int | None = None
    for row in by_bytes:
        missed = int(row["missed_queries"])
        if best_missed is None or missed < best_missed:
            frontier_zero.append(compact_for_hadamard(row))
            best_missed = missed
    return {
        "minimal_bytes_zero_miss": _minimal_under(
            rows, lambda row: int(row["missed_queries"]) == 0
        ),
        "minimal_bytes_exact_order": _minimal_under(
            rows, lambda row: int(row["exact_order_failures"]) == 0
        ),
        "minimal_bytes_999_exact_order": _minimal_under(
            rows, lambda row: _meets_threshold(row, 0.999)
        ),
        "minimal_bytes_9999_exact_order": _minimal_under(
            rows, lambda row: _meets_threshold(row, 0.9999)
        ),
        "shelf_exact_order": frontier_exact,
        "shelf_zero_miss": frontier_zero,
    }


def _build_findings(
    overall: dict[str, dict[str, dict[str, Any]]],
    by_corpus: dict[str, dict[str, dict[str, dict[str, Any]]]],
    corpora_data: dict[str, Any],
    configs: tuple[dict[str, Any], ...],
) -> dict[str, Any]:
    hadamard = {
        "overall": _hadamard_summary(overall, configs),
        "per_corpus": {
            corpus_id: _hadamard_summary(by_corpus[corpus_id], configs)
            for corpus_id in corpora_data
        },
    }
    block_width = {
        "overall": _block_width_summary(overall, configs),
        "per_corpus": {
            corpus_id: _block_width_summary(by_corpus[corpus_id], configs)
            for corpus_id in corpora_data
        },
    }
    all_rows = _all_scope_rows(overall)
    frontier = _frontier(all_rows)
    uniform_rows = [row for row in all_rows if row["kind"] == "uniform"]
    uniform_frontier = _frontier(uniform_rows)
    block_vs_uniform: dict[str, Any] = {}
    for label, field in (
        ("zero_miss", "minimal_bytes_zero_miss"),
        ("exact_order", "minimal_bytes_exact_order"),
        ("999_exact_order", "minimal_bytes_999_exact_order"),
        ("9999_exact_order", "minimal_bytes_9999_exact_order"),
    ):
        block_row = block_width["overall"].get(field)
        uniform_row = uniform_frontier.get(field)
        if block_row is None:
            comparison = (
                "both_missing" if uniform_row is None else "block_missing"
            )
        elif uniform_row is None:
            comparison = "uniform_missing"
        else:
            block_bytes = float(block_row["bytes_code_mean"])
            uniform_bytes = float(uniform_row["bytes_code_mean"])
            if block_bytes < uniform_bytes - 1e-9:
                comparison = "block_lower_bytes"
            elif block_bytes > uniform_bytes + 1e-9:
                comparison = "uniform_lower_bytes"
            else:
                comparison = "tie_bytes"
        block_vs_uniform[label] = {
            "block_width_best": block_row,
            "uniform_best": uniform_row,
            "comparison": comparison,
        }

    per_corpus: dict[str, Any] = {}
    for corpus_id in corpora_data:
        rows = _all_scope_rows(by_corpus[corpus_id])
        if not rows:
            continue
        identity_rows = [r for r in rows if r["transform"] == "identity"]
        hadamard_rows = [r for r in rows if r["transform"] != "identity"]
        block_rows = [
            r for r in _block_width_entries(by_corpus[corpus_id], configs)
        ]
        corpus_frontier = _frontier(rows)
        per_corpus[corpus_id] = {
            "queries": (
                int(rows[0]["n_queries"])
                if rows
                else 0
            ),
            "best_by_exact_order": (
                _compact(min(rows, key=_row_sort_accuracy)) if rows else None
            ),
            "best_identity": (
                _compact(min(identity_rows, key=_row_sort_accuracy))
                if identity_rows
                else None
            ),
            "best_hadamard": (
                _compact(min(hadamard_rows, key=_row_sort_accuracy))
                if hadamard_rows
                else None
            ),
            "best_block_width": (
                _compact(min(block_rows, key=_row_sort_accuracy))
                if block_rows
                else None
            ),
            "block_width": block_width["per_corpus"][corpus_id],
            "frontier": corpus_frontier,
        }

    improved_configs: dict[str, Any] = {}
    for cid, summary in hadamard["overall"].items():
        identity = summary["identity"]
        best = summary["best_transform"]
        if best is None:
            continue
        improved_configs[cid] = {
            "identity_exact_order_failures": int(
                identity["exact_order_failures"]
            ),
            "best_exact_order_failures": int(best["exact_order_failures"]),
            "failure_reduction": int(identity["exact_order_failures"])
            - int(best["exact_order_failures"]),
            "best_transform": best["transform"],
            "improved_seeds": summary["hadamard_improved_exact_order"],
            "tied_seeds": summary["hadamard_tied_exact_order"],
            "worse_seeds": summary["hadamard_worse_exact_order"],
            "mse_improved_seeds": summary["hadamard_mse_improved"],
            "identity_mse": float(identity["mse"]),
            "best_mse": min(
                float(entry["mse"])
                for entry in summary["hadamard_transforms"].values()
            )
            if summary["hadamard_transforms"]
            else float(identity["mse"]),
        }

    return {
        "hadamard_effect": hadamard,
        "block_width": block_width,
        "block_width_vs_uniform_ladder": block_vs_uniform,
        "byte_frontier": frontier,
        "best_overall_by_exact_order": (
            _compact(min(all_rows, key=_row_sort_accuracy)) if all_rows else None
        ),
        "best_overall_by_bytes_zero_miss": frontier[
            "minimal_bytes_zero_miss"
        ],
        "best_overall_by_bytes_exact_order": frontier[
            "minimal_bytes_exact_order"
        ],
        "uniform_hadamard_config_summary": improved_configs,
        "per_corpus": per_corpus,
    }


def _format_bytes(value: int | float) -> str:
    if isinstance(value, float) and not value.is_integer():
        return f"{value:.2f}"
    return f"{int(round(value))}"


def _compact_text(entry: dict[str, Any] | None) -> str:
    if entry is None:
        return "none"
    transform = entry.get("transform")
    suffix = f" [{transform}]" if transform and transform != "identity" else ""
    return (
        f"`{entry['config_id']}`{suffix} at "
        f"{_format_bytes(entry.get('bytes_code_mean', entry['bytes_code']))} B"
    )


def _render_report(receipt: dict[str, Any]) -> str:
    findings = receipt["findings"]
    hadamard = findings["hadamard_effect"]["overall"]
    block = findings["block_width"]["overall"]
    frontier = findings["byte_frontier"]
    lines: list[str] = []
    lines.append(
        "# T277-CORE-JB37J - High-recall Hadamard mixing and per-block widths"
    )
    lines.append("")
    lines.append(f"Schema: `{receipt['schema']}`")
    lines.append("")
    lines.append(f"Task key: `{receipt['task_key']}`")
    lines.append("")
    lines.append(f"Generated: {receipt['generated_at']}")
    lines.append("")
    lines.append(f"Command: `{receipt['command']}`")
    lines.append("")
    lines.append(f"Elapsed: {receipt['elapsed_seconds']:.2f} s")
    lines.append("")
    lines.append("## Question")
    lines.append("")
    lines.append(
        "Can the seeded Hadamard mixing transform improve the high-recall "
        "residual-E8 codecs at fixed bytes, and can an experiment-only "
        "per-block residual width prototype reach near-exact top-10 order "
        "with fewer average bytes than uniform 6+16 (181 B scalar / 182 B E8 "
        "residual)?"
    )
    lines.append("")
    lines.append("## Method")
    lines.append("")
    corpora_text = ", ".join(receipt["corpora"])
    lines.append(
        "- Corpora and disjoint query folds follow T272: 20 Newsgroups LSA "
        "64D, standardized sklearn digits 64D, repository Markdown "
        "TF-IDF/SVD 64D, and a 16-cluster Gaussian control. This receipt "
        f"includes {corpora_text}; each config/transform sees "
        f"{receipt['queries_per_config']:,} pooled unique queries in this run. "
        "Truth uses exact squared L2 with stable tie order by training row "
        "index; queries stay unquantized."
    )
    lines.append(
        "- The same orthogonal transform is applied to training rows and "
        "queries before fit, encode, and search. Truth stays original-space "
        "exact squared L2; Hadamard inverse roundtrip error is recorded per "
        "corpus/transform in Corpus details."
    )
    transform_text = ", ".join(
        f"`{item['id']}`" for item in receipt["transforms"]
    )
    lines.append(f"- Transforms: {transform_text}.")
    lines.append(
        "- Uniform configs: shipped `packed-residual-e8-hp` (scalar residual) "
        "and `packed-residual-e8-e8` (E8 lattice residual), base 6 bits, "
        "residual bits 8/10/12/14/16. Fixed code bytes at 64D: 117/133/149/"
        "165/181 B and 118/134/150/166/182 B."
    )
    lines.append(
        "- Block-width prototype: 6-bit E8 base (49 B) plus one scalar "
        "residual per coordinate with a per-8D-block width from "
        f"{list(BLOCK_WIDTHS)}; a 3-bit width header per block (3 B at 64D), "
        "one shared upward-rounded float32 scale (4 B), and `width_b` residual "
        "bytes per 8D block. Average code bytes = "
        "`base_nbytes + header_nbytes + scale_bytes + sum(width_b)`. Target "
        "average residual widths are 10/12/13/14/15 bits per coordinate; each "
        "vector chooses widths greedily to reduce the maximum block "
        "residual-to-range ratio within its bit target. This is an "
        "experiment-only prototype, not a product codec."
    )
    lines.append(
        "- Metrics: exact ordered top-10 equality, exact-order failures, "
        "missed queries (at least one true top-10 partner absent), set "
        "recall@10, recall@1, reconstruction MSE, reconstruction error norm, "
        "and average/min/max code bytes. Timings are single-run indicative "
        "measurements."
    )
    lines.append("")
    lines.append("## Results")
    lines.append("")
    lines.append("### Hadamard effect on uniform high-recall codecs")
    lines.append("")
    lines.append(
        "| config | code B | identity fail | identity missed | best "
        "transform | best fail | best missed | improved/equal/worse seeds | "
        "MSE improved seeds |"
    )
    lines.append("| --- | ---: | ---: | ---: | --- | ---: | ---: | --- | --- |")
    for config in receipt["configs"]:
        if config["kind"] != "uniform":
            continue
        cid = config["id"]
        summary = hadamard.get(cid)
        if summary is None:
            continue
        identity = summary["identity"]
        best = summary["best_transform"] or identity
        lines.append(
            f"| `{cid}` | {config['bytes_code_fixed']} | "
            f"{identity['exact_order_failures']} | "
            f"{identity['missed_queries']} | "
            f"`{best['transform']}` | {best['exact_order_failures']} | "
            f"{best['missed_queries']} | "
            f"{len(summary['hadamard_improved_exact_order'])}/"
            f"{len(summary['hadamard_tied_exact_order'])}/"
            f"{len(summary['hadamard_worse_exact_order'])} | "
            f"{len(summary['hadamard_mse_improved'])}/"
            f"{summary['hadamard_count']} |"
        )
    lines.append("")
    lines.append("### Block-width prototype")
    lines.append("")
    lines.append(
        "| config | target avg bits | transform | mean B | min/max B | "
        "exact order | exact fail | missed | MSE | scalar r16 fail | "
        "E8 r16 fail |"
    )
    lines.append(
        "| --- | ---: | --- | ---: | --- | ---: | ---: | ---: | ---: | "
        "---: | ---: |"
    )
    for entry in block["entries"]:
        scalar_fail = entry["uniform_scalar_r16_exact_order_failures"]
        e8_fail = entry["uniform_e8_r16_exact_order_failures"]
        lines.append(
            f"| `{entry['config_id']}` | {entry['target_avg_bits']} | "
            f"`{entry['transform']}` | "
            f"{_format_bytes(entry['bytes_code_mean'])} | "
            f"{entry['bytes_code_min']}/{entry['bytes_code_max']} | "
            f"{entry['exact_order_queries']}/{entry['n_queries']} | "
            f"{entry['exact_order_failures']} | {entry['missed_queries']} | "
            f"{entry['mse']:.3e} | "
            f"{'n/a' if scalar_fail is None else scalar_fail} | "
            f"{'n/a' if e8_fail is None else e8_fail} |"
        )
    lines.append("")
    lines.append("### Byte and accuracy frontier")
    lines.append("")
    lines.append(
        "- Overall smallest bytes with zero missed top-10 queries: "
        f"{_compact_text(frontier['minimal_bytes_zero_miss'])}."
    )
    lines.append(
        "- Overall smallest bytes with exact ordered top-10 on all queries: "
        f"{_compact_text(frontier['minimal_bytes_exact_order'])}."
    )
    lines.append(
        "- Overall smallest bytes with >=99.9% exact ordered top-10: "
        f"{_compact_text(frontier['minimal_bytes_999_exact_order'])}; "
        ">=99.99%: "
        f"{_compact_text(frontier['minimal_bytes_9999_exact_order'])}."
    )
    lines.append(
        "- Block-width prototype smallest mean bytes: zero missed: "
        f"{_compact_text(block['minimal_bytes_zero_miss'])}; exact ordered: "
        f"{_compact_text(block['minimal_bytes_exact_order'])}; >=99.9% exact "
        "ordered: "
        f"{_compact_text(block['minimal_bytes_999_exact_order'])}."
    )
    lines.append("")
    lines.append(
        "| scope | exact-order shelf (bytes, config, transform) | "
        "exact failures | missed | mean bytes |"
    )
    lines.append("| --- | --- | ---: | ---: | ---: |")
    for entry in frontier["shelf_exact_order"]:
        lines.append(
            f"| overall | `{entry['config_id']}` / `{entry['transform']}` | "
            f"{entry['exact_order_failures']} | {entry['missed_queries']} | "
            f"{_format_bytes(entry['bytes_code_mean'])} |"
        )
    lines.append("")
    lines.append("### Per-corpus summary")
    lines.append("")
    lines.append(
        "| corpus | queries | best identity | best Hadamard | "
        "best block-width | block exact-order min B |"
    )
    lines.append("| --- | ---: | --- | --- | --- | --- |")
    for corpus_id in receipt["corpora"]:
        summary = findings["per_corpus"].get(corpus_id)
        if summary is None:
            continue
        best_block = summary["best_block_width"]
        block_exact = summary["block_width"]["minimal_bytes_exact_order"]
        lines.append(
            f"| {corpus_id} | {summary['queries']:,} | "
            f"{_compact_text(summary['best_identity'])} | "
            f"{_compact_text(summary['best_hadamard'])} | "
            f"{_compact_text(best_block)} | "
            f"{_compact_text(block_exact)} |"
        )
    lines.append("")
    lines.append("## Findings")
    lines.append("")
    improved = findings["uniform_hadamard_config_summary"]
    improved_cfgs = sorted(
        cid for cid, item in improved.items() if item["improved_seeds"]
    )
    no_improve = sorted(
        cid for cid, item in improved.items() if not item["improved_seeds"]
    )
    tied_cfgs = sorted(
        cid for cid in no_improve if improved[cid]["tied_seeds"]
    )
    worse_only_cfgs = sorted(
        cid for cid in no_improve if not improved[cid]["tied_seeds"]
    )
    regression_cfgs = sorted(
        cid for cid, item in improved.items() if item["worse_seeds"]
    )
    if improved:
        mse_improved_count = sum(
            1 for item in improved.values() if item["mse_improved_seeds"]
        )
        lines.append(
            "- Uniform high-recall configs: at least one Hadamard seed reduced "
            f"exact-order failures on {len(improved_cfgs)} of {len(improved)} "
            f"configs; {len(tied_cfgs)} had a seed tie identity; "
            f"{len(worse_only_cfgs)} had only worse seeds. "
            f"{mse_improved_count} of {len(improved)} configs had at least one "
            "seed with lower MSE than identity."
        )
        if regression_cfgs:
            regression_word = (
                "config" if len(regression_cfgs) == 1 else "configs"
            )
            lines.append(
                "- Hadamard seeds increased exact-order failures on at least "
                f"one seed for {len(regression_cfgs)} {regression_word}: "
                + ", ".join(f"`{cid}`" for cid in regression_cfgs)
                + ". No single seed wins everywhere."
            )
        for cid in improved_cfgs:
            item = improved[cid]
            lines.append(
                f"- `{cid}`: best seed `{item['best_transform']}` cut "
                f"exact-order failures {item['identity_exact_order_failures']} "
                f"-> {item['best_exact_order_failures']} "
                f"(-{item['failure_reduction']}); improved seeds: "
                f"{', '.join(item['improved_seeds']) or 'none'}."
            )
    scalar_ref = block.get("uniform_scalar_r16_reference")
    e8_ref = block.get("uniform_e8_r16_reference")
    lines.append(
        "- Block-width prototype minimal mean bytes: zero missed "
        f"{_compact_text(block['minimal_bytes_zero_miss'])}; overall exact "
        f"ordered {_compact_text(block['minimal_bytes_exact_order'])}; "
        ">=99.9% exact ordered "
        f"{_compact_text(block['minimal_bytes_999_exact_order'])}."
    )
    ref_text = (
        f"uniform r16 reference bytes: scalar "
        f"{_format_bytes(scalar_ref['bytes_code_mean']) if scalar_ref else 'n/a'} B, "
        f"E8 {_format_bytes(e8_ref['bytes_code_mean']) if e8_ref else 'n/a'} B"
    )
    lines.append(
        f"- Block-width comparison ({ref_text}): beats uniform r16 bytes "
        "with zero missed queries: "
        f"{'yes' if block['beats_uniform_r16_bytes_and_zero_miss'] else 'no'}; "
        "with exact ordered top-10: "
        f"{'yes' if block['beats_uniform_r16_bytes_and_exact_order'] else 'no'}; "
        "with >=99.9% exact order: "
        f"{'yes' if block['beats_uniform_r16_bytes_and_999_exact_order'] else 'no'}."
    )
    block_vs_uniform = findings.get("block_width_vs_uniform_ladder", {})
    if block_vs_uniform:
        lines.append("- Block-width vs uniform ladder at matched thresholds:")

        def _row_brief(row: dict[str, Any] | None) -> str:
            if row is None:
                return "none"
            return (
                f"{_compact_text(row)} "
                f"({row['exact_order_failures']} fail, "
                f"{row['missed_queries']} missed)"
            )

        for label, key in (
            ("exact ordered top-10", "exact_order"),
            ("zero missed queries", "zero_miss"),
            (">=99.9% exact order", "999_exact_order"),
            (">=99.99% exact order", "9999_exact_order"),
        ):
            item = block_vs_uniform.get(key)
            if item is None:
                continue
            lines.append(
                f"  - {label}: block-width "
                f"{_row_brief(item['block_width_best'])}; best uniform "
                f"{_row_brief(item['uniform_best'])}."
            )
    best_exact = findings.get("best_overall_by_exact_order")
    if best_exact is not None:
        lines.append(
            "- Best overall row by exact order and bytes: "
            f"`{best_exact['config_id']}` / `{best_exact['transform']}` at "
            f"{_format_bytes(best_exact['bytes_code_mean'])} B with "
            f"{best_exact['exact_order_failures']} exact-order failures and "
            f"{best_exact['missed_queries']} missed queries."
        )
    lines.append("")
    lines.append("## Corpus details")
    lines.append("")
    for corpus_id, corpus in receipt["corpora"].items():
        checks = ", ".join(
            f"`{tid}` {item['inverse_max_abs_error']:.2e}"
            for tid, item in sorted(corpus["transform_checks"].items())
        )
        lines.append(
            f"- **{corpus_id}**: {corpus['description']}; full documents "
            f"{corpus['full_documents']:,}; folds "
            + ", ".join(
                f"{fold['train']} train/{fold['queries']} queries"
                for fold in corpus["folds"]
            )
            + f"; corpus hash `{corpus['corpus_sha256'][:12]}...`; "
            f"transform inverse max abs error: {checks}."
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
        "PYTHONPATH=. python3 -m pytest -q "
        "tests/test_mixing_width_core.py "
        "tests/test_high_recall_mixing_widths.py"
    )
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def _caveats() -> list[str]:
    return [
        "The block-width lane is an experiment-only prototype in this harness with a scalar residual, a 3-bit width header per 8D block, one shared upward-rounded float32 scale per vector, and fixed 6-bit E8 base codes. It is not a product codec, has no native kernel, and does not change existing lanes, defaults, codecs, or snapshot formats.",
        "Block-width byte means are measured across encoded training rows per fold; per-vector code length varies with the chosen widths. Base E8 fit metadata (center/scale) is excluded from bytes, matching T272/T275.",
        "The prototype block-width allocator greedily reduces the maximum block residual-to-range ratio within each vector's bit target. Other rate-distortion allocators, per-block scales, odd bit widths, and E8 lattice residual block widths were not tested.",
        "Hadamard is an orthogonal seeded FWHT already in mycelium/store/transforms.py. The same transform is applied to training rows and queries; truth remains original-space exact squared L2. Inverse roundtrip error is recorded per corpus/transform.",
        "Queries are unquantized and search is an exhaustive flat scan. Approximate index probe errors (for example e8pq/e8ivf candidate pruning) are not covered.",
        "Finite holdouts cannot prove universal exactness or a one-in-a-trillion miss rate. Exact-order results depend on near-tie margins, and a wider code or a transform can move a near-tie boundary either way.",
        "Pooled rates mix four corpora with different difficulty and embedding types; use the per-corpus results when reasoning about one target workload.",
        "20 Newsgroups and repository-text embeddings are 64D TF-IDF/SVD LSA representations, not neural embeddings; results should be rechecked on target embeddings.",
        "Corpora, folds, and loaders are shared with T272/T275/T276. T272 used 10,985 non-zero 20 Newsgroups rows and 1,912 repo-text chunks; this run uses the current loader counts shown in Corpus details. Repository Markdown is read from the working tree, including labs/TASKS.md, but each paragraph is capped at 900 characters; the T277 task row falls beyond that cap inside the large TASKS table, so it does not change the chunk set. All configs and transforms in this receipt share the same current folds and truth.",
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

    configs = CONFIGS
    transform_specs = build_transform_specs(fast=fast)
    configs_by_id = {config["id"]: config for config in configs}

    corpora_data: dict[str, Any] = {}
    results: list[dict[str, Any]] = []
    for name in names:
        corpus = _CORPUS_LOADERS[name](fast)
        corpus_id = corpus["id"]
        dim = int(corpus["dim"])
        fold_meta: list[dict[str, Any]] = []
        margins: list[dict[str, Any]] = []
        transform_checks: dict[str, dict[str, Any]] = {
            spec["id"]: {
                "inverse_max_abs_error": 0.0,
                "n_queries": 0,
                "kind": spec["kind"],
                "seed": int(spec["seed"]),
            }
            for spec in transform_specs
        }
        for fold in corpus["folds"]:
            fold_meta.append(fold["meta"])
            margins.append(fold["margins"])
            train = np.asarray(fold["train"], dtype=float)
            queries = np.asarray(fold["queries"], dtype=float)
            truth = np.asarray(fold["truth"], dtype=np.int64)
            cached: dict[str, tuple[np.ndarray, np.ndarray]] = {}
            for spec in transform_specs:
                transform = make_transform(spec, dim)
                transformed_train = np.asarray(
                    transform.forward(train), dtype=float
                )
                transformed_queries = np.asarray(
                    transform.forward(queries), dtype=float
                )
                roundtrip = np.asarray(
                    transform.inverse(transformed_queries), dtype=float
                )
                error = (
                    float(np.max(np.abs(roundtrip - queries)))
                    if queries.size
                    else 0.0
                )
                check = transform_checks[spec["id"]]
                check["inverse_max_abs_error"] = round(
                    max(float(check["inverse_max_abs_error"]), error), 15
                )
                check["n_queries"] = int(check["n_queries"]) + int(
                    len(queries)
                )
                cached[spec["id"]] = (transformed_train, transformed_queries)

            for config in configs:
                for spec in transform_specs:
                    transformed_train, transformed_queries = cached[
                        spec["id"]
                    ]
                    results.append(
                        _record_result(
                            corpus_id,
                            int(fold["fold"]),
                            config,
                            spec["id"],
                            train,
                            queries,
                            truth,
                            transformed_train,
                            transformed_queries,
                        )
                    )
        corpora_data[corpus_id] = {
            "description": corpus["description"],
            "dim": dim,
            "full_documents": int(corpus["full_documents"]),
            "source_meta": corpus["source_meta"],
            "corpus_sha256": corpus["corpus_sha256"],
            "zero_rows_removed": int(corpus.get("zero_rows_removed", 0)),
            "folds": fold_meta,
            "margins": _margin_stats(margins),
            "transform_checks": transform_checks,
            "summary": {},
        }

    corpus_ids = list(corpora_data)
    overall: dict[str, dict[str, dict[str, Any]]] = {}
    by_corpus: dict[str, dict[str, dict[str, dict[str, Any]]]] = {
        corpus_id: {} for corpus_id in corpus_ids
    }
    for config in configs:
        cid = config["id"]
        for spec in transform_specs:
            tid = spec["id"]
            rows = [
                row
                for row in results
                if row["config_id"] == cid and row["transform"] == tid
            ]
            if not rows:
                continue
            overall.setdefault(cid, {})[tid] = _aggregate_rows(rows)
            for corpus_id in corpus_ids:
                corpus_rows = [
                    row for row in rows if row["corpus"] == corpus_id
                ]
                if corpus_rows:
                    by_corpus[corpus_id].setdefault(cid, {})[tid] = (
                        _aggregate_rows(corpus_rows)
                    )
    for corpus_id in corpus_ids:
        corpora_data[corpus_id]["summary"] = by_corpus[corpus_id]

    queries_values = {
        int(row["n_queries"])
        for transform_map in overall.values()
        for row in transform_map.values()
    }
    if not queries_values:
        raise ValueError("no results were produced")
    queries_per_config = next(iter(queries_values))

    config_meta: list[dict[str, Any]] = []
    for config in configs:
        cid = config["id"]
        rows = list(overall.get(cid, {}).values())
        if not rows:
            continue
        dim = next(
            int(corpora_data[corpus_id]["dim"])
            for corpus_id in corpus_ids
            if cid in by_corpus[corpus_id]
        )
        display = _config_display(config, dim)
        display["observed_bytes_code_mean_min"] = round(
            min(float(row["bytes_code_mean"]) for row in rows), 4
        )
        display["observed_bytes_code_mean_max"] = round(
            max(float(row["bytes_code_mean"]) for row in rows), 4
        )
        display["observed_bytes_code_min"] = min(
            int(row["bytes_code_min"]) for row in rows
        )
        display["observed_bytes_code_max"] = max(
            int(row["bytes_code_max"]) for row in rows
        )
        config_meta.append(display)

    findings = _build_findings(
        overall, by_corpus, corpora_data, configs
    )
    transforms_meta = [
        {
            "id": spec["id"],
            "kind": spec["kind"],
            "seed": int(spec["seed"]),
            "dim": int(next(iter(corpora_data.values()))["dim"]),
        }
        for spec in transform_specs
    ]
    receipt: dict[str, Any] = {
        "schema": SCHEMA,
        "harness_version": HARNESS_VERSION,
        "task_key": TASK_KEY,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "command": command
        or "PYTHONPATH=. python3 experiments/high_recall_mixing_widths.py",
        "fast": bool(fast),
        "k": K,
        "confidence": CONFIDENCE,
        "queries_per_config": int(queries_per_config),
        "metric_definitions": {
            "recall_at_1": "fraction of queries whose top-1 row matches exact truth",
            "recall_at_10": "mean set overlap with exact top-10 divided by 10",
            "zero_miss_queries": "queries with all ten true top-10 rows present",
            "missed_queries": "queries missing at least one true top-10 row",
            "exact_order_queries": "queries whose ordered top-10 list matches truth",
            "exact_order_failures": "queries whose ordered top-10 list differs from truth",
            "bytes_code_mean": (
                "mean encoded bytes per training vector; fixed int for uniform "
                "codecs, measured mean for block-width prototype"
            ),
            "block_width_formula": (
                "base_nbytes + header_nbytes + scale_bytes + sum(width_b)"
            ),
        },
        "transforms": transforms_meta,
        "block_width_ladder": [int(width) for width in BLOCK_WIDTHS],
        "target_thresholds": list(TARGET_THRESHOLDS),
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

    block_summary = findings["block_width"]["overall"]
    print(
        json.dumps(
            {
                "schema": SCHEMA,
                "task_key": TASK_KEY,
                "queries_per_config": queries_per_config,
                "elapsed_seconds": receipt["elapsed_seconds"],
                "fast": bool(fast),
                "uniform_hadamard_improved_configs": sum(
                    1
                    for item in findings[
                        "uniform_hadamard_config_summary"
                    ].values()
                    if item["failure_reduction"] > 0
                ),
                "block_width_minimal_bytes_zero_miss": (
                    block_summary["minimal_bytes_zero_miss"] or {}
                ).get("bytes_code"),
                "block_width_minimal_bytes_exact_order": (
                    block_summary["minimal_bytes_exact_order"] or {}
                ).get("bytes_code"),
                "overall_minimal_bytes_exact_order": (
                    findings["byte_frontier"]["minimal_bytes_exact_order"]
                    or {}
                ).get("bytes_code"),
                "best_overall_by_exact_order": (
                    findings["best_overall_by_exact_order"] or {}
                ).get("config_id"),
            },
            indent=2,
        )
    )
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "T277-CORE-JB37J high-recall Hadamard mixing and per-block "
            "residual widths."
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
    command = "PYTHONPATH=. python3 experiments/high_recall_mixing_widths.py"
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
