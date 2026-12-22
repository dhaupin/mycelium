"""Compare filtered transaction exact search with and without the payload index.

Builds a deterministic 50,000 x 8D corpus with a loaded payload index, stages
one put and one delete in a transaction, and times filtered
``search_with_budget(k=1000, where={'tenant': 't7'})`` against the forced
full-scan path (``exact_payload_candidates`` disabled).  It also records the
unfiltered transaction search for context.  Every case records a result digest.

    PYTHONPATH=. python3 experiments/transaction_filtered_speed.py \
        --count 50000 --dim 8 --rounds 3 --trials 3 --out /tmp/txn_filtered.json
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import platform
import shutil
import statistics
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from mycelium import MyceliumDB


def _digest(matches) -> str:
    digest = hashlib.sha256()
    for match in matches:
        digest.update(match.key.encode("utf-8"))
        digest.update(b"\0")
        digest.update(match.distance.hex().encode("ascii"))
        digest.update(b"\0")
        digest.update(
            json.dumps(match.payload, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
        )
        digest.update(b"\n")
    return digest.hexdigest()


def _timed(function, trials: int):
    samples = []
    result = None
    enabled = gc.isenabled()
    gc.disable()
    try:
        function()
        for _ in range(trials):
            started = time.process_time()
            result = function()
            samples.append((time.process_time() - started) * 1000.0)
    finally:
        if enabled:
            gc.enable()
    return round(statistics.median(samples), 4), result


def _build(root: Path, count: int, dim: int):
    db = MyceliumDB.open(
        root / "txn_filter.npz",
        dim=dim,
        index="flat",
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    rng = np.random.default_rng(20261222)
    vectors = rng.standard_normal((count, dim)).astype(np.float32)
    keys = [f"k{index:05d}" for index in range(count)]
    payloads = [{"tenant": f"t{index % 20}", "n": index} for index in range(count)]
    db.put_many(keys, vectors, payloads)
    db.flush()
    db.build_payload_index()
    db.flush()
    return db, vectors, keys


def run(count: int, dim: int, rounds: int, trials: int) -> dict:
    root = Path(tempfile.mkdtemp(prefix="mycelium-txn-filter-"))
    db, vectors, keys = _build(root, count, dim)
    try:
        query = vectors[0]
        transaction = db.transaction()
        transaction.put(
            "staged-t7",
            query,
            {"tenant": "t7", "n": 1000000},
        )
        transaction.delete(keys[1])
        where = {"tenant": "t7"}
        original = db.store.exact_payload_candidates
        cases = {}
        baseline_rounds = []
        candidate_rounds = []
        unfiltered_rounds = []
        digests = {}

        def indexed():
            return transaction.search_with_budget(query, k=1000, where=where)

        def forced():
            db.store.exact_payload_candidates = lambda where: None
            try:
                return transaction.search_with_budget(query, k=1000, where=where)
            finally:
                db.store.exact_payload_candidates = original

        def unfiltered():
            return transaction.search_with_budget(query, k=5000)

        for round_index in range(rounds):
            order = (("indexed", indexed), ("forced", forced))
            if round_index % 2:
                order = tuple(reversed(order))
            round_values = {}
            for name, function in order:
                elapsed, result = _timed(function, trials)
                round_values[name] = elapsed
                digests[name] = _digest(result.matches)
                cases.setdefault(name, []).append(elapsed)
                if name == "indexed":
                    candidate_rounds.append(elapsed)
                    assert result.explain.fallback == "transaction_scan"
                    assert result.explain.candidates == 2501
                else:
                    baseline_rounds.append(elapsed)
            elapsed, result = _timed(unfiltered, trials)
            round_values["unfiltered"] = elapsed
            unfiltered_rounds.append(elapsed)
            digests["unfiltered"] = _digest(result.matches)
            cases.setdefault("unfiltered", []).append(elapsed)

        median_baseline = statistics.median(baseline_rounds)
        median_candidate = statistics.median(candidate_rounds)
        median_unfiltered = statistics.median(unfiltered_rounds)
        digest_match = digests["indexed"] == digests["forced"]
        return {
            "schema": "mycelium-transaction-filtered-speed@1",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "corpus": {"count": count, "dim": dim, "filter": where, "k": 1000},
            "measurement": {
                "rounds": rounds,
                "trials": trials,
                "clock": "process_time",
                "platform": platform.platform(),
            },
            "cases": cases,
            "median_ms": {
                "forced_scan": round(median_baseline, 4),
                "indexed": round(median_candidate, 4),
                "unfiltered": round(median_unfiltered, 4),
            },
            "speedup": {
                "filtered_vs_forced": round(median_baseline / median_candidate, 3),
                "unfiltered_vs_forced": round(
                    median_baseline / median_unfiltered, 3
                ),
            },
            "digests": digests,
            "digest_match": bool(digest_match),
        }
    finally:
        transaction.rollback()
        db.close()
        shutil.rmtree(root, ignore_errors=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50000)
    parser.add_argument("--dim", type=int, default=8)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    report = run(args.count, args.dim, args.rounds, args.trials)
    print(json.dumps(report, indent=2, sort_keys=True))
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
