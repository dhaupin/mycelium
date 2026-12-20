"""T266-PERF-M7WWC: precision-recall shelf on real corpora.

Run:
    PYTHONPATH=. python3 experiments/precision_shelf.py

Writes labs/data/precision_shelf_t266_m7wwc.json and prints a compact
summary. The harness sweeps decimal rounding of vectors and scores, uniform
scalar quantization, the existing packed D4/E8 codecs, and an experimental
high-bit E8 residual sweep. Queries stay unquantized, matching the store
search path. Truth and predictions use stable tie order by index.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy.spatial.distance import cdist

from mycelium.store.packed import (
    PackedD4Codec,
    PackedE8Codec,
    PackedResidualE8Codec,
)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "labs" / "data" / "precision_shelf_t266_m7wwc.json"
SCHEMA = "mycelium-precision-shelf@1"
HARNESS_VERSION = "1"
K = 10


def _reject_constant(value: str):
    raise ValueError(f"unexpected non-finite corpus number: {value}")


def _sha256_arrays(*arrays: np.ndarray) -> str:
    digest = hashlib.sha256()
    for array in arrays:
        digest.update(np.asarray(array, dtype=np.float32).tobytes())
    return digest.hexdigest()


def top_k(distances: np.ndarray, k: int = K) -> np.ndarray:
    """Return indices of the k nearest rows per query, ties by column index."""
    if distances.ndim != 2:
        raise ValueError("distances must be a 2-D array")
    k = min(int(k), distances.shape[1])
    # Stable sort preserves the original column index for equal distances.
    return np.argsort(distances, axis=1, kind="stable")[:, :k]


def truth_and_metrics(
    queries: np.ndarray,
    stored: np.ndarray,
    truth: np.ndarray,
    *,
    stored_is_decoded: bool = True,
) -> dict:
    """Compute exact distances from queries to stored rows and compare to truth."""
    del stored_is_decoded
    started = time.perf_counter()
    distances = cdist(queries, stored, metric="sqeuclidean")
    k = truth.shape[1]
    predicted = top_k(distances, k)
    search_ms = (time.perf_counter() - started) * 1000.0
    n_queries = len(queries)
    hits_set = 0
    exact_order = 0
    zero_miss = 0
    top1_hits = 0
    rank_errors = 0.0
    for row in range(n_queries):
        true_row = truth[row].tolist()
        pred_row = predicted[row].tolist()
        if pred_row[0] == true_row[0]:
            top1_hits += 1
        overlap = len(set(pred_row) & set(true_row))
        hits_set += overlap
        if overlap == k:
            zero_miss += 1
        if pred_row == true_row:
            exact_order += 1
        true_rank = {item: index for index, item in enumerate(true_row)}
        rank_errors += sum(
            abs(pred_index - true_rank.get(item, k))
            for pred_index, item in enumerate(pred_row)
        ) / k
    return {
        "search_ms": round(search_ms, 4),
        "recall_at_1": round(top1_hits / n_queries, 6),
        "recall_at_10": round(hits_set / (n_queries * k), 6),
        "exact_order_rate": round(exact_order / n_queries, 6),
        "zero_miss_top10_rate": round(zero_miss / n_queries, 6),
        "mean_top10_rank_error": round(rank_errors / n_queries, 6),
    }


def truth_topk(queries: np.ndarray, train: np.ndarray, k: int = K) -> np.ndarray:
    distances = cdist(queries, train, metric="sqeuclidean")
    return top_k(distances, k)


def distance_margins(queries: np.ndarray, train: np.ndarray, k: int = K) -> dict:
    """Summarize how tight the exact top-k margins are."""
    distances = cdist(queries, train, metric="sqeuclidean")
    ordered = np.sort(distances, axis=1, kind="stable")
    if ordered.shape[1] <= k:
        return {"available": False}
    top_gap = ordered[:, k] - ordered[:, k - 1]
    adjacent = np.diff(ordered[:, :k], axis=1)
    min_gap = adjacent.min(axis=1) if adjacent.size else np.zeros(len(ordered))

    def pct(values, points=(0, 1, 5, 25, 50, 75, 95, 100)):
        return {
            str(point): round(float(np.percentile(values, point)), 12)
            for point in points
        }

    return {
        "available": True,
        "top10_margin": pct(top_gap),
        "min_adjacent_top10_gap": pct(min_gap),
        "queries_with_exact_boundary_tie": int(np.sum(top_gap <= 1e-12)),
        "queries_with_top10_margin_below_1e-3": int(np.sum(top_gap < 1e-3)),
        "queries_with_top10_margin_below_1e-5": int(np.sum(top_gap < 1e-5)),
        "queries_with_top10_margin_below_1e-8": int(np.sum(top_gap < 1e-8)),
    }


def _mse(original: np.ndarray, reconstructed: np.ndarray) -> float:
    return round(
        float(np.mean(np.sum((original - reconstructed) ** 2, axis=1))), 12
    )


def _topk_metrics(
    queries: np.ndarray,
    stored: np.ndarray,
    truth: np.ndarray,
    original: np.ndarray | None = None,
    *,
    bytes_per_vector: int | float | None = None,
    encode_ms: float | None = None,
    decode_ms: float | None = None,
) -> dict:
    metrics = truth_and_metrics(queries, stored, truth)
    metrics["bytes_per_vector"] = (
        round(float(bytes_per_vector), 3) if bytes_per_vector is not None else None
    )
    metrics["compression_vs_float32"] = (
        round((queries.shape[1] * 4) / float(bytes_per_vector), 4)
        if bytes_per_vector
        else None
    )
    metrics["mse"] = _mse(original, stored) if original is not None else None
    metrics["encode_ms"] = round(encode_ms, 4) if encode_ms is not None else None
    metrics["decode_ms"] = round(decode_ms, 4) if decode_ms is not None else None
    return metrics


def _decimal_bytes(train: np.ndarray, decimals: int) -> int:
    """Payload estimate for per-dimension fixed-point at 10^-decimals."""
    low = train.min(axis=0)
    high = train.max(axis=0)
    steps = np.maximum(np.ceil((high - low) * (10**decimals)), 1.0)
    bits = np.maximum(np.ceil(np.log2(steps + 1.0)), 1.0)
    return int(math.ceil(float(bits.sum()) / 8.0))


def _uniform_scalar(vectors: np.ndarray, bits: int) -> tuple[np.ndarray, int]:
    low = vectors.min(axis=0)
    high = vectors.max(axis=0)
    span = high - low
    levels = (1 << bits) - 1
    safe = np.where(span > 0, span, 1.0)
    quantized = np.clip(
        np.rint((vectors - low) / safe * levels), 0, levels
    ).astype(np.int64)
    decoded = quantized.astype(np.float64) / levels * safe + low
    return decoded, int(math.ceil(vectors.shape[1] * bits / 8.0))


def _bf16_round(vectors: np.ndarray) -> np.ndarray:
    """Round float32 to bfloat16 (round-to-nearest-even), returned as float64."""
    as_f32 = np.asarray(vectors, dtype=np.float32)
    bits = as_f32.view(np.uint32).astype(np.uint64)
    low = bits & 0xFFFF
    lsb = (bits >> 16) & 1
    rounded = bits + 0x7FFF + lsb
    rounded = (rounded & 0xFFFF0000).astype(np.uint32).view(np.float32)
    return rounded.astype(np.float64)


def sweep_corpus(
    name: str,
    train: np.ndarray,
    queries: np.ndarray,
    *,
    meta: dict | None = None,
    fast: bool = False,
) -> dict:
    train = np.asarray(train, dtype=np.float64)
    queries = np.asarray(queries, dtype=np.float64)
    dim = int(train.shape[1])
    truth = truth_topk(queries, train, K)
    rows: list[dict] = []
    corpus = {
        "name": name,
        "dim": dim,
        "train": int(len(train)),
        "queries": int(len(queries)),
        "k": K,
        "sha256": _sha256_arrays(train, queries),
        **(meta or {}),
    }
    margins = distance_margins(queries, train, K)

    # Reference storage precisions.
    rows.append(
        {
            "family": "float",
            "variant": "float32",
            "params": {"format": "float32"},
            **_topk_metrics(
                queries,
                train.astype(np.float32).astype(float),
                truth,
                train,
                bytes_per_vector=dim * 4,
            ),
        }
    )
    f16 = train.astype(np.float16).astype(np.float64)
    rows.append(
        {
            "family": "float",
            "variant": "float16",
            "params": {"format": "float16"},
            **_topk_metrics(
                queries, f16, truth, train, bytes_per_vector=dim * 2
            ),
        }
    )
    rows.append(
        {
            "family": "float",
            "variant": "bfloat16",
            "params": {"format": "bfloat16"},
            **_topk_metrics(
                queries,
                _bf16_round(train),
                truth,
                train,
                bytes_per_vector=dim * 2,
            ),
        }
    )

    # Decimal rounding of stored coordinates.
    max_decimals = 8
    for decimals in range(0, max_decimals + 1):
        started = time.perf_counter()
        rounded = np.round(train, decimals)
        encode_ms = (time.perf_counter() - started) * 1000.0
        payload_bytes = _decimal_bytes(train, decimals)
        rows.append(
            {
                "family": "decimal_round",
                "variant": f"decimals_{decimals}",
                "params": {"decimals": decimals},
                **_topk_metrics(
                    queries,
                    rounded,
                    truth,
                    train,
                    bytes_per_vector=payload_bytes,
                    encode_ms=encode_ms,
                ),
            }
        )

    # Score/distance rounding: test whether ranking precision itself has a cliff.
    exact_distances = cdist(queries, train, metric="sqeuclidean")
    for decimals in range(0, max_decimals + 1):
        started = time.perf_counter()
        rounded_distances = np.round(exact_distances, decimals)
        predicted = top_k(rounded_distances, K)
        score_ms = (time.perf_counter() - started) * 1000.0
        hits = 0
        zero = 0
        top1 = 0
        exact_order = 0
        rank_err = 0.0
        for row in range(len(queries)):
            true_row = truth[row].tolist()
            pred_row = predicted[row].tolist()
            top1 += int(pred_row[0] == true_row[0])
            overlap = len(set(pred_row) & set(true_row))
            hits += overlap
            zero += int(overlap == K)
            exact_order += int(pred_row == true_row)
            true_rank = {item: index for index, item in enumerate(true_row)}
            rank_err += sum(
                abs(i - true_rank.get(item, K)) for i, item in enumerate(pred_row)
            ) / K
        rows.append(
            {
                "family": "score_round",
                "variant": f"decimals_{decimals}",
                "params": {"decimals": decimals, "metric": "squared_l2"},
                "bytes_per_vector": 4,
                "search_ms": round(score_ms, 4),
                "recall_at_1": round(top1 / len(queries), 6),
                "recall_at_10": round(hits / (len(queries) * K), 6),
                "exact_order_rate": round(exact_order / len(queries), 6),
                "zero_miss_top10_rate": round(zero / len(queries), 6),
                "mean_top10_rank_error": round(rank_err / len(queries), 6),
                "mse": None,
                "encode_ms": None,
                "decode_ms": None,
            }
        )

    # Uniform scalar quantization with per-dimension min/max.
    scalar_bits = range(2, 13) if fast else range(2, 17)
    for bits in scalar_bits:
        started = time.perf_counter()
        decoded, payload_bytes = _uniform_scalar(train, bits)
        encode_ms = (time.perf_counter() - started) * 1000.0
        rows.append(
            {
                "family": "scalar_uniform",
                "variant": f"bits_{bits}",
                "params": {"bits": bits, "scale": "per-dimension-minmax"},
                **_topk_metrics(
                    queries,
                    decoded,
                    truth,
                    train,
                    bytes_per_vector=payload_bytes,
                    encode_ms=encode_ms,
                ),
            }
        )

    # Existing packed D4/E8 codecs.
    for bits in range(2, 9):
        codec = PackedD4Codec(dim, bits=bits).fit(train)
        started = time.perf_counter()
        codes = codec.encode_batch(train)
        encode_ms = (time.perf_counter() - started) * 1000.0
        started = time.perf_counter()
        decoded = codec.decode_batch(codes)
        decode_ms = (time.perf_counter() - started) * 1000.0
        rows.append(
            {
                "family": "packed_d4",
                "variant": f"bits_{bits}",
                "params": {"bits": bits},
                **_topk_metrics(
                    queries,
                    decoded,
                    truth,
                    train,
                    bytes_per_vector=codec.nbytes,
                    encode_ms=encode_ms,
                    decode_ms=decode_ms,
                ),
            }
        )

    for bits in range(2, 9):
        codec = PackedE8Codec(dim, bits=bits).fit(train)
        started = time.perf_counter()
        codes = codec.encode_batch(train)
        encode_ms = (time.perf_counter() - started) * 1000.0
        started = time.perf_counter()
        decoded = codec.decode_batch(codes)
        decode_ms = (time.perf_counter() - started) * 1000.0
        rows.append(
            {
                "family": "packed_e8",
                "variant": f"bits_{bits}",
                "params": {"bits": bits},
                **_topk_metrics(
                    queries,
                    decoded,
                    truth,
                    train,
                    bytes_per_vector=codec.nbytes,
                    encode_ms=encode_ms,
                    decode_ms=decode_ms,
                ),
            }
        )

    # Existing residual E8 combinations (base + scalar residual bits).
    residual_pairs = [(6, bits) for bits in range(2, 9)]
    residual_pairs += [(4, 4), (4, 6), (4, 8), (8, 4), (8, 6), (8, 8)]
    for base_bits, residual_bits in residual_pairs:
        codec = PackedResidualE8Codec(
            dim, base_bits=base_bits, residual_bits=residual_bits
        ).fit(train)
        started = time.perf_counter()
        codes = codec.encode_batch(train)
        encode_ms = (time.perf_counter() - started) * 1000.0
        started = time.perf_counter()
        decoded = codec.decode_batch(codes)
        decode_ms = (time.perf_counter() - started) * 1000.0
        rows.append(
            {
                "family": "residual_e8",
                "variant": f"q{base_bits}r{residual_bits}",
                "params": {"base_bits": base_bits, "residual_bits": residual_bits},
                **_topk_metrics(
                    queries,
                    decoded,
                    truth,
                    train,
                    bytes_per_vector=codec.nbytes,
                    encode_ms=encode_ms,
                    decode_ms=decode_ms,
                ),
            }
        )

    # Experimental high-bit residual E8 sweep (residual bits 9..16).
    high_bits = range(9, 17)
    for base_bits in (6, 8):
        base = PackedE8Codec(dim, bits=base_bits).fit(train)
        base_codes = base.encode_batch(train)
        base_decoded = base.decode_batch(base_codes)
        residual = train - base_decoded
        for residual_bits in high_bits:
            started = time.perf_counter()
            limit = (1 << (residual_bits - 1)) - 1
            scale = np.maximum(np.abs(residual).max(axis=1) / limit, 1e-12)
            quantized = np.clip(
                np.rint(residual / scale[:, None]), -limit, limit
            ).astype(np.int64)
            encode_ms = (time.perf_counter() - started) * 1000.0
            decoded = base_decoded + quantized.astype(np.float64) * scale[:, None]
            bytes_per = base.nbytes + int(math.ceil(dim * residual_bits / 8.0)) + 4
            rows.append(
                {
                    "family": "residual_e8_high",
                    "variant": f"q{base_bits}r{residual_bits}",
                    "params": {
                        "base_bits": base_bits,
                        "residual_bits": residual_bits,
                    },
                    **_topk_metrics(
                        queries,
                        decoded,
                        truth,
                        train,
                        bytes_per_vector=bytes_per,
                        encode_ms=encode_ms,
                        decode_ms=0.0,
                    ),
                }
            )
    for row in rows:
        row["corpus"] = name
    return {
        "corpus": corpus,
        "margins": margins,
        "rows": rows,
    }


def shelf_summary(rows: list[dict]) -> dict:
    """Find the recall plateau for each family and the smallest near-exact point."""
    families: dict[str, list[dict]] = {}
    for row in rows:
        families.setdefault(row["family"], []).append(row)
    summary: dict[str, dict] = {}
    for family, items in families.items():
        x_name = {
            "decimal_round": "decimals",
            "score_round": "decimals",
            "scalar_uniform": "bits",
            "packed_d4": "bits",
            "packed_e8": "bits",
            "residual_e8": "total_bits",
            "residual_e8_high": "total_bits",
            "float": None,
        }.get(family)

        def x_value(row):
            params = row["params"]
            if family in ("decimal_round", "score_round"):
                return params["decimals"]
            if family in ("scalar_uniform", "packed_d4", "packed_e8"):
                return params["bits"]
            if family in ("residual_e8", "residual_e8_high"):
                return params.get("base_bits", 0) + params.get("residual_bits", 0)
            return 0

        def by_x(value):
            rows_at = [row for row in items if x_value(row) == value]
            return rows_at[0] if rows_at else None

        x_values = sorted({x_value(row) for row in items if x_name is not None})
        if not x_values:
            best = max(
                items,
                key=lambda row: (
                    row["recall_at_10"],
                    -(row["bytes_per_vector"] or 0),
                ),
            )
            summary[family] = {
                "plateau_recall_at_10": best["recall_at_10"],
                "best_variant": best["variant"],
                "best_bytes": best["bytes_per_vector"],
            }
            continue
        plateau = max(row["recall_at_10"] for row in items)
        entry: dict = {
            "x": x_name,
            "plateau_recall_at_10": plateau,
            "x_values": x_values,
        }
        for eps_label, eps in (("within_1e-3", 1e-3), ("within_1e-5", 1e-5)):
            found = None
            for value in x_values:
                row = by_x(value)
                if row is not None and row["recall_at_10"] >= plateau - eps:
                    found = {
                        "x": value,
                        "variant": row["variant"],
                        "recall_at_10": row["recall_at_10"],
                        "bytes_per_vector": row["bytes_per_vector"],
                    }
                    break
            entry[eps_label] = found
        zero_miss = None
        for value in x_values:
            row = by_x(value)
            if (
                row is not None
                and row["zero_miss_top10_rate"] == 1.0
                and row["recall_at_1"] == 1.0
            ):
                zero_miss = {
                    "x": value,
                    "variant": row["variant"],
                    "recall_at_10": row["recall_at_10"],
                    "bytes_per_vector": row["bytes_per_vector"],
                }
                break
        entry["first_zero_miss_and_top1"] = zero_miss
        summary[family] = entry
    near_exact = [
        row
        for row in rows
        if row["zero_miss_top10_rate"] == 1.0
        and row["recall_at_1"] == 1.0
        and row["bytes_per_vector"] is not None
        and row["family"] != "score_round"
    ]
    best_near_exact = (
        min(near_exact, key=lambda row: (row["bytes_per_vector"], -row["recall_at_10"]))
        if near_exact
        else None
    )
    return {
        "families": summary,
        "smallest_zero_miss": best_near_exact,
    }


def _drop_zero_vectors(embeddings: np.ndarray) -> tuple[np.ndarray, int]:
    """Drop zero-norm rows; they have undefined cosine/LSA ranking."""
    array = np.asarray(embeddings, dtype=np.float64)
    norms = np.linalg.norm(array, axis=1)
    keep = np.isfinite(norms) & (norms > 1e-12)
    return array[keep], int(len(array) - int(keep.sum()))


def _load_corpora(which: list[str], *, fast: bool) -> list[tuple[str, np.ndarray, np.ndarray, dict]]:
    corpora = []
    if "20news" in which:
        from experiments.d4_real import load_embeddings

        embeddings, meta = load_embeddings(64, seed=7)
        embeddings, removed = _drop_zero_vectors(embeddings)
        meta = {**meta, "zero_vectors_removed": removed, "rows_kept": len(embeddings)}
        order = np.random.default_rng(7).permutation(len(embeddings))
        # Keep a deterministic 3000/1000 split for useful zero-miss resolution.
        n_train = 1200 if fast else min(3000, len(embeddings) - 1000)
        n_queries = 300 if fast else 1000
        train = embeddings[order[:n_train]]
        queries = embeddings[order[n_train : n_train + n_queries]]
        corpora.append(
            (
                "20newsgroups_lsa64",
                train,
                queries,
                {**meta, "split": "seed=7", "holdout": True},
            )
        )
    if "digits" in which:
        from experiments.lane_second_corpus import load_digits_corpus

        embeddings, meta = load_digits_corpus()
        embeddings, removed = _drop_zero_vectors(embeddings)
        meta = {**meta, "zero_vectors_removed": removed, "rows_kept": len(embeddings)}
        order = np.random.default_rng(7).permutation(len(embeddings))
        n_train = 1197
        n_queries = min(600, len(embeddings) - n_train)
        if fast:
            n_train, n_queries = 600, 150
        train = embeddings[order[:n_train]]
        queries = embeddings[order[n_train : n_train + n_queries]]
        corpora.append(
            ("digits64", train, queries, {**meta, "split": "seed=7", "holdout": True})
        )
    if "text" in which:
        from experiments.lane_text_corpus import (
            embed_text,
            load_text_corpus,
            split_text,
        )

        chunks, meta = load_text_corpus()
        train_texts, query_texts = split_text(
            chunks,
            train_size=500 if fast else 770,
            queries=150 if fast else max(1, len(chunks) - 770),
            seed=7,
        )
        train, queries = embed_text(train_texts, query_texts, 64)
        train, train_removed = _drop_zero_vectors(train)
        queries, query_removed = _drop_zero_vectors(queries)
        corpora.append(
            (
                "repo_text_lsa64",
                train,
                queries,
                {
                    **meta,
                    "zero_vectors_removed": train_removed + query_removed,
                    "rows_kept": len(train) + len(queries),
                    "split": "seed=7",
                    "holdout": True,
                },
            )
        )
    return corpora


def run(which: list[str], *, fast: bool = False) -> dict:
    started = time.perf_counter()
    corpus_reports = []
    for name, train, queries, meta in _load_corpora(which, fast=fast):
        corpus_started = time.perf_counter()
        result = sweep_corpus(name, train, queries, meta=meta, fast=fast)
        result["shelf"] = shelf_summary(result["rows"])
        result["elapsed_ms"] = round((time.perf_counter() - corpus_started) * 1000.0, 1)
        corpus_reports.append(result)
    return {
        "schema": SCHEMA,
        "harness_version": HARNESS_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 1),
        "metric_definitions": {
            "recall_at_1": "fraction of queries whose rank-1 key equals exact float64 truth",
            "recall_at_10": "mean set overlap of top-10 keys with exact truth",
            "exact_order_rate": "fraction of queries whose ordered top-10 equals truth",
            "zero_miss_top10_rate": "fraction of queries with all 10 truth keys present",
            "mean_top10_rank_error": "mean absolute rank error of predicted top-10 vs truth top-10",
            "tie_order": "stable sort by ascending squared L2, then training row index",
        },
        "caveat": (
            "Recall and zero-miss rates are measured on the fixed holdout queries "
            "after dropping zero-norm rows. Ties use stable index order; exact "
            "boundary-tie counts are reported per corpus. A zero-miss result on Q "
            "queries only supports an upper miss-rate bound near 3/Q (rule of "
            "three), not a 1e-12 guarantee."
        ),
        "corpora": corpus_reports,
    }


def _print_summary(report: dict) -> None:
    for corpus in report["corpora"]:
        print(f"\n== {corpus['corpus']['name']} ==")
        print(
            f"train={corpus['corpus']['train']} queries={corpus['corpus']['queries']} "
            f"dim={corpus['corpus']['dim']} elapsed={corpus['elapsed_ms']}ms"
        )
        for family, entry in corpus["shelf"]["families"].items():
            if "plateau_recall_at_10" not in entry:
                continue
            shelf = entry.get("within_1e-3")
            near = entry.get("first_zero_miss_and_top1")
            print(
                f"  {family:16s} plateau={entry['plateau_recall_at_10']:.4f} "
                f"shelf_1e-3={shelf['variant'] if shelf else '-'} "
                f"near_exact={near['variant'] if near else '-'}"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--corpora",
        default="20news,digits,text",
        help="comma-separated subset of 20news,digits,text",
    )
    parser.add_argument("--fast", action="store_true", help="smaller split for a smoke run")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    which = [item.strip() for item in args.corpora.split(",") if item.strip()]
    report = run(which, fast=args.fast)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    _print_summary(report)
    print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
