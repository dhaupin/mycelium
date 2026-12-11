"""T39: real-corpus lane sweep with held-out queries.

Run: python -m experiments.lane_real
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import mycelium
from experiments.d4_real import load_embeddings
from experiments.lane_sweep import generate_specs
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/lane_real_report.json"
SCORES = ROOT / "labs/data/lane_real_scores.jsonl"
HARNESS_VERSION = "1"


def split_embeddings(embeddings: np.ndarray, train_size: int = 8000, queries: int = 500, seed: int = 7):
    order = np.random.default_rng(seed).permutation(len(embeddings))
    n_train = min(train_size, len(embeddings) - queries)
    train = np.asarray(embeddings[order[:n_train]], dtype=float)
    heldout = np.asarray(embeddings[order[n_train : n_train + queries]], dtype=float)
    return train, heldout


def corpus_hash(train: np.ndarray, queries: np.ndarray) -> str:
    digest = hashlib.sha256()
    digest.update(np.asarray(train, dtype=np.float32).tobytes())
    digest.update(np.asarray(queries, dtype=np.float32).tobytes())
    return digest.hexdigest()


def _topk(distances: np.ndarray, k: int = 10) -> np.ndarray:
    if distances.shape[1] <= k:
        return np.argsort(distances, axis=1)[:, :k]
    part = np.argpartition(distances, k, axis=1)[:, :k]
    order = np.argsort(np.take_along_axis(distances, part, axis=1), axis=1)
    return np.take_along_axis(part, order, axis=1)


def evaluate_spec(spec: LaneSpec, train: np.ndarray, queries: np.ndarray) -> dict:
    transform = spec.make_transform()
    fitted = transform.forward(train)
    query_vectors = transform.forward(queries)
    codec = spec.make_codec()
    start = time.perf_counter()
    codec.fit(fitted)
    fit_ms = (time.perf_counter() - start) * 1000

    start = time.perf_counter()
    codes = [codec.encode(vector) for vector in fitted]
    encode_ms = (time.perf_counter() - start) * 1000

    start = time.perf_counter()
    decoded = np.asarray([codec.decode(code) for code in codes], dtype=float)
    decode_ms = (time.perf_counter() - start) * 1000

    mse = float(np.mean(np.sum((fitted - decoded) ** 2, axis=1)))
    start = time.perf_counter()
    truth = _topk(
        np.sum((fitted[None, :, :] - query_vectors[:, None, :]) ** 2, axis=2)
    )
    # Keep the query unquantized. The store search path does this; the old
    # lane evaluator encoded and decoded the query, which hid ADC gains.
    distances = (
        np.sum(query_vectors**2, axis=1)[:, None]
        + np.sum(decoded**2, axis=1)[None, :]
        - 2.0 * query_vectors @ decoded.T
    )
    predicted = _topk(distances)
    search_ms = (time.perf_counter() - start) * 1000
    hits = sum(
        len(set(predicted[row]) & set(truth[row])) for row in range(len(queries))
    )
    recall = hits / (len(queries) * 10)

    return {
        "bytes_per_code": int(codec.nbytes),
        "compression_ratio": round(float(codec.compression_ratio), 6),
        "mse": round(mse, 8),
        "recall_at_10": round(float(recall), 6),
        "fit_ms": round(fit_ms, 2),
        "encode_ms": round(encode_ms, 2),
        "decode_ms": round(decode_ms, 2),
        "search_ms": round(search_ms, 2),
    }


def dominates(left: dict, right: dict) -> bool:
    a = left["metrics"]
    b = right["metrics"]
    no_worse = (
        a["bytes_per_code"] <= b["bytes_per_code"]
        and a["mse"] <= b["mse"]
        and a["recall_at_10"] >= b["recall_at_10"]
    )
    strictly_better = (
        a["bytes_per_code"] < b["bytes_per_code"]
        or a["mse"] < b["mse"]
        or a["recall_at_10"] > b["recall_at_10"]
    )
    return no_worse and strictly_better


def pareto_frontier(rows: list[dict]) -> list[dict]:
    passed = [row for row in rows if row.get("status") == "ok"]
    return sorted(
        [
            row
            for row in passed
            if not any(dominates(other, row) for other in passed if other is not row)
        ],
        key=lambda row: (row["metrics"]["bytes_per_code"], row["metrics"]["mse"]),
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", type=int, default=2000)
    parser.add_argument("--queries", type=int, default=300)
    args = parser.parse_args()

    embeddings, meta = load_embeddings(64, seed=7)
    train, queries = split_embeddings(embeddings, args.train, args.queries)
    digest = corpus_hash(train, queries)
    rows = []
    for spec in generate_specs(train.shape[1]):
        row = {
            "lane_id": spec.lane_id(),
            "spec": spec.to_dict(),
            "spec_hash": spec.spec_hash(),
            "corpus_hash": digest,
            "code_version": mycelium.__version__,
            "harness_version": HARNESS_VERSION,
        }
        try:
            row["metrics"] = evaluate_spec(spec, train, queries)
            row["status"] = "ok"
        except Exception as error:
            row["status"] = "failed"
            row["error"] = f"{type(error).__name__}: {error}"
        rows.append(row)
    rows.sort(key=lambda row: row["lane_id"])
    frontier = pareto_frontier(rows)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "harness_version": HARNESS_VERSION,
        "code_version": mycelium.__version__,
        "dataset": {
            **meta,
            "train": len(train),
            "queries": len(queries),
            "seed": 7,
            "holdout": True,
        },
        "corpus": {
            "hash": digest,
            "dim": int(train.shape[1]),
            "train": len(train),
            "queries": len(queries),
        },
        "candidates": len(rows),
        "passed": sum(1 for row in rows if row["status"] == "ok"),
        "failed": sum(1 for row in rows if row["status"] == "failed"),
        "pareto_count": len(frontier),
        "pareto": frontier,
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    SCORES.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "source": meta["source"],
                "train": len(train),
                "queries": len(queries),
                "passed": report["passed"],
                "failed": report["failed"],
                "pareto_count": report["pareto_count"],
            },
            indent=2,
        )
    )
    for row in frontier[:12]:
        metrics = row["metrics"]
        print(
            f"{row['lane_id']}: {metrics['bytes_per_code']} B, "
            f"MSE {metrics['mse']:.6f}, recall@10 {metrics['recall_at_10']:.4f}"
        )


if __name__ == "__main__":
    main()
