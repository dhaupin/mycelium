"""Measure cross-field ``$and`` plans with a small equality posting.

The 50,000-row payload index has 20 equal groups and unique ordered ``n``
values. Each case compares exact candidate planning before and after the
small-posting range filter. Every case is warmed once and timed over
``--repeats`` CPU trials; answers are checked against brute force and hashed.

    PYTHONPATH=/tmp/engine-wins-base python3 experiments/payload_cross_field_and_speed.py \
        --count 50000 --repeats 7 --out /tmp/payload-and-base.json
    PYTHONPATH=. python3 experiments/payload_cross_field_and_speed.py \
        --count 50000 --repeats 7 --out /tmp/payload-and-candidate.json
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import statistics
import time
from pathlib import Path

from mycelium.filters import matches
from mycelium.payload_index import PayloadIndex, exact_candidate_keys


def cases(count: int):
    return (
        (
            "eq_wide_all",
            {"$and": [{"g": "g00"}, {"n": {"$gte": 0}}]},
        ),
        (
            "eq_wide_lower",
            {"$and": [{"g": "g00"}, {"n": {"$gte": count // 10}}]},
        ),
        (
            "eq_wide_upper",
            {"$and": [{"g": "g00"}, {"n": {"$lt": count - count // 10}}]},
        ),
        (
            "eq_mid_range",
            {
                "$and": [
                    {"g": "g00"},
                    {"n": {"$gte": count * 2 // 5}},
                    {"n": {"$lt": count * 4 // 5}},
                ]
            },
        ),
        (
            "eq_wide_string",
            {
                "$and": [
                    {"g": "g00"},
                    {"s": {"$gte": f"name{count // 10:06d}"}},
                ]
            },
        ),
        (
            "eq_narrow_range",
            {"$and": [{"g": "g00"}, {"n": {"$gte": count - count // 50}}]},
        ),
        (
            "range_only_control",
            {"$and": [{"n": {"$gte": count // 10}}]},
        ),
        (
            "same_field_range_control",
            {
                "$and": [
                    {"n": {"$gte": count // 10}},
                    {"n": {"$lt": count - count // 10}},
                ]
            },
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
            "g": f"g{index % 20:02d}",
            "n": index,
            "s": f"name{index:06d}",
        }
        for index in range(args.count)
    ]
    index = PayloadIndex(keys, payloads)
    rows = []
    for name, where in cases(args.count):
        expected = {
            key
            for key, payload in zip(keys, payloads)
            if matches(payload, where)
        }
        best_ms, median_ms, fetched = timed(
            lambda where=where: exact_candidate_keys(where, index),
            args.repeats,
        )
        assert fetched == expected, (name, len(fetched or ()), len(expected))
        rows.append(
            {
                "case": name,
                "where": where,
                "matches": len(fetched),
                "digest": digest(fetched),
                "best_ms": best_ms,
                "median_ms": median_ms,
            }
        )
        print(
            f"{name:28s} best {best_ms:9.4f} ms  "
            f"median {median_ms:9.4f} ms  matches {len(fetched)}"
        )
    report = {
        "schema": "mycelium-payload-cross-field-and-speed@1",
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
