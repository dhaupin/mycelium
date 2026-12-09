"""T59 receipt: ordered and negative payload-index candidates."""

from __future__ import annotations

import argparse
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/range_index_receipt.json"
DIM = 8
COUNT = 10_000
K = 7
RANGE = {"score": {"$gte": 50.0, "$lt": 60.0}}
NEGATIVE = {"bucket": {"$ne": 2}}
COMPOUND = {"$and": [{"bucket": 2}, {"score": {"$gte": 50.0}}, {"score": {"$lt": 60.0}}]}
SCAN_ONLY = {"score": {"$gte": True}}


def _vectors() -> np.ndarray:
    rows = np.arange(COUNT, dtype=float)[:, None]
    columns = np.arange(DIM, dtype=float)[None, :]
    return (rows * 0.0009 + columns * 0.011).astype(float)


def _payloads() -> list[dict]:
    return [
        {
            "bucket": index % 5,
            "score": index * 0.01,
            "source": "even" if index % 2 == 0 else "odd",
        }
        for index in range(COUNT)
    ]


def _reference(db, query, where):
    from mycelium.filters import compile_where

    predicate = compile_where(where)
    matches = db.store.nearest(query, k=len(db))
    return [match for match in matches if predicate(match.payload)][:K]


def build(output: Path) -> dict:
    from mycelium import MyceliumDB

    vectors = _vectors()
    payloads = _payloads()
    with tempfile.TemporaryDirectory(prefix="mycelium-range-index-") as temporary:
        path = Path(temporary) / "db.npz"
        with MyceliumDB.open(path, dim=DIM, auto_flush=False) as db:
            db.put_many([f"k{index:05d}" for index in range(COUNT)], vectors, payloads)
            range_plan = db.plan_filter(RANGE)
            negative_plan = db.plan_filter(NEGATIVE)
            compound_plan = db.plan_filter(COMPOUND)
            scan_plan = db.plan_filter(SCAN_ONLY)
            range_hits = db.search(vectors[0], k=K, where=RANGE)
            negative_hits = db.search(vectors[0], k=K, where=NEGATIVE)
            compound_hits = db.search(vectors[0], k=K, where=COMPOUND)
            range_reference = _reference(db, vectors[0], RANGE)
            negative_reference = _reference(db, vectors[0], NEGATIVE)
            compound_reference = _reference(db, vectors[0], COMPOUND)
            stats = db.payload_index_stats()

    checks = {
        "range_plan": range_plan["mode"] == "index",
        "negative_plan": negative_plan["mode"] == "index",
        "compound_plan": compound_plan["mode"] == "index",
        "scan_plan": scan_plan["mode"] == "scan",
        "range_matches_reference": [hit.key for hit in range_hits]
        == [hit.key for hit in range_reference],
        "negative_matches_reference": [hit.key for hit in negative_hits]
        == [hit.key for hit in negative_reference],
        "compound_matches_reference": [hit.key for hit in compound_hits]
        == [hit.key for hit in compound_reference],
        "stats_built": stats["built"] is True,
    }
    if not all(checks.values()):
        raise RuntimeError(f"range index receipt check failed: {checks}")

    report = {
        "schema": "mycelium-range-index-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "count": COUNT,
        "k": K,
        "range": RANGE,
        "negative": NEGATIVE,
        "compound": COMPOUND,
        "plans": {
            "range": range_plan,
            "negative": negative_plan,
            "compound": compound_plan,
            "scan": scan_plan,
        },
        "index": {"range": [hit.key for hit in range_hits]},
        "reference": {"range": [hit.key for hit in range_reference]},
        "stats": stats,
        "checks": checks,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    report = build(args.output)
    print(json.dumps({"ok": True, "output": str(args.output), "checks": report["checks"]}))


if __name__ == "__main__":
    main()
