"""Measure exact range candidate construction.

A 50,000-row payload index holds unique ``n`` values and 1,000 repeating
``name<number>`` strings. Range filters cover about 10% of the rows. Run the
same script with ``PYTHONPATH`` pointing at a baseline tree and at this tree to
compare. Each case is warmed once, then timed over ``--repeats`` CPU trials;
every candidate set is hashed.

    PYTHONPATH=/tmp/exact-range-base python3 experiments/exact_range_candidates_speed.py \
        --count 50000 --repeats 7 --out /tmp/exact-range-base.json
    PYTHONPATH=. python3 experiments/exact_range_candidates_speed.py \
        --count 50000 --repeats 7 --out /tmp/exact-range-candidate.json
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import statistics
import time

from mycelium.payload_index import PayloadIndex, exact_candidate_keys


def cases(count: int):
    return (
        (
            "exact_n_range",
            {"n": {"$gte": count - 5000, "$lt": count}},
        ),
        (
            "exact_n_range_and",
            {
                "$and": [
                    {"n": {"$gte": count - 5000}},
                    {"n": {"$lt": count}},
                ]
            },
        ),
        (
            "exact_n_range_nested_and",
            {
                "$and": [
                    {
                        "$and": [
                            {"n": {"$gte": count - 5000}},
                            {"n": {"$lt": count}},
                        ]
                    },
                    {"n": {"$gte": count - 4000}},
                ]
            },
        ),
        (
            "exact_s_range",
            {"s": {"$gte": "name0500", "$lt": "name0600"}},
        ),
        (
            "exact_n_single_bound",
            {"n": {"$gte": count - 5000}},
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
            "s": f"name{index % 1000:04d}",
            "g": index % 10,
        }
        for index in range(args.count)
    ]
    index = PayloadIndex(keys, payloads)
    rows = []
    for name, where in cases(args.count):
        best_ms, median_ms, candidates = timed(
            lambda where=where: exact_candidate_keys(where, index),
            args.repeats,
        )
        assert candidates is not None
        rows.append(
            {
                "case": name,
                "where": where,
                "keys": len(candidates),
                "best_ms": best_ms,
                "median_ms": median_ms,
                "digest": digest(candidates),
            }
        )
        print(
            f"{name:28s} best {best_ms:9.4f} ms  "
            f"median {median_ms:9.4f} ms  keys {len(candidates)}"
        )
    report = {
        "schema": "mycelium-exact-range-candidates-speed@1",
        "corpus": {"count": args.count, "repeats": args.repeats},
        "results": rows,
    }
    if args.out:
        from pathlib import Path

        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
