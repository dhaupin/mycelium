"""Bounded probe: default E8 6+5 vs E8 7+5 and D4 alternatives.

Reuses the T39 real-corpus harness (`load_embeddings`, `split_embeddings`,
`evaluate_spec`) without touching its committed report.

Run: python -m experiments.lane_probe
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import mycelium
from experiments.d4_real import load_embeddings
from experiments.lane_real import corpus_hash, evaluate_spec, split_embeddings
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/lane_probe_e8d4_20261209.json"

LANES = (
    "e8.v1.d64.b8.q6.r5",
    "e8.v1.d64.b8.q7.r5",
    "d4.v1.d64.b4.q7",
    "d4.v1.d64.b4.q8",
)
SEEDS = (7, 11, 23)
TRAIN = 2000
QUERIES = 300


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=REPORT)
    args = parser.parse_args()

    embeddings, meta = load_embeddings(64, seed=7)
    runs = []
    for seed in SEEDS:
        train, queries = split_embeddings(embeddings, TRAIN, QUERIES, seed=seed)
        rows = {}
        for lane_id in LANES:
            spec = LaneSpec.from_lane_id(lane_id)
            rows[lane_id] = {
                "spec": spec.to_dict(),
                "spec_hash": spec.spec_hash(),
                "metrics": evaluate_spec(spec, train, queries),
            }
        runs.append(
            {
                "seed": seed,
                "corpus": {
                    "hash": corpus_hash(train, queries),
                    "train": len(train),
                    "queries": len(queries),
                },
                "lanes": rows,
            }
        )

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "code_version": mycelium.__version__,
        "harness": "experiments.lane_real.evaluate_spec",
        "dataset": {**meta, "holdout": True},
        "seeds": list(SEEDS),
        "runs": runs,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"dataset: {meta['source']} {meta['dim']}D, seed=7")
    print(f"{'lane':22} {'seed':>4} {'B':>4} {'MSE':>10} {'recall@10':>10} {'search_ms':>10}")
    for run in runs:
        for lane_id in LANES:
            metrics = run["lanes"][lane_id]["metrics"]
            print(
                f"{lane_id:22} {run['seed']:>4} "
                f"{metrics['bytes_per_code']:>4} "
                f"{metrics['mse']:>10.3e} "
                f"{metrics['recall_at_10']:>10.4f} "
                f"{metrics['search_ms']:>10.2f}"
            )


if __name__ == "__main__":
    main()
