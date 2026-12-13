"""T57 receipt: index-assisted search matches the full-scan reference."""

from __future__ import annotations

import argparse
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/filter_index_receipt.json"
DIM = 16
COUNT = 10_000
K = 7
WHERE = {"$and": [{"bucket": 1}, {"i": {"$gte": 1_000}}]}
SCAN_WHERE = {"i": {"$gte": True}}


def _vectors() -> np.ndarray:
    rows = np.arange(COUNT, dtype=float)[:, None]
    columns = np.arange(DIM, dtype=float)[None, :]
    return (rows * 0.0007 + columns * 0.013).astype(float)


def _payloads() -> list[dict]:
    return [
        {"bucket": index % 3, "i": index, "source": "even" if index % 2 == 0 else "odd"}
        for index in range(COUNT)
    ]


def _reference(db, query, where) -> list:
    from mycelium.filters import compile_where

    predicate = compile_where(where)
    matches = db.store.nearest(query, k=len(db))
    return [match for match in matches if predicate(match.payload)][:K]


def build(output: Path) -> dict:
    from mycelium import MyceliumDB

    vectors = _vectors()
    payloads = _payloads()
    with tempfile.TemporaryDirectory(prefix="mycelium-filter-index-") as temporary:
        path = Path(temporary) / "db.npz"
        with MyceliumDB.open(path, dim=DIM, auto_flush=False) as db:
            db.put_many([f"k{index:05d}" for index in range(COUNT)], vectors, payloads)
            index_plan = db.plan_filter(WHERE)
            scan_plan = db.plan_filter(SCAN_WHERE)
            index_hits = db.search(vectors[0], k=K, where=WHERE)
            reference = _reference(db, vectors[0], WHERE)
            empty_hits = db.search(vectors[0], k=K, where={"bucket": 99})
            stats = db.payload_index_stats()

            db.put("k00001", vectors[1], {"bucket": 2, "i": 1})
            after_mutation_stats = db.payload_index_stats()
            after_mutation = db.plan_filter({"bucket": 1})

            db.flush()

        with MyceliumDB.open(path, dim=DIM, readonly=True) as reader:
            reopened = reader.plan_filter({"bucket": 1})
            reopened_stats = reader.payload_index_stats()

    reference_keys = [hit.key for hit in reference]
    checks = {
        "index_plan": index_plan["mode"] == "index",
        "scan_plan": scan_plan["mode"] == "scan",
        "index_matches_reference": [hit.key for hit in index_hits] == reference_keys,
        "distances_match_reference": all(
            abs(hit.distance - expected.distance) < 1e-9
            for hit, expected in zip(index_hits, reference)
        ),
        "empty_match": empty_hits == [],
        "stats_built": stats["built"] is True,
        "mutation_updates_index": after_mutation_stats["built"] is True,
        "mutation_candidates": after_mutation["candidate_count"] == 3_332,
        "reopen_uses_index": reopened["mode"] == "index",
        "reopen_stats_built": reopened_stats["built"] is True,
    }
    if not all(checks.values()):
        raise RuntimeError(f"filter index receipt check failed: {checks}")

    report = {
        "schema": "mycelium-filter-index-receipt@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "dim": DIM,
        "count": COUNT,
        "k": K,
        "where": WHERE,
        "scan_where": SCAN_WHERE,
        "index_plan": index_plan,
        "scan_plan": scan_plan,
        "index": {"keys": [hit.key for hit in index_hits]},
        "reference": {"keys": reference_keys},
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
