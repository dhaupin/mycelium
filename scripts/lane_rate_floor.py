"""Crude bytes-per-code floor for a lane, and the frontier's distance from it.

Floor bits = max(log2(N/10), (d/2) * log2(var / MSE)):

* log2(N/10) is a cell-count requirement: a code must distinguish at least N/10 groups to resolve
  the 10-neighbour set. Weak for small N, but a true combinatorial floor.
* (d/2) * log2(var / MSE) is the Gaussian rate-distortion function at the lane's own MSE. Exact
  for a Gaussian source, a reference otherwise.

The ratio is ``bytes * 8 / floor_bits``. It is a scale for the frontier, not a proven optimum:
the issue that asked for it accepts "even a bound 3x off". Every real lane must stay above 1.

    python scripts/lane_rate_floor.py
    python scripts/lane_rate_floor.py --json --profile fixed-128
"""

from __future__ import annotations

import argparse
import json
import math

import numpy as np

from mycelium.lane_lab import build_profile, evaluate_lane
from mycelium.store.lane_spec import LaneSpec

PROFILES = (
    "synthetic-64",
    "fixed-64",
    "fixed-128",
    "fixed-384",
    "fixed-768",
    "digits-64",
)
LANES = (
    "d4.v1.d{d}.b4.q8",
    "e8.v1.d{d}.b8.q4.r4",
    "e8.v1.d{d}.b8.q5.r6",
    "e8.v1.d{d}.b8.q6.r5",
    "e8.v1.d{d}.b8.q6.r6",
)


def floor_bits(dim: int, count: int, variance: float, mse: float) -> float:
    cell = math.log2(count / 10.0)
    if mse <= 0:
        return cell
    rate_distortion = (dim / 2.0) * math.log2(variance / mse)
    return max(cell, rate_distortion)


def rate_floor_fields(
    dim: int,
    count: int,
    variance: float,
    mse: float,
    bytes_per_code: int,
    *,
    search_ms: float | None = None,
    budget_ms: float | None = None,
) -> dict:
    """Return the floor ratio and the optional search-budget flag for one lane.

    The deterministic fields are ``floor_bits`` and ``rate_floor_ratio``.
    ``within_budget`` is present only when both ``search_ms`` and ``budget_ms``
    are supplied; it is a timing-derived flag and must be stripped from any
    timing-free report.
    """
    if isinstance(bytes_per_code, bool) or not isinstance(bytes_per_code, int):
        raise ValueError("bytes_per_code must be an integer")
    if bytes_per_code <= 0:
        raise ValueError("bytes_per_code must be positive")
    bits = floor_bits(dim, count, variance, mse)
    fields = {
        "floor_bits": round(bits, 4),
        "rate_floor_ratio": round(bytes_per_code * 8.0 / bits, 4),
    }
    if search_ms is not None and budget_ms is not None:
        fields["within_budget"] = bool(float(search_ms) <= float(budget_ms))
    return fields


def compute(profiles: tuple[str, ...] = PROFILES, lanes: tuple[str, ...] = LANES) -> dict:
    result = {}
    for profile in profiles:
        try:
            corpus = build_profile(profile)
        except Exception:
            continue
        train = np.asarray(corpus["train"], dtype=float)
        dim = int(train.shape[1])
        count = int(len(train))
        variance = float(np.mean(np.var(train, axis=0)))
        rows = []
        for template in lanes:
            spec = LaneSpec.from_lane_id(template.format(d=dim))
            metrics = evaluate_lane(spec, corpus)
            nbytes = int(metrics["bytes_per_code"])
            fields = rate_floor_fields(
                dim, count, variance, float(metrics["mse"]), nbytes
            )
            rows.append(
                {
                    "lane_id": spec.lane_id(),
                    "bytes": nbytes,
                    "mse": float(metrics["mse"]),
                    "recall_at_10": metrics.get("recall_at_10"),
                    "floor_bits": fields["floor_bits"],
                    "ratio": fields["rate_floor_ratio"],
                }
            )
        result[profile] = {"dim": dim, "N": count, "var": variance, "lanes": rows}
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    parser.add_argument("--profile", action="append", default=[], help="restrict to a profile")
    args = parser.parse_args(argv)
    profiles = tuple(args.profile) if args.profile else PROFILES
    data = compute(profiles)
    if args.json:
        print(json.dumps(data, indent=2, sort_keys=True))
        return 0
    for profile, block in data.items():
        print("%s d=%d N=%d var=%.3f" % (profile, block["dim"], block["N"], block["var"]))
        for row in block["lanes"]:
            print(
                "  %-22s %4dB ratio=%.2f floor=%.0f bits"
                % (row["lane_id"], row["bytes"], row["ratio"], row["floor_bits"])
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
