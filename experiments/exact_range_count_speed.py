"""Measure same-field ``$and`` range counts from bounds against key sets.

The 50,000-row payload index holds unique ``n`` values and 1,000 repeating
``m`` and ``name<number>`` values. Each case compares the old key-set count
(``len(exact_candidate_keys(...))``) with the exact count from ordered bounds.
Each case is warmed once and timed over ``--repeats`` CPU trials.

    PYTHONPATH=. python3 experiments/exact_range_count_speed.py \
        --count 50000 --repeats 7 --out labs/data/exact_range_count_50k.json
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import statistics
import time
from pathlib import Path

from mycelium.payload_index import (
    PayloadIndex,
    exact_candidate_count,
    exact_candidate_count_in_range,
    exact_candidate_keys,
)


def cases(count: int):
    return (
        (
            "count_n_range_and",
            {"$and": [{"n": {"$gte": count - 5000}}, {"n": {"$lt": count}}]},
            None,
            None,
        ),
        (
            "count_n_range_and_ne",
            {
                "$and": [
                    {"n": {"$gte": count - 5000}},
                    {"n": {"$lt": count}},
                    {"n": {"$ne": count - 2500}},
                ]
            },
            None,
            None,
        ),
        (
            "count_m_range_and",
            {"$and": [{"m": {"$gte": 500}}, {"m": {"$lt": 600}}]},
            None,
            None,
        ),
        (
            "count_s_range_and",
            {
                "$and": [
                    {"s": {"$gte": "name0500"}},
                    {"s": {"$lt": "name0600"}},
                ]
            },
            None,
            None,
        ),
        (
            "count_n_range_and_key_window",
            {
                "$and": [
                    {"n": {"$gte": count - 10000}},
                    {"n": {"$lt": count}},
                ]
            },
            "k42000",
            "k47000",
        ),
        (
            "count_n_single_bound_keys_reference",
            {"n": {"$gte": count - 5000}},
            None,
            None,
        ),
    )


def digest(keys) -> str:
    text = json.dumps(sorted(keys), separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def timed(function, repeats: int):
    function()
    samples = []
    result = None
    enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(repeats):
            started = time.process_time()
            result = function()
            samples.append((time.process_time() - started) * 1000.0)
    finally:
        if enabled:
            gc.enable()
    return round(min(samples), 4), round(statistics.median(samples), 4), result


def key_window_count(where, index, low, high) -> int:
    keys = exact_candidate_keys(where, index)
    if keys is None:
        raise AssertionError("range shape fell back")
    return sum(1 for key in keys if low <= key < high)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50_000)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    keys = [f"k{index:05d}" for index in range(args.count)]
    payloads = [
        {
            "n": index,
            "m": index % 1000,
            "s": f"name{index % 1000:04d}",
        }
        for index in range(args.count)
    ]
    index = PayloadIndex(keys, payloads)
    rows = []
    for name, where, low, high in cases(args.count):
        if low is None:
            old_fn = lambda where=where: len(exact_candidate_keys(where, index))
            new_fn = lambda where=where: exact_candidate_count(where, index)
        else:
            old_fn = lambda where=where, low=low, high=high: key_window_count(
                where, index, low, high
            )
            new_fn = lambda where=where, low=low, high=high: (
                exact_candidate_count_in_range(where, index, low, high)
            )
        old_best, old_median, old_result = timed(old_fn, args.repeats)
        new_best, new_median, new_result = timed(new_fn, args.repeats)
        assert new_result is not None, name
        assert new_result == old_result, (name, old_result, new_result)
        candidates = exact_candidate_keys(where, index)
        assert candidates is not None
        rows.append(
            {
                "case": name,
                "where": where,
                "low": low,
                "high": high,
                "matches": new_result,
                "digest": digest(candidates),
                "old_best_ms": old_best,
                "old_median_ms": old_median,
                "new_best_ms": new_best,
                "new_median_ms": new_median,
                "median_speedup": round(old_median / new_median, 2),
            }
        )
        print(
            f"{name:32s} old {old_median:8.4f} ms  "
            f"new {new_median:8.4f} ms  "
            f"speedup {old_median / new_median:6.2f}x  matches {new_result}"
        )
    report = {
        "schema": "mycelium-exact-range-count-speed@1",
        "corpus": {"count": args.count, "repeats": args.repeats},
        "results": rows,
    }
    if args.out:
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
