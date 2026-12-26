"""T33: sweep E8/D4 lane parameters on a fixed corpus.

Run from the repository root:

    python -m experiments.lane_sweep
    python -m experiments.lane_sweep --force
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import mycelium
from mycelium.lane_lab import (
    build_corpus,
    build_profile,
    conformance,
    corpus_hash,
    evaluate_lane,
    generate_specs,
    profile_names,
    run_spec,
)
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.lane_rate_floor import rate_floor_fields  # noqa: E402

REPORT = ROOT / "labs/data/lane_sweep_report.json"
SCORES = ROOT / "labs/data/lane_scores.jsonl"
HARNESS_VERSION = "1"
TIMING_FIELDS = frozenset({"fit_ms", "encode_ms", "decode_ms", "search_ms"})
# ``within_budget`` compares a measured search time with a threshold, so it is
# timing-derived noise even though its name does not end in ``_ms``.
TIMING_DERIVED_FIELDS = frozenset({"within_budget"})
RATE_FLOOR_FORMULA = "max(log2(N/10), (d/2) * log2(var / MSE)); ratio = bytes * 8 / floor_bits"


def timing_free_report(report: dict) -> dict:
    """Drop everything that changes between runs, so two machines can diff bytes.

    ``generated_at``, the cache flag, and the four millisecond fields vary by host
    and by run. The remaining metrics are deterministic for a pinned corpus.
    """
    out = copy.deepcopy(report)
    out.pop("generated_at", None)
    out.pop("cached", None)

    def strip(node) -> None:
        if isinstance(node, dict):
            for key in list(node):
                if (
                    key in TIMING_FIELDS
                    or key in TIMING_DERIVED_FIELDS
                    or key == "cached"
                ):
                    del node[key]
                else:
                    strip(node[key])
        elif isinstance(node, list):
            for item in node:
                strip(item)

    strip(out)
    out["timing_free"] = True
    return out


def cache_key(spec: LaneSpec, corpus_digest: str) -> str:
    return "|".join(
        [
            spec.spec_hash(),
            corpus_digest,
            mycelium.__version__,
            HARNESS_VERSION,
        ]
    )


def load_cache(path: Path = SCORES) -> dict:
    cached = {}
    if not Path(path).exists():
        return cached
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("status") == "ok" and row.get("cache_key"):
            cached[row["cache_key"]] = row
    return cached


def dominates(left: dict, right: dict) -> bool:
    a = left["metrics"]
    b = right["metrics"]
    no_worse = (
        a["bytes_per_code"] <= b["bytes_per_code"]
        and a["mse"] <= b["mse"]
        and a["self_hit"] >= b["self_hit"]
    )
    strictly_better = (
        a["bytes_per_code"] < b["bytes_per_code"]
        or a["mse"] < b["mse"]
        or a["self_hit"] > b["self_hit"]
    )
    return no_worse and strictly_better


def pareto_frontier(rows: list[dict]) -> list[dict]:
    passed = [row for row in rows if row.get("status") == "ok"]
    frontier = [
        row
        for row in passed
        if not any(dominates(other, row) for other in passed if other is not row)
    ]
    return sorted(frontier, key=lambda row: (row["metrics"]["bytes_per_code"], row["metrics"]["mse"]))


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--dim", type=int, default=64, help="vector dimension (ignored with --profile)")
    parser.add_argument("--samples", type=int, default=128, help="corpus samples (ignored with --profile)")
    parser.add_argument(
        "--profile",
        choices=profile_names(),
        help="named fixed profile; uses its train and held-out queries",
    )
    parser.add_argument("--transform", default="identity", help="lane transform name")
    parser.add_argument("--transform-seed", type=int, default=0, help="transform seed")
    parser.add_argument("--outlier-dims", type=int, default=0, help="leading outlier dimensions")
    parser.add_argument("--outlier-scale", type=float, default=1.0, help="outlier scale")
    parser.add_argument("--force", action="store_true", help="ignore cached scores")
    parser.add_argument(
        "--search-budget-ms",
        type=float,
        default=5.0,
        help="search-time budget in milliseconds for the within_budget flag",
    )
    parser.add_argument(
        "--timing-free",
        action="store_true",
        help="omit timestamps and milliseconds so the report is byte-comparable",
    )
    parser.add_argument(
        "--out", type=Path, default=None, help="report path"
    )
    parser.add_argument(
        "--scores-out", type=Path, default=None, help="score cache path"
    )
    args = parser.parse_args()
    if args.search_budget_ms <= 0:
        parser.error("--search-budget-ms must be positive")

    profile = None
    if args.profile:
        if args.outlier_dims or args.outlier_scale != 1.0:
            parser.error("--profile cannot be combined with outlier options")
        profile = build_profile(args.profile)
        corpus = profile["train"]
        digest = profile["hash"]
        dim = int(profile["dim"])
        out = args.out or ROOT / "labs" / "data" / f"lane_sweep_{args.profile}.json"
        scores_out = args.scores_out or ROOT / "labs" / "data" / f"lane_scores_{args.profile}.jsonl"
    else:
        corpus = build_corpus(
            args.dim,
            args.samples,
            outlier_dims=args.outlier_dims,
            outlier_scale=args.outlier_scale,
        )
        digest = corpus_hash(corpus)
        dim = args.dim
        out = args.out or REPORT
        scores_out = args.scores_out or SCORES
    cached = {} if args.force else load_cache(scores_out)
    specs = generate_specs(dim, args.transform, args.transform_seed)
    rows = []
    for spec in specs:
        key = cache_key(spec, digest)
        if key in cached:
            cached_row = dict(cached[key])
            cached_row["cached"] = True
            rows.append(cached_row)
            continue
        row = {
            "lane_id": spec.lane_id(),
            "spec": spec.to_dict(),
            "spec_hash": spec.spec_hash(),
            "corpus_hash": digest,
            "code_version": mycelium.__version__,
            "harness_version": HARNESS_VERSION,
            "cache_key": key,
            "cached": False,
        }
        try:
            row["metrics"] = (
                evaluate_lane(spec, profile) if profile is not None else run_spec(spec, corpus)
            )
            row["status"] = "ok"
        except Exception as error:
            row["status"] = "failed"
            row["error"] = f"{type(error).__name__}: {error}"
        rows.append(row)

    rows.sort(key=lambda row: row["lane_id"])
    frontier = pareto_frontier(rows)
    values = np.asarray(corpus, dtype=float)
    variance = float(np.mean(np.var(values, axis=0)))
    count = int(len(values))
    budget_ms = float(args.search_budget_ms)
    frontier_rows = []
    for row in frontier:
        metrics = row["metrics"]
        search_ms = metrics.get("search_ms")
        fields = rate_floor_fields(
            dim,
            count,
            variance,
            float(metrics["mse"]),
            int(metrics["bytes_per_code"]),
            search_ms=search_ms,
            budget_ms=budget_ms,
        )
        row["floor_bits"] = fields["floor_bits"]
        row["rate_floor_ratio"] = fields["rate_floor_ratio"]
        if "within_budget" in fields:
            row["within_budget"] = fields["within_budget"]
        frontier_rows.append(
            {
                "lane_id": row["lane_id"],
                "spec_hash": row.get("spec_hash"),
                "bytes_per_code": int(metrics["bytes_per_code"]),
                "mse": float(metrics["mse"]),
                "recall_at_10": metrics.get("recall_at_10"),
                "self_hit": metrics.get("self_hit"),
                "search_ms": search_ms,
                "floor_bits": fields["floor_bits"],
                "rate_floor_ratio": fields["rate_floor_ratio"],
                "within_budget": fields.get("within_budget"),
            }
        )
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "harness_version": HARNESS_VERSION,
        "code_version": mycelium.__version__,
        "corpus": {
            "hash": digest,
            "dim": dim,
            "samples": int(len(corpus)),
            "queries": int(profile.get("query_count") or 0) if profile else 0,
            "clusters": int(profile.get("clusters") or 0) if profile else 8,
            "seed": int(profile.get("seed") or 0) if profile else 33,
            "profile": args.profile,
            "self_queries": bool(profile.get("self_queries")) if profile else True,
            "transform": args.transform,
            "transform_seed": args.transform_seed,
            "outlier_dims": args.outlier_dims,
            "outlier_scale": args.outlier_scale,
        },
        "candidates": len(rows),
        "passed": sum(1 for row in rows if row["status"] == "ok"),
        "failed": sum(1 for row in rows if row["status"] == "failed"),
        "cached": sum(1 for row in rows if row.get("cached")),
        "pareto_count": len(frontier),
        "pareto": frontier,
        "search_budget_ms": budget_ms,
        "rate_floor": {
            "formula": RATE_FLOOR_FORMULA,
            "dim": dim,
            "count": count,
            "variance": round(variance, 6),
        },
        "frontier": frontier_rows,
    }
    if args.timing_free:
        report = timing_free_report(report)
    out.parent.mkdir(parents=True, exist_ok=True)
    scores_out.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    out.write_text(f"{json.dumps(report, indent=2)}\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "candidates": report["candidates"],
                "passed": report["passed"],
                "failed": report["failed"],
                "pareto_count": report["pareto_count"],
                "best_mse": min(
                    (row["metrics"]["mse"] for row in frontier), default=None
                ),
                "best_bytes": min(
                    (row["metrics"]["bytes_per_code"] for row in frontier), default=None
                ),
            },
            indent=2,
        )
    )
    for row in frontier[:12]:
        metrics = row["metrics"]
        print(
            f"{row['lane_id']}: {metrics['bytes_per_code']} B, "
            f"MSE {metrics['mse']:.6f}, self-hit {metrics['self_hit']:.3f}"
        )


if __name__ == "__main__":
    main()
