"""Measure payload-index batch replacement before and after T448-PERF-9HTKV.

The benchmark drives ``PayloadIndex`` directly, without SQL, so it isolates the
ordered-list replacement and the changed-field hint:

- ``patch_100k``: one 100,000-row index, 100 scattered keys with only ``price``
  changed, applied through ``replace_many_delta(..., ("price",))``.
- ``patch_full_100k``: the same 100-row patch through ``replace_many`` (full
  payload diff), for the hint comparison.
- ``delta_merge_5k``: 5,000 rows where every key changes ``n``, through
  ``replace_many_delta(..., ("n",))``.

Every trial builds a fresh index outside the timed region. Results include the
index digest so a faster but different index is visible.

    python3 -m experiments.payload_index_replace_speed --out /tmp/t448.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import statistics
import time

TRIALS = 9
PATCH_ROWS = 100_000
PATCH_COUNT = 100
MERGE_ROWS = 5_000


def _make_payloads(rows: int):
    keys = [f"k{index:05d}" for index in range(rows)]
    payloads = [
        {
            "n": index % 97,
            "s": f"s{index % 29}",
            "flag": index % 2 == 0,
            "price": round(index * 0.25, 2),
        }
        for index in range(rows)
    ]
    return keys, payloads


def _make_index(keys, payloads):
    from mycelium.payload_index import PayloadIndex

    return PayloadIndex(keys, payloads)


def _patch_items(keys, payloads, rows: int):
    items = []
    for step in range(PATCH_COUNT):
        row = (step * 997) % rows
        old = payloads[row]
        new = dict(old)
        new["price"] = round(old["price"] + 1.0, 2)
        items.append((keys[row], old, new))
    return items


def _merge_items(keys, payloads):
    items = []
    for key, old in zip(keys, payloads):
        new = dict(old)
        new["n"] = old["n"] + 1
        items.append((key, old, new))
    return items


def _digest(index) -> str:
    values_state = {
        field: sorted(
            (repr(value), tuple(sorted(keys)))
            for value, keys in values.items()
        )
        for field, values in sorted(index._values.items())
    }
    ordered_state = {
        field: {
            kind: entries
            for kind, entries in sorted(kinds.items())
        }
        for field, kinds in sorted(index._ordered.items())
    }
    payload = repr(
        (
            index.stats(),
            sorted(index._keys),
            values_state,
            {
                field: sorted(exists)
                for field, exists in sorted(index._exists.items())
            },
            ordered_state,
        )
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def _time_case(name: str, build, apply, trials: int) -> dict:
    samples = []
    digest = None
    for _ in range(trials):
        index, args = build()
        started = time.process_time()
        apply(index, args)
        samples.append((time.process_time() - started) * 1000.0)
        current = _digest(index)
        if digest is None:
            digest = current
        elif digest != current:
            raise RuntimeError(f"{name} digest drifted")
    return {
        "samples_ms": [round(value, 4) for value in samples],
        "median_ms": round(statistics.median(samples), 4),
        "best_ms": round(min(samples), 4),
        "digest": digest,
    }


def run(trials: int = TRIALS) -> dict:
    def build_patch():
        keys, payloads = _make_payloads(PATCH_ROWS)
        index = _make_index(keys, payloads)
        return index, _patch_items(keys, payloads, PATCH_ROWS)

    def apply_delta(index, items):
        index.replace_many_delta(
            ((key, old, new, ("price",)) for key, old, new in items)
        )

    def apply_full(index, items):
        index.replace_many(items)

    def build_merge():
        keys, payloads = _make_payloads(MERGE_ROWS)
        index = _make_index(keys, payloads)
        return index, _merge_items(keys, payloads)

    def apply_merge(index, items):
        index.replace_many_delta(
            ((key, old, new, ("n",)) for key, old, new in items)
        )

    return {
        "schema": "mycelium-payload-index-replace-speed@1",
        "trials": trials,
        "patch_100k": _time_case("patch_100k", build_patch, apply_delta, trials),
        "patch_full_100k": _time_case(
            "patch_full_100k", build_patch, apply_full, trials
        ),
        "delta_merge_5k": _time_case(
            "delta_merge_5k", build_merge, apply_merge, trials
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=TRIALS)
    parser.add_argument("--out", type=pathlib.Path, default=None)
    args = parser.parse_args()
    report = run(args.trials)
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(
        f"patch_100k median={report['patch_100k']['median_ms']} ms "
        f"patch_full_100k median={report['patch_full_100k']['median_ms']} ms "
        f"delta_merge_5k median={report['delta_merge_5k']['median_ms']} ms"
    )
    if args.out is not None:
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
