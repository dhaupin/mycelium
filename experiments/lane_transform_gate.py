"""Multi-corpus gate for the seeded Hadamard lane transform.

This is a screening gate, not a promotion vote. It compares identity and
Hadamard lanes on the real digits holdout and a deterministic outlier corpus.
The synthetic Gaussian corpus is intentionally not used alone: a rotation is
distribution-preserving there, so it cannot show whether a transform helps.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import mycelium
from experiments.lane_real import evaluate_spec
from experiments.lane_second_corpus import load_digits_corpus, split
from experiments.lane_text_corpus import embed_text, load_text_corpus, split_text
from experiments.lane_sweep import build_corpus
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/lane_transform_gate.json"
SEEDS = (7, 11, 23)
LANES = (
    "e8.v1.d64.b8.q6.r5",
    "e8.v1.d64.b8.q7.r5",
    "d4.v1.d64.b4.q6",
)
TRANSFORM_SEED = 123
GAIN = 0.005
TOLERANCE = 0.005


def _lane_with_transform(lane_id: str, transform: str, seed: int) -> LaneSpec:
    base = LaneSpec.from_lane_id(lane_id)
    if transform == "identity":
        return base
    return LaneSpec(
        base.kernel,
        base.dim,
        base.base_bits,
        base.residual_bits,
        transform=transform,
        transform_seed=seed,
    )


def evaluate(rows: list[dict], corpus_name: str, train, queries, seed: int) -> None:
    for lane_id in LANES:
        for transform in ("identity", "hadamard"):
            spec = _lane_with_transform(lane_id, transform, TRANSFORM_SEED)
            metrics = evaluate_spec(spec, train, queries)
            rows.append(
                {
                    "corpus": corpus_name,
                    "seed": seed,
                    "lane": lane_id,
                    "transform": transform,
                    "transform_seed": TRANSFORM_SEED if transform != "identity" else 0,
                    "bytes_per_code": metrics["bytes_per_code"],
                    "mse": metrics["mse"],
                    "recall_at_10": metrics["recall_at_10"],
                }
            )


def summarize(rows: list[dict]) -> list[dict]:
    groups: dict[tuple[str, str], dict[str, list[dict]]] = {}
    for row in rows:
        groups.setdefault((row["corpus"], row["lane"]), {}).setdefault(
            row["transform"], []
        ).append(row)
    summary = []
    for (corpus, lane), by_transform in sorted(groups.items()):
        identity = by_transform.get("identity", [])
        hadamard = by_transform.get("hadamard", [])
        if not identity or not hadamard:
            continue
        identity_recall = sum(row["recall_at_10"] for row in identity) / len(identity)
        hadamard_recall = sum(row["recall_at_10"] for row in hadamard) / len(hadamard)
        identity_mse = sum(row["mse"] for row in identity) / len(identity)
        hadamard_mse = sum(row["mse"] for row in hadamard) / len(hadamard)
        summary.append(
            {
                "corpus": corpus,
                "lane": lane,
                "identity_recall": identity_recall,
                "hadamard_recall": hadamard_recall,
                "recall_delta": hadamard_recall - identity_recall,
                "identity_mse": identity_mse,
                "hadamard_mse": hadamard_mse,
                "mse_delta": hadamard_mse - identity_mse,
                "bytes_equal": all(
                    row["bytes_per_code"] == identity[0]["bytes_per_code"]
                    for row in hadamard
                ),
                "seeds": sorted({row["seed"] for row in identity}),
            }
        )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=str(REPORT))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    rows: list[dict] = []
    embeddings, dataset = load_digits_corpus()
    for seed in SEEDS:
        train, queries = split(embeddings, 1197, 600, seed)
        evaluate(rows, "digits", train, queries, seed)

    synthetic = build_corpus(
        64,
        600,
        clusters=8,
        seed=33,
        outlier_dims=8,
        outlier_scale=8.0,
    )
    for seed in SEEDS:
        rng = np.random.default_rng(seed)
        order = rng.permutation(len(synthetic))
        train = synthetic[order[:450]]
        queries = synthetic[order[450:]]
        evaluate(rows, "synthetic-outlier", train, queries, seed)

    text_chunks, text_dataset = load_text_corpus()
    for seed in SEEDS:
        train_text, query_text = split_text(text_chunks, 900, 300, seed)
        # Short excerpts make the holdout harder than matching a whole chunk
        # against itself; the full-chunk corpus sits at the recall ceiling.
        query_text = [" ".join(text.split()[:40]) for text in query_text]
        train, queries = embed_text(train_text, query_text)
        evaluate(rows, "text-lsa", train, queries, seed)

    summary = summarize(rows)
    finite = all(
        np.isfinite(row[key])
        for row in rows
        for key in ("bytes_per_code", "mse", "recall_at_10")
    )
    deltas = [row["recall_delta"] for row in summary]
    gate = {
        "schema": "mycelium-lane-transform-gate@1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "code_version": mycelium.__version__,
        "transform": "hadamard",
        "transform_seed": TRANSFORM_SEED,
        "corpora": ["digits", "synthetic-outlier", "text-lsa"],
        "dataset": dataset,
        "text_dataset": text_dataset,
        "seeds": list(SEEDS),
        "lanes": list(LANES),
        "rows": rows,
        "summary": summary,
        "gates": {
            "finite": finite,
            "bytes_equal": all(row["bytes_equal"] for row in summary),
            "recall_not_worse": all(delta >= -TOLERANCE for delta in deltas),
            "has_recall_gain": any(delta >= GAIN for delta in deltas),
        },
    }
    gate["passed"] = all(gate["gates"].values())
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(gate, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(gate, indent=2))
    else:
        print(
            f"transform gate: {'pass' if gate['passed'] else 'fail'} "
            f"({len(rows)} evaluations); wrote {output}"
        )
        for row in summary:
            print(
                f"  {row['corpus']:18s} {row['lane']:24s} "
                f"recall {row['identity_recall']:.4f} -> {row['hadamard_recall']:.4f} "
                f"({row['recall_delta']:+.4f}), MSE {row['mse_delta']:+.5f}"
            )


if __name__ == "__main__":
    main()
