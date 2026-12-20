"""T275-CORE-52P95: direct high-precision scalar baselines vs residual E8.

Run:
    PYTHONPATH=. python3 experiments/high_precision_baselines.py

The harness asks whether simpler direct codes (block-scaled 12/14/16-bit
integers and float16) can match the exact ordered top-10 of the residual-E8
high-recall ladder at fewer bytes.  It reuses the T272 corpora, folds, truth,
metrics, and residual-E8 reference codecs so every row is directly comparable.

Queries stay unquantized.  Truth and predictions use exact squared L2 with
stable tie order by training row index.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from experiments.near_exact_holdout import (
    _CORPUS_LOADERS,
    _aggregate_and_shelf,
    _margin_stats,
    _record_result,
    _sha256_arrays,
    make_codec,
)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "labs" / "data" / "high_precision_baselines_t275_52p95.json"
DEFAULT_REPORT = (
    ROOT
    / "labs"
    / "reports"
    / "T275_CORE_52P95_HIGH_PRECISION_BASELINES.md"
)
SCHEMA = "mycelium-high-precision-baselines@1"
HARNESS_VERSION = "1"
TASK_KEY = "T275-CORE-52P95"
K = 10
CONFIDENCE = 0.95


class FloatCodec:
    """IEEE half/single storage codec reference (only half used here)."""

    def __init__(self, dim: int, storage_bits: int) -> None:
        if storage_bits not in (16, 32):
            raise ValueError("storage_bits must be 16 or 32")
        self.dim = int(dim)
        self.storage_bits = int(storage_bits)
        self.dtype = np.float16 if storage_bits == 16 else np.float32
        self.nbytes = self.dim * (self.storage_bits // 8)

    def fit(self, train: np.ndarray):
        del train
        return self

    def encode_batch(self, vectors: np.ndarray) -> np.ndarray:
        return np.asarray(vectors, dtype=self.dtype)

    def decode_batch(self, codes: np.ndarray) -> np.ndarray:
        return np.asarray(codes, dtype=np.float64)


class SymmetricBlockCodec:
    """Signed direct integer code with a float32 max-abs scale per block."""

    def __init__(self, dim: int, bits: int, block_size: int | None = None) -> None:
        if not 1 <= bits <= 16:
            raise ValueError("bits must be in [1, 16]")
        self.dim = int(dim)
        self.bits = int(bits)
        self.block_size = self.dim if block_size is None else int(block_size)
        if self.block_size <= 0 or self.dim % self.block_size != 0:
            raise ValueError("dim must be divisible by block_size")
        self.n_blocks = self.dim // self.block_size
        self.limit = (1 << (self.bits - 1)) - 1
        self.payload_bytes = (self.dim * self.bits + 7) // 8
        self.nbytes = self.payload_bytes + self.n_blocks * 4

    def fit(self, train: np.ndarray):
        del train
        return self

    def encode_batch(self, vectors: np.ndarray) -> dict[str, np.ndarray]:
        x = np.asarray(vectors, dtype=np.float64)
        if x.ndim != 2 or x.shape[1] != self.dim:
            raise ValueError(f"expected vectors with {self.dim} columns")
        blocks = x.reshape(len(x), self.n_blocks, self.block_size)
        maxabs = np.max(np.abs(blocks), axis=2)
        scale32 = (maxabs / self.limit).astype(np.float32)
        safe_scale32 = np.where(
            scale32 > 0, scale32, np.float32(1.0)
        ).astype(np.float32)
        scaled = blocks / safe_scale32[:, :, None].astype(np.float64)
        quantized = np.rint(scaled).clip(-self.limit, self.limit).astype(np.int32)
        return {
            "q": quantized.reshape(len(x), self.dim),
            "scale": safe_scale32,
        }

    def decode_batch(self, codes: dict[str, np.ndarray]) -> np.ndarray:
        quantized = np.asarray(codes["q"], dtype=np.float64)
        scales = np.asarray(codes["scale"], dtype=np.float64)
        if quantized.shape[1] != self.dim or scales.shape[1] != self.n_blocks:
            raise ValueError("code shape mismatch")
        blocks = (
            quantized.reshape(len(quantized), self.n_blocks, self.block_size)
            * scales[:, :, None]
        )
        return blocks.reshape(len(quantized), self.dim)


class AffineBlockCodec:
    """Unsigned direct integer code with float32 min and step per block."""

    def __init__(self, dim: int, bits: int, block_size: int | None = None) -> None:
        if not 1 <= bits <= 16:
            raise ValueError("bits must be in [1, 16]")
        self.dim = int(dim)
        self.bits = int(bits)
        self.block_size = self.dim if block_size is None else int(block_size)
        if self.block_size <= 0 or self.dim % self.block_size != 0:
            raise ValueError("dim must be divisible by block_size")
        self.n_blocks = self.dim // self.block_size
        self.levels = (1 << self.bits) - 1
        self.payload_bytes = (self.dim * self.bits + 7) // 8
        self.nbytes = self.payload_bytes + self.n_blocks * 8

    def fit(self, train: np.ndarray):
        del train
        return self

    def encode_batch(self, vectors: np.ndarray) -> dict[str, np.ndarray]:
        x = np.asarray(vectors, dtype=np.float64)
        if x.ndim != 2 or x.shape[1] != self.dim:
            raise ValueError(f"expected vectors with {self.dim} columns")
        blocks = x.reshape(len(x), self.n_blocks, self.block_size)
        low32 = blocks.min(axis=2).astype(np.float32)
        high32 = blocks.max(axis=2).astype(np.float32)
        span = high32.astype(np.float64) - low32.astype(np.float64)
        step32 = np.where(span > 0, span / self.levels, 1.0).astype(np.float32)
        safe_step32 = np.where(
            step32 > 0, step32, np.float32(1.0)
        ).astype(np.float32)
        scaled = (
            blocks - low32[:, :, None].astype(np.float64)
        ) / safe_step32[:, :, None].astype(np.float64)
        quantized = np.rint(scaled).clip(0, self.levels).astype(np.int32)
        return {
            "q": quantized.reshape(len(x), self.dim),
            "low": low32,
            "step": safe_step32,
        }

    def decode_batch(self, codes: dict[str, np.ndarray]) -> np.ndarray:
        quantized = np.asarray(codes["q"], dtype=np.float64)
        low = np.asarray(codes["low"], dtype=np.float64)
        step = np.asarray(codes["step"], dtype=np.float64)
        if quantized.shape[1] != self.dim or low.shape[1] != self.n_blocks:
            raise ValueError("code shape mismatch")
        blocks = (
            low[:, :, None]
            + quantized.reshape(len(quantized), self.n_blocks, self.block_size)
            * step[:, :, None]
        )
        return blocks.reshape(len(quantized), self.dim)


class GlobalUniformCodec:
    """T266-style per-dimension min/max uniform scalar codec.

    The per-dimension low/step metadata is fitted once per index.  ``nbytes`` is
    the packed per-vector payload; fixture metadata is reported separately and
    amortized over training rows in the receipt.
    """

    def __init__(self, dim: int, bits: int) -> None:
        if not 1 <= bits <= 16:
            raise ValueError("bits must be in [1, 16]")
        self.dim = int(dim)
        self.bits = int(bits)
        self.levels = (1 << self.bits) - 1
        self.payload_bytes = (self.dim * self.bits + 7) // 8
        self.metadata_bytes = self.dim * 8
        self.nbytes = self.payload_bytes
        self.low32: np.ndarray | None = None
        self.step32: np.ndarray | None = None

    def fit(self, train: np.ndarray):
        x = np.asarray(train, dtype=np.float64)
        if x.ndim != 2 or x.shape[1] != self.dim:
            raise ValueError(f"expected train with {self.dim} columns")
        low32 = x.min(axis=0).astype(np.float32)
        high32 = x.max(axis=0).astype(np.float32)
        span = high32.astype(np.float64) - low32.astype(np.float64)
        step32 = np.where(span > 0, span / self.levels, 1.0).astype(np.float32)
        self.low32 = low32
        self.step32 = np.where(step32 > 0, step32, np.float32(1.0)).astype(
            np.float32
        )
        return self

    def encode_batch(self, vectors: np.ndarray) -> np.ndarray:
        if self.low32 is None or self.step32 is None:
            raise ValueError("GlobalUniformCodec must be fitted before encode")
        x = np.asarray(vectors, dtype=np.float64)
        if x.ndim != 2 or x.shape[1] != self.dim:
            raise ValueError(f"expected vectors with {self.dim} columns")
        scaled = (
            x - self.low32.astype(np.float64)
        ) / self.step32.astype(np.float64)
        return np.rint(scaled).clip(0, self.levels).astype(np.int32)

    def decode_batch(self, codes: np.ndarray) -> np.ndarray:
        if self.low32 is None or self.step32 is None:
            raise ValueError("GlobalUniformCodec must be fitted before decode")
        quantized = np.asarray(codes, dtype=np.float64)
        return (
            quantized * self.step32.astype(np.float64)
            + self.low32.astype(np.float64)
        )


def _baseline_configs() -> tuple[dict[str, Any], ...]:
    configs: list[dict[str, Any]] = [
        {
            "id": "float16",
            "family": "float",
            "representation": "float",
            "codec": "float16",
            "storage_bits": 16,
            "base_bits": 16,
            "residual_bits": 0,
            "note": "IEEE 754 binary16, 128 B at 64D",
        }
    ]
    for bits in (12, 14, 16):
        configs.append(
            {
                "id": f"global_uniform_b{bits}",
                "family": "scalar_global_uniform",
                "representation": "global_uniform",
                "codec": "scalar-global-uniform",
                "bits": bits,
                "block_size": None,
                "scale_format": "per-dimension-minmax-float32",
                "base_bits": bits,
                "residual_bits": 0,
                "note": (
                    "per-dimension min/max fitted once per train set; "
                    "per-vector payload bytes shown, fit metadata amortized"
                ),
            }
        )
    block_specs = (
        ("sym_vec", "per-vector max-abs float32 scale"),
        ("sym_blk16", "per-16D block max-abs float32 scale"),
        ("sym_blk8", "per-8D block max-abs float32 scale"),
    )
    block_sizes = {"sym_vec": None, "sym_blk16": 16, "sym_blk8": 8}
    for prefix, note in block_specs:
        for bits in (12, 14, 16):
            configs.append(
                {
                    "id": f"{prefix}_b{bits}",
                    "family": "scalar_block_symmetric",
                    "representation": "sym_block",
                    "codec": "scalar-sym-block",
                    "bits": bits,
                    "block_size": block_sizes[prefix],
                    "scale_format": "max-abs-float32",
                    "base_bits": bits,
                    "residual_bits": 0,
                    "note": note,
                }
            )
    for bits in (12, 14, 16):
        configs.append(
            {
                "id": f"affine_blk8_b{bits}",
                "family": "scalar_block_affine",
                "representation": "affine_block",
                "codec": "scalar-affine-block",
                "bits": bits,
                "block_size": 8,
                "scale_format": "min-step-float32",
                "base_bits": bits,
                "residual_bits": 0,
                "note": "per-8D block min and step in two float32 values",
            }
        )
    return tuple(configs)


REFERENCE_CONFIGS: tuple[dict[str, Any], ...] = (
    {
        "id": "e8_default_b6_r5",
        "family": "residual_reference",
        "representation": "residual_e8",
        "codec": "packed-residual-e8",
        "base_bits": 6,
        "residual_bits": 5,
        "note": "current default residual lane",
    },
    {
        "id": "e8_hp_b6_r10",
        "family": "residual_reference",
        "representation": "residual_e8",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 10,
        "note": "scalar residual",
    },
    {
        "id": "e8_e8_b6_r10",
        "family": "residual_reference",
        "representation": "residual_e8",
        "codec": "packed-residual-e8-e8",
        "base_bits": 6,
        "residual_bits": 10,
        "note": "E8 lattice residual",
    },
    {
        "id": "e8_hp_b6_r12",
        "family": "residual_reference",
        "representation": "residual_e8",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 12,
        "note": "scalar residual",
    },
    {
        "id": "e8_e8_b6_r12",
        "family": "residual_reference",
        "representation": "residual_e8",
        "codec": "packed-residual-e8-e8",
        "base_bits": 6,
        "residual_bits": 12,
        "note": "E8 lattice residual",
    },
    {
        "id": "e8_hp_b6_r14",
        "family": "residual_reference",
        "representation": "residual_e8",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 14,
        "note": "scalar residual",
    },
    {
        "id": "e8_e8_b6_r14",
        "family": "residual_reference",
        "representation": "residual_e8",
        "codec": "packed-residual-e8-e8",
        "base_bits": 6,
        "residual_bits": 14,
        "note": "E8 lattice residual",
    },
    {
        "id": "e8_hp_b6_r16",
        "family": "residual_reference",
        "representation": "residual_e8",
        "codec": "packed-residual-e8-hp",
        "base_bits": 6,
        "residual_bits": 16,
        "note": "scalar residual",
    },
    {
        "id": "e8_e8_b6_r16",
        "family": "residual_reference",
        "representation": "residual_e8",
        "codec": "packed-residual-e8-e8",
        "base_bits": 6,
        "residual_bits": 16,
        "note": "E8 lattice residual",
    },
)

CONFIGS: tuple[dict[str, Any], ...] = _baseline_configs() + REFERENCE_CONFIGS


def make_codec_for_config(config: dict[str, Any], dim: int):
    """Create a fresh codec instance for one config and vector dimension."""
    representation = config["representation"]
    if representation == "residual_e8":
        return make_codec(
            config["codec"], dim, config["base_bits"], config["residual_bits"]
        )
    if representation == "float":
        return FloatCodec(dim, config["storage_bits"])
    if representation == "global_uniform":
        return GlobalUniformCodec(dim, config["bits"])
    if representation == "sym_block":
        return SymmetricBlockCodec(dim, config["bits"], config.get("block_size"))
    if representation == "affine_block":
        return AffineBlockCodec(dim, config["bits"], config.get("block_size"))
    raise ValueError(f"unknown representation: {representation!r}")


def _config_display(config: dict[str, Any], dim: int) -> dict[str, Any]:
    display = dict(config)
    codec = make_codec_for_config(config, dim)
    display["bytes_per_vector"] = int(codec.nbytes)
    display["compression_vs_float32"] = round((dim * 4) / int(codec.nbytes), 6)
    if hasattr(codec, "payload_bytes"):
        display["payload_bytes"] = int(codec.payload_bytes)
    if hasattr(codec, "metadata_bytes"):
        display["fit_metadata_bytes"] = int(codec.metadata_bytes)
    if hasattr(codec, "block_size"):
        display["block_size"] = int(codec.block_size)
    return display


def _category_summary(rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    zero = sorted(
        (row for row in rows.values() if row["missed_queries"] == 0),
        key=lambda row: (row["bytes_per_vector"], row["config_id"]),
    )
    exact = sorted(
        (row for row in rows.values() if row["exact_order_failures"] == 0),
        key=lambda row: (row["bytes_per_vector"], row["config_id"]),
    )

    def compact(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "config_id": row["config_id"],
            "family": row["family"],
            "bytes_per_vector": row["bytes_per_vector"],
            "missed_queries": row["missed_queries"],
            "exact_order_failures": row["exact_order_failures"],
            "n_queries": row["n_queries"],
        }

    return {
        "minimal_bytes_zero_miss": compact(zero[0]) if zero else None,
        "minimal_bytes_exact_order": compact(exact[0]) if exact else None,
        "zero_miss_configs": [compact(row) for row in zero],
        "exact_order_configs": [compact(row) for row in exact],
    }


def _build_findings(
    overall: dict[str, dict[str, Any]],
    by_corpus: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    simple = {
        cid: row
        for cid, row in overall.items()
        if row["family"] != "residual_reference"
    }
    reference = {
        cid: row
        for cid, row in overall.items()
        if row["family"] == "residual_reference"
    }
    simple_summary = _category_summary(simple)
    reference_summary = _category_summary(reference)

    def compact(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "config_id": row["config_id"],
            "family": row["family"],
            "bytes_per_vector": row["bytes_per_vector"],
            "missed_queries": row["missed_queries"],
            "exact_order_failures": row["exact_order_failures"],
            "n_queries": row["n_queries"],
        }

    def best_simple_under(limit: int | None, metric: str) -> dict[str, Any] | None:
        if limit is None:
            return None
        candidates = [
            row for row in simple.values() if row["bytes_per_vector"] <= limit
        ]
        if not candidates:
            return None
        best = min(
            candidates,
            key=lambda row: (
                row[metric],
                row["bytes_per_vector"],
                row["config_id"],
            ),
        )
        return compact(best)

    reference_zero = reference_summary["minimal_bytes_zero_miss"]
    reference_exact = reference_summary["minimal_bytes_exact_order"]
    findings: dict[str, Any] = {
        "by_category": {
            "simple_baseline": simple_summary,
            "residual_reference": reference_summary,
        },
        "by_family": {
            family: _category_summary(
                {
                    cid: row
                    for cid, row in overall.items()
                    if row["family"] == family
                }
            )
            for family in sorted({row["family"] for row in overall.values()})
        },
        "best_simple_by_missed_up_to_reference_zero_miss_bytes": {
            "limit_bytes": (
                reference_zero["bytes_per_vector"] if reference_zero else None
            ),
            "row": best_simple_under(
                reference_zero["bytes_per_vector"] if reference_zero else None,
                "missed_queries",
            ),
        },
        "best_simple_by_exact_failures_up_to_reference_exact_order_bytes": {
            "limit_bytes": (
                reference_exact["bytes_per_vector"] if reference_exact else None
            ),
            "row": best_simple_under(
                reference_exact["bytes_per_vector"] if reference_exact else None,
                "exact_order_failures",
            ),
        },
        "per_corpus": {},
    }
    for corpus_id, rows in by_corpus.items():
        findings["per_corpus"][corpus_id] = {
            "simple_baseline": _category_summary(
                {
                    cid: row
                    for cid, row in rows.items()
                    if row["family"] != "residual_reference"
                }
            ),
            "residual_reference": _category_summary(
                {
                    cid: row
                    for cid, row in rows.items()
                    if row["family"] == "residual_reference"
                }
            ),
        }
    return findings


def _best_text(entry: dict[str, Any] | None) -> str:
    if entry is None:
        return "none"
    return f"`{entry['config_id']}` at {entry['bytes_per_vector']} B"


def _render_report(receipt: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# T275-CORE-52P95 - High-precision scalar baselines")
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
        "Can a simpler direct code (block-scaled 12/14/16-bit integer or "
        "half-precision float) match the exact ordered top-10 of the "
        "residual-E8 high-recall ladder at fewer bytes than q6r16 (181/182 B), "
        "or reach zero missed top-10 partners at fewer bytes than q6r10 "
        "(133/134 B)?"
    )
    lines.append("")
    lines.append("## Method")
    lines.append("")
    lines.append(
        "- Same corpora, disjoint query folds, exact squared-L2 truth, stable "
        "tie order, and residual-E8 reference codecs as T272: 20 Newsgroups "
        "LSA 64D, standardized sklearn digits 64D, repository Markdown "
        "TF-IDF/SVD 64D, and a 16-cluster Gaussian control. Each config sees "
        f"{receipt['queries_per_config']:,} unique queries pooled across the "
        "four corpora and three folds."
    )
    lines.append(
        "- Simple baselines: IEEE float16 (128 B); per-dimension min/max "
        "uniform scalar with fit metadata amortized (T266 style); signed "
        "per-vector max-abs and per-block (16D/8D) max-abs integer codes at "
        "12/14/16 bits with float32 scales; and unsigned per-8D affine "
        "min+step integer codes at 12/14/16 bits with two float32 values per "
        "block. Payload bytes are exact packed sizes plus per-block metadata."
    )
    lines.append(
        "- Reference ladder: shipped `packed-residual-e8` default q6r5 and "
        "`packed-residual-e8-hp` / `packed-residual-e8-e8` at q6r10, q6r12, "
        "q6r14, and q6r16."
    )
    lines.append(
        "- Metrics: recall@1, set recall@10, zero-miss queries (all ten true "
        "top-10 rows present), exact ordered top-10 equality, missed queries "
        "with Clopper-Pearson 95% upper bounds, reconstruction MSE, and "
        "single-run fit/encode/decode/search timings in milliseconds."
    )
    lines.append("")
    lines.append("## Overall results")
    lines.append("")
    lines.append(
        "| config | family | bytes | recall@1 | recall@10 | zero-miss | "
        "missed q (95% upper) | exact order | exact fail (95% upper) | MSE |"
    )
    lines.append(
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    )
    for row in sorted(
        receipt["overall"].values(),
        key=lambda item: (item["bytes_per_vector"], item["config_id"]),
    ):
        lines.append(
            f"| `{row['config_id']}` | {row['family']} | "
            f"{row['bytes_per_vector']} | {row['recall_at_1']:.6f} | "
            f"{row['recall_at_10']:.6f} | "
            f"{row['zero_miss_queries']}/{row['n_queries']} | "
            f"{row['missed_queries']} ({row['missed_query_upper_95']:.3e}) | "
            f"{row['exact_order_queries']}/{row['n_queries']} | "
            f"{row['exact_order_failure_upper_95']:.3e} | "
            f"{row['mean_mse']:.3e} |"
        )
    lines.append("")
    lines.append("## Findings")
    lines.append("")
    findings = receipt["findings"]
    simple_cat = findings["by_category"]["simple_baseline"]
    ref_cat = findings["by_category"]["residual_reference"]
    lines.append(
        "- Smallest simple baseline with zero missed top-10 partners: "
        f"{_best_text(simple_cat['minimal_bytes_zero_miss'])}; residual-E8 "
        f"reference: {_best_text(ref_cat['minimal_bytes_zero_miss'])}."
    )
    lines.append(
        "- Smallest simple baseline with exact ordered top-10 on all pooled "
        f"queries: {_best_text(simple_cat['minimal_bytes_exact_order'])}; "
        "residual-E8 reference: "
        f"{_best_text(ref_cat['minimal_bytes_exact_order'])}."
    )
    if simple_cat["minimal_bytes_exact_order"] is None:
        lines.append(
            "- No simple baseline matched the exact ordered top-10 on all "
            "pooled queries; no scalar or half-precision row reaches the "
            "residual q6r16 exact-order shelf."
        )
    fp16_row = receipt["overall"].get("float16")
    if fp16_row is not None:
        lines.append(
            f"- Float16 ({fp16_row['bytes_per_vector']} B): "
            f"{fp16_row['missed_queries']}/{fp16_row['n_queries']} queries "
            "missed at least one top-10 partner and "
            f"{fp16_row['exact_order_failures']}/{fp16_row['n_queries']} "
            "exact-order failures."
        )
    simple_up_missed = findings[
        "best_simple_by_missed_up_to_reference_zero_miss_bytes"
    ]
    if simple_up_missed["row"] is not None:
        row = simple_up_missed["row"]
        missed_text = (
            f"{row['missed_queries']} missed "
            + ("query" if row["missed_queries"] == 1 else "queries")
        )
        exact_text = (
            f"{row['exact_order_failures']} exact-order "
            + (
                "failure"
                if row["exact_order_failures"] == 1
                else "failures"
            )
        )
        lines.append(
            "- Best simple baseline by missed queries at or below the residual "
            f"zero-miss size ({simple_up_missed['limit_bytes']} B): "
            f"`{row['config_id']}` at {row['bytes_per_vector']} B with "
            f"{missed_text} and {exact_text}."
        )
    simple_up_exact = findings[
        "best_simple_by_exact_failures_up_to_reference_exact_order_bytes"
    ]
    if simple_up_exact["row"] is not None:
        row = simple_up_exact["row"]
        missed_text = (
            f"{row['missed_queries']} missed "
            + ("query" if row["missed_queries"] == 1 else "queries")
        )
        exact_text = (
            f"{row['exact_order_failures']} exact-order "
            + (
                "failure"
                if row["exact_order_failures"] == 1
                else "failures"
            )
        )
        lines.append(
            "- Best simple baseline by exact-order failures at or below the "
            f"residual exact-order size ({simple_up_exact['limit_bytes']} B): "
            f"`{row['config_id']}` at {row['bytes_per_vector']} B with "
            f"{exact_text} and {missed_text}."
        )
    zero_all = receipt["shelf"]["overall_minimal_bytes_zero_miss"]
    if zero_all is not None:
        lines.append(
            "- Smallest zero-miss configuration across all families: "
            f"`{zero_all['config_id']}` at {zero_all['bytes_per_vector']} B."
        )
    lines.append("")
    lines.append("### Per-family frontier")
    lines.append("")
    lines.append(
        "| family | minimal zero-miss | minimal exact order | "
        "zero-miss configs | exact-order configs |"
    )
    lines.append("| --- | --- | --- | ---: | ---: |")
    for family, summary in findings["by_family"].items():
        lines.append(
            f"| {family} | {_best_text(summary['minimal_bytes_zero_miss'])} | "
            f"{_best_text(summary['minimal_bytes_exact_order'])} | "
            f"{len(summary['zero_miss_configs'])} | "
            f"{len(summary['exact_order_configs'])} |"
        )
    lines.append("")
    lines.append("### Per-corpus frontier")
    lines.append("")
    lines.append(
        "| corpus | queries | simple zero-miss | simple exact order | "
        "residual zero-miss | residual exact order |"
    )
    lines.append("| --- | ---: | --- | --- | --- | --- |")
    for corpus_id in receipt["corpora"]:
        summary = findings["per_corpus"][corpus_id]
        simple = summary["simple_baseline"]
        residual = summary["residual_reference"]
        n_queries = next(
            item["n_queries"]
            for item in receipt["corpora"][corpus_id]["summary"].values()
        )
        lines.append(
            f"| {corpus_id} | {n_queries} | "
            f"{_best_text(simple['minimal_bytes_zero_miss'])} | "
            f"{_best_text(simple['minimal_bytes_exact_order'])} | "
            f"{_best_text(residual['minimal_bytes_zero_miss'])} | "
            f"{_best_text(residual['minimal_bytes_exact_order'])} |"
        )
    lines.append("")
    lines.append("## Corpus details")
    lines.append("")
    for corpus_id, corpus in receipt["corpora"].items():
        folds = corpus["folds"]
        lines.append(
            f"- **{corpus_id}**: {corpus['description']}; full documents "
            f"{corpus['full_documents']:,}; folds "
            + ", ".join(
                f"{fold['train']} train/{fold['queries']} queries" for fold in folds
            )
            + f"; corpus hash `{corpus['corpus_sha256'][:12]}...`."
        )
    lines.append("")
    lines.append("## Config layout")
    lines.append("")
    lines.append(
        "| config | family | representation | bits | block | payload B | "
        "fit metadata B | bytes/vector |"
    )
    lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |")
    for config in receipt["configs"]:
        bits = config.get("bits")
        if config["representation"] == "residual_e8":
            bits = config["residual_bits"]
        elif config["representation"] == "float":
            bits = config["storage_bits"]
        block = config.get("block_size")
        block_text = "vector" if block in (None, 64) else str(block)
        if config["representation"] == "residual_e8":
            block_text = "E8 blocks"
        elif config["representation"] == "global_uniform":
            block_text = "per-dim fit"
        elif config["representation"] == "float":
            block_text = "n/a"
        lines.append(
            f"| `{config['id']}` | {config['family']} | "
            f"{config['representation']} | {bits} | {block_text} | "
            f"{config.get('payload_bytes', '-')} | "
            f"{config.get('fit_metadata_bytes', '-')} | "
            f"{config['bytes_per_vector']} |"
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
    lines.append("PYTHONPATH=. python3 -m pytest -q tests/test_high_precision_baselines.py")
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
        dim = int(corpus["dim"])
        fold_meta = []
        margins = []
        for fold in corpus["folds"]:
            fold_meta.append(fold["meta"])
            margins.append(fold["margins"])
            for config in CONFIGS:
                codec = make_codec_for_config(config, dim)
                row = _record_result(
                    corpus_id,
                    fold["fold"],
                    config,
                    codec,
                    fold["train"],
                    fold["queries"],
                    fold["truth"],
                )
                if hasattr(codec, "metadata_bytes"):
                    row["fit_metadata_bytes"] = int(codec.metadata_bytes)
                    row["amortized_bytes_per_vector"] = round(
                        row["bytes_per_vector"]
                        + codec.metadata_bytes / max(1, len(fold["train"])),
                        4,
                    )
                results.append(row)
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
    by_corpus_config, overall_config, shelf = _aggregate_and_shelf(
        results, configs, corpus_ids
    )
    for corpus_id in corpus_ids:
        corpora_data[corpus_id]["summary"] = by_corpus_config.get(corpus_id, {})

    config_meta = []
    for config in configs:
        dim = next(
            int(corpora_data[cid]["dim"])
            for cid, items in by_corpus_config.items()
            if config["id"] in items
        )
        config_meta.append(_config_display(config, dim))

    queries_per_config = sum(
        item["n_queries"] for item in overall_config.values()
    ) // max(1, len(overall_config))
    findings = _build_findings(overall_config, by_corpus_config)
    simple_cat = findings["by_category"]["simple_baseline"]
    ref_cat = findings["by_category"]["residual_reference"]

    receipt = {
        "schema": SCHEMA,
        "harness_version": HARNESS_VERSION,
        "task_key": TASK_KEY,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "command": command
        or "PYTHONPATH=. python3 experiments/high_precision_baselines.py",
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
            "top10_margin": "exact squared-L2 distance rank 11 minus rank 10",
        },
        "configs": config_meta,
        "corpora": corpora_data,
        "results": results,
        "overall": overall_config,
        "by_corpus": by_corpus_config,
        "shelf": shelf,
        "findings": findings,
        "caveats": [
            "Fixed finite holdouts cannot prove a one-in-a-trillion miss rate; zero misses on this query count only supports the listed 95% Clopper-Pearson upper bound.",
            "Exact inference of one-in-a-trillion misses would require on the order of 3.69e12 independent queries under the two-sided 95% zero-miss bound.",
            "Queries are unquantized; store paths that retain original vectors can rerank exactly. This study measures code-only ranking fidelity.",
            "Global uniform scalar rows report packed payload bytes; their per-dimension min/max fit metadata (512 B at 64D) is stored once per index and amortized over training rows (at most about 0.64 B/vector here).",
            "Block-scaled baselines store one float32 scale per block (symmetric) or two float32 values (affine); float16 scales and more complex block layouts were not tested in this run.",
            "The simple scalar codecs are prototype NumPy implementations in the harness, not product codecs or native kernels; timing fields are indicative single-run measurements on a shared 2-core runner.",
            "Top-k recall and exact order are not monotonic in precision: a wider code can move a near-tie boundary either way.",
            "Pooled rates mix four corpora with different difficulty and embedding types; use the per-corpus results when reasoning about one target workload.",
            "20 Newsgroups and repository-text embeddings are 64D TF-IDF/SVD LSA representations, not neural embeddings; results should be rechecked on target embeddings.",
            "Repo-text folds are independently embedded with a fixed deterministic TF-IDF/SVD pipeline, so each fold is a separate embedding fit. The corpus is read from the repository Markdown working tree and includes labs/TASKS.md, so later documentation edits can change its hash and small counts; T272 used 1,912 chunks while this run used the current chunk set shown in Corpus details.",
            "T272 used 10,985 non-zero 20 Newsgroups rows; this run's current loader produced the row count shown in Corpus details. All T275 configurations share the exact same current corpora and folds, so comparisons within this receipt are exact, but absolute counts can differ slightly from T272.",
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
                "queries_per_config": queries_per_config,
                "elapsed_seconds": receipt["elapsed_seconds"],
                "simple_minimal_zero_miss": simple_cat["minimal_bytes_zero_miss"],
                "simple_minimal_exact_order": simple_cat["minimal_bytes_exact_order"],
                "reference_minimal_zero_miss": ref_cat["minimal_bytes_zero_miss"],
                "reference_minimal_exact_order": ref_cat["minimal_bytes_exact_order"],
            },
            indent=2,
        )
    )
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "T275-CORE-52P95 high-precision scalar baselines vs residual E8."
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
    command = "PYTHONPATH=. python3 experiments/high_precision_baselines.py"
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
