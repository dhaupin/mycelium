"""T42b: larger held-out lane evidence on a second real corpus.

The preferred text corpus (20 Newsgroups) and Olivetti faces both return HTTP
403 in this environment. This harness uses sklearn's bundled digits data as a
second real 64D corpus and a 1197/600 fit/holdout split, which is larger than
the T39 300-query holdout.

Run: python -m experiments.lane_second_corpus
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn.datasets import load_digits

import mycelium
from experiments.lane_real import evaluate_spec, pareto_frontier
from experiments.lane_sweep import generate_specs
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/lane_second_corpus.json"
SCORES = ROOT / "labs/data/lane_second_corpus_scores.jsonl"
SEEDS = (7, 11, 23)
TRAIN = 1197
QUERIES = 600


def load_digits_corpus() -> tuple[np.ndarray, dict]:
    data = load_digits()
    embeddings = data.data.astype(np.float64)
    embeddings = (embeddings - embeddings.mean(axis=0)) / (
        embeddings.std(axis=0) + 1e-9
    )
    return embeddings, {
        "source": "sklearn-digits",
        "documents": int(len(data.data)),
        "dim": int(embeddings.shape[1]),
        "modality": "image-pixels",
        "note": "20 Newsgroups and Olivetti downloads returned HTTP 403",
    }


def split(embeddings: np.ndarray, train_size: int, queries: int, seed: int):
    order = np.random.default_rng(seed).permutation(len(embeddings))
    n_train = min(train_size, len(embeddings) - queries)
    return (
        np.asarray(embeddings[order[:n_train]], dtype=float),
        np.asarray(embeddings[order[n_train : n_train + queries]], dtype=float),
    )


def corpus_hash(train: np.ndarray, queries: np.ndarray) -> str:
    digest = hashlib.sha256()
    digest.update(np.asarray(train, dtype=np.float32).tobytes())
    digest.update(np.asarray(queries, dtype=np.float32).tobytes())
    return digest.hexdigest()


def summary(rows: list[dict]) -> dict:
    """Mean and per-seed metrics for the lanes named in the promotion proposal."""
    wanted = {
        "e8.v1.d64.b8.q6.r5": "default",
        "e8.v1.d64.b8.q7.r5": "candidate",
        "d4.v1.d64.b4.q8": "d4_8bit",
    }
    result: dict[str, dict] = {}
    for lane_id, label in wanted.items():
        metrics = [row["metrics"] for row in rows if row["lane_id"] == lane_id]
        if not metrics:
            continue
        result[label] = {
            "lane_id": lane_id,
            "runs": len(metrics),
            "bytes_per_code": int(metrics[0]["bytes_per_code"]),
            "mean": {
                key: round(float(np.mean([m[key] for m in metrics])), 8)
                for key in ("mse", "recall_at_10", "search_ms")
            },
            "per_seed": [
                {
                    "seed": row["seed"],
                    "mse": row["metrics"]["mse"],
                    "recall_at_10": row["metrics"]["recall_at_10"],
                }
                for row in rows
                if row["lane_id"] == lane_id
            ],
        }
    default = result.get("default")
    candidate = result.get("candidate")
    if default and candidate:
        result["delta"] = {
            "bytes_per_code": candidate["bytes_per_code"] - default["bytes_per_code"],
            "mse": round(candidate["mean"]["mse"] - default["mean"]["mse"], 8),
            "recall_at_10": round(
                candidate["mean"]["recall_at_10"] - default["mean"]["recall_at_10"], 6
            ),
        }
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", type=int, default=TRAIN)
    parser.add_argument("--queries", type=int, default=QUERIES)
    parser.add_argument("--seeds", default=",".join(map(str, SEEDS)))
    parser.add_argument("--transform", default="identity")
    parser.add_argument("--transform-seed", type=int, default=0)
    args = parser.parse_args()
    seeds = tuple(int(value) for value in args.seeds.split(",") if value)

    embeddings, dataset = load_digits_corpus()
    specs = generate_specs(
        embeddings.shape[1], args.transform, args.transform_seed
    )
    rows: list[dict] = []
    splits: list[dict] = []
    for seed in seeds:
        train, queries = split(embeddings, args.train, args.queries, seed)
        digest = corpus_hash(train, queries)
        splits.append(
            {
                "seed": seed,
                "train": len(train),
                "queries": len(queries),
                "hash": digest,
            }
        )
        for spec in specs:
            row = {
                "seed": seed,
                "lane_id": spec.lane_id(),
                "spec": spec.to_dict(),
                "spec_hash": spec.spec_hash(),
                "corpus_hash": digest,
                "code_version": mycelium.__version__,
                "harness_version": "t42b-1",
            }
            try:
                row["metrics"] = evaluate_spec(spec, train, queries)
                row["status"] = "ok"
            except Exception as error:
                row["status"] = "failed"
                row["error"] = f"{type(error).__name__}: {error}"
            rows.append(row)

    per_seed_frontiers = {
        str(seed): [
            row["lane_id"]
            for row in pareto_frontier([row for row in rows if row["seed"] == seed])
        ]
        for seed in seeds
    }
    pareto_lane_ids = sorted(
        {lane_id for lane_ids in per_seed_frontiers.values() for lane_id in lane_ids}
    )
    failed = [row for row in rows if row["status"] == "failed"]
    report = {
        "schema": "mycelium-lane-second-corpus@1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "harness_version": "t42b-1",
        "code_version": mycelium.__version__,
        "dataset": dataset,
        "fit": args.train,
        "queries": args.queries,
        "seeds": list(seeds),
        "transform": args.transform,
        "transform_seed": args.transform_seed,
        "candidates": len(specs),
        "evaluations": len(rows),
        "passed": len(rows) - len(failed),
        "failed": len(failed),
        "splits": splits,
        "pareto_count": len(pareto_lane_ids),
        "pareto_lane_ids": pareto_lane_ids,
        "per_seed_pareto": per_seed_frontiers,
        "proposal": summary(rows),
        "failed_lanes": sorted({row["lane_id"] for row in failed}),
        "caveat": (
            "Second real corpus is sklearn digits (image-pixel modality), not "
            "text. 20 Newsgroups and Olivetti downloads returned HTTP 403. "
            "This is a larger held-out set, not cross-domain text evidence."
        ),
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
                "source": dataset["source"],
                "fit": args.train,
                "queries": args.queries,
                "seeds": list(seeds),
                "candidates": len(specs),
                "passed": report["passed"],
                "failed": report["failed"],
                "pareto_count": report["pareto_count"],
            },
            indent=2,
        )
    )
    print(json.dumps(report["proposal"], indent=2))


if __name__ == "__main__":
    main()
