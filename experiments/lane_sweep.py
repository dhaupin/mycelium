"""T33: sweep E8/D4 lane parameters on a fixed corpus.

Run from the repository root:

    python -m experiments.lane_sweep
    python -m experiments.lane_sweep --force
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
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/lane_sweep_report.json"
SCORES = ROOT / "labs/data/lane_scores.jsonl"
HARNESS_VERSION = "1"


def build_corpus(
    dim: int = 64,
    samples: int = 128,
    clusters: int = 8,
    seed: int = 33,
    outlier_dims: int = 0,
    outlier_scale: float = 1.0,
):
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(clusters, dim))
    labels = rng.integers(0, clusters, size=samples)
    corpus = centers[labels] + 0.35 * rng.normal(size=(samples, dim))
    if outlier_dims:
        corpus[:, : min(int(outlier_dims), dim)] *= float(outlier_scale)
    return corpus


def corpus_hash(corpus: np.ndarray) -> str:
    return hashlib.sha256(np.asarray(corpus, dtype=np.float32).tobytes()).hexdigest()


def generate_specs(
    dim: int = 64,
    transform: str = "identity",
    transform_seed: int = 0,
) -> list[LaneSpec]:
    specs = [
        LaneSpec("d4", dim, bits, transform=transform, transform_seed=transform_seed)
        for bits in range(2, 9)
    ]
    specs.extend(
        LaneSpec(
            "e8",
            dim,
            base,
            residual,
            transform=transform,
            transform_seed=transform_seed,
        )
        for base in range(2, 9)
        for residual in range(2, 9)
    )
    unique = {spec.spec_hash(): spec for spec in specs}
    return [unique[key] for key in sorted(unique)]


def conformance(spec: LaneSpec, corpus: np.ndarray) -> None:
    transform = spec.make_transform()
    fitted = transform.forward(corpus)
    codec = spec.make_codec()
    codec.fit(fitted[: min(8, len(fitted))])
    code = codec.encode(fitted[0])
    if len(code) != codec.nbytes:
        raise ValueError("code length does not match nbytes")
    if codec.encode(fitted[0]) != code:
        raise ValueError("codec is not deterministic")
    decoded = codec.decode(code)
    if decoded.shape != (spec.dim,) or not np.all(np.isfinite(decoded)):
        raise ValueError("decode returned an invalid vector")


def run_spec(spec: LaneSpec, corpus: np.ndarray) -> dict:
    conformance(spec, corpus)
    transform = spec.make_transform()
    fitted = transform.forward(corpus)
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

    distances_to_truth = np.sum((fitted - decoded) ** 2, axis=1)
    mse = float(np.mean(distances_to_truth))
    queries = fitted[: min(32, len(fitted))]
    start = time.perf_counter()
    # Query vectors stay unquantized. This matches the store search path; the
    # old harness decoded the query too and under-reported asymmetric recall.
    pairwise = np.sum((decoded[None, :, :] - queries[:, None, :]) ** 2, axis=2)
    top = np.argmin(pairwise, axis=1)
    search_ms = (time.perf_counter() - start) * 1000
    self_hit = float(np.mean(top == np.arange(len(queries))))

    return {
        "bytes_per_code": int(codec.nbytes),
        "compression_ratio": float(codec.compression_ratio),
        "mse": round(mse, 8),
        "self_hit": round(self_hit, 6),
        "fit_ms": round(fit_ms, 2),
        "encode_ms": round(encode_ms, 2),
        "decode_ms": round(decode_ms, 2),
        "search_ms": round(search_ms, 2),
    }


def cache_key(spec: LaneSpec, corpus_digest: str) -> str:
    return "|".join(
        [
            spec.spec_hash(),
            corpus_digest,
            mycelium.__version__,
            HARNESS_VERSION,
        ]
    )


def load_cache() -> dict:
    cached = {}
    if not SCORES.exists():
        return cached
    for line in SCORES.read_text(encoding="utf-8").splitlines():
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
    parser.add_argument("--dim", type=int, default=64, help="vector dimension")
    parser.add_argument("--samples", type=int, default=128, help="corpus samples")
    parser.add_argument("--transform", default="identity", help="lane transform name")
    parser.add_argument("--transform-seed", type=int, default=0, help="transform seed")
    parser.add_argument("--outlier-dims", type=int, default=0, help="leading outlier dimensions")
    parser.add_argument("--outlier-scale", type=float, default=1.0, help="outlier scale")
    parser.add_argument("--force", action="store_true", help="ignore cached scores")
    args = parser.parse_args()

    corpus = build_corpus(
        args.dim,
        args.samples,
        outlier_dims=args.outlier_dims,
        outlier_scale=args.outlier_scale,
    )
    digest = corpus_hash(corpus)
    cached = {} if args.force else load_cache()
    specs = generate_specs(args.dim, args.transform, args.transform_seed)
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
            row["metrics"] = run_spec(spec, corpus)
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
        "corpus": {
            "hash": digest,
            "dim": args.dim,
            "samples": args.samples,
            "clusters": 8,
            "seed": 33,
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
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    SCORES.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    REPORT.write_text(f"{json.dumps(report, indent=2)}\n", encoding="utf-8")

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
