#!/usr/bin/env python3
"""Build the lane-frontier board from the committed T33 sweep report.

Each Pareto row gets the deterministic rate-floor distance and the timed search
cost, plus a budget flag. The output is written byte-identically to
``labs/data/lane_frontier.json`` and ``web/public/data/lane_frontier.json`` so
the site can fetch it without a build step.

    python scripts/lane_frontier.py
    python scripts/lane_frontier.py --check
    python scripts/lane_frontier.py --budget-ms 2.0
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mycelium.lane_lab import build_corpus  # noqa: E402
from scripts.lane_rate_floor import rate_floor_fields  # noqa: E402

SCHEMA = "mycelium-lane-frontier@1"
DEFAULT_SWEEP = ROOT / "labs/data/lane_sweep_report.json"
DEFAULT_OUT = ROOT / "labs/data/lane_frontier.json"
DEFAULT_WEB_OUT = ROOT / "web/public/data/lane_frontier.json"
DEFAULT_BUDGET_MS = 5.0
RATE_FLOOR_FORMULA = (
    "max(log2(N/10), (d/2) * log2(var / MSE)); ratio = bytes * 8 / floor_bits"
)


class FrontierError(ValueError):
    """The sweep report cannot produce a frontier board."""


def _reject_constant(value: str):
    raise ValueError(f"non-finite JSON constant: {value}")


def load_json(path: Path) -> dict:
    try:
        data = json.loads(
            Path(path).read_text(encoding="utf-8"), parse_constant=_reject_constant
        )
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise FrontierError(f"cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise FrontierError(f"{path} must contain a JSON object")
    return data


def _corpus_variance(report: dict) -> tuple[int, int, float]:
    corpus = report.get("corpus")
    if not isinstance(corpus, dict):
        raise FrontierError("sweep report needs a corpus object")
    try:
        dim = int(corpus["dim"])
        samples = int(corpus["samples"])
        clusters = int(corpus.get("clusters", 8))
        seed = int(corpus.get("seed", 33))
        outlier_dims = int(corpus.get("outlier_dims", 0))
        outlier_scale = float(corpus.get("outlier_scale", 1.0))
    except (KeyError, TypeError, ValueError) as error:
        raise FrontierError(f"sweep report corpus is incomplete: {error}") from error
    if dim <= 0 or samples <= 0 or clusters <= 0:
        raise FrontierError("sweep report corpus dim, samples, and clusters must be positive")
    values = np.asarray(
        build_corpus(
            dim,
            samples,
            clusters=clusters,
            seed=seed,
            outlier_dims=outlier_dims,
            outlier_scale=outlier_scale,
        ),
        dtype=float,
    )
    return dim, int(len(values)), float(np.mean(np.var(values, axis=0)))


def _flat_row(raw: dict, index: int) -> dict:
    if not isinstance(raw, dict):
        raise FrontierError(f"pareto[{index}] must be an object")
    metrics = raw.get("metrics")
    if isinstance(metrics, dict):
        source = metrics
        spec_hash = raw.get("spec_hash")
    else:
        source = raw
        spec_hash = raw.get("spec_hash")
    lane_id = raw.get("lane_id")
    if not isinstance(lane_id, str) or not lane_id:
        raise FrontierError(f"pareto[{index}] needs lane_id")
    try:
        nbytes = source.get("bytes_per_code")
        if isinstance(nbytes, bool) or not isinstance(nbytes, int):
            raise ValueError("bytes_per_code must be an integer")
        mse = float(source["mse"])
        if not np.isfinite(mse):
            raise ValueError("mse must be finite")
        search_ms = source.get("search_ms")
        if search_ms is not None:
            search_ms = float(search_ms)
            if not np.isfinite(search_ms):
                raise ValueError("search_ms must be finite")
        recall = source.get("recall_at_10")
        if recall is not None:
            recall = float(recall)
            if not np.isfinite(recall):
                raise ValueError("recall_at_10 must be finite")
    except (KeyError, TypeError, ValueError) as error:
        raise FrontierError(f"pareto[{index}] ({lane_id}) is invalid: {error}") from error
    row = {
        "lane_id": lane_id,
        "bytes_per_code": nbytes,
        "mse": mse,
        "recall_at_10": recall,
        "search_ms": search_ms,
    }
    if spec_hash is not None:
        row["spec_hash"] = str(spec_hash)
    self_hit = source.get("self_hit")
    if self_hit is not None:
        row["self_hit"] = float(self_hit)
    return row


def build_frontier(
    report: dict,
    *,
    budget_ms: float | None = None,
    source: str = "labs/data/lane_sweep_report.json",
    source_sha256: str | None = None,
) -> dict:
    if not isinstance(report, dict):
        raise FrontierError("sweep report must be a JSON object")
    dim, count, variance = _corpus_variance(report)
    if budget_ms is None:
        try:
            budget_ms = float(report.get("search_budget_ms", DEFAULT_BUDGET_MS))
        except (TypeError, ValueError) as error:
            raise FrontierError("search_budget_ms must be a number") from error
    budget = float(budget_ms)
    if not np.isfinite(budget) or budget <= 0:
        raise FrontierError("budget_ms must be positive and finite")

    # A newer sweep report carries a flat ``frontier`` list; an older report
    # only has ``pareto`` with a nested metrics object. Both shapes work.
    raw_rows = report.get("frontier")
    if not isinstance(raw_rows, list) or not raw_rows:
        raw_rows = report.get("pareto")
    if not isinstance(raw_rows, list):
        raise FrontierError("sweep report needs a pareto or frontier list")

    rows = []
    for index, raw in enumerate(raw_rows):
        row = _flat_row(raw, index)
        fields = rate_floor_fields(
            dim,
            count,
            variance,
            row["mse"],
            row["bytes_per_code"],
            search_ms=row["search_ms"],
            budget_ms=budget,
        )
        row["floor_bits"] = fields["floor_bits"]
        row["rate_floor_ratio"] = fields["rate_floor_ratio"]
        row["within_budget"] = fields.get("within_budget")
        if row["within_budget"] is None:
            row["within_budget"] = False
        rows.append(row)
    rows.sort(key=lambda row: (row["bytes_per_code"], row["mse"], row["lane_id"]))

    result = {
        "schema": SCHEMA,
        "source": source,
        "corpus": {
            "hash": report.get("corpus", {}).get("hash"),
            "dim": dim,
            "samples": int(report.get("corpus", {}).get("samples", count)),
            "clusters": report.get("corpus", {}).get("clusters"),
            "seed": report.get("corpus", {}).get("seed"),
        },
        "budget_ms": budget,
        "rate_floor": {
            "formula": RATE_FLOOR_FORMULA,
            "dim": dim,
            "count": count,
            "variance": round(variance, 6),
        },
        "rows": rows,
    }
    if source_sha256:
        result["source_sha256"] = source_sha256
    return result


def render(frontier: dict) -> str:
    return json.dumps(frontier, indent=2, allow_nan=False) + "\n"


def build_from_file(sweep_report: Path = DEFAULT_SWEEP, *, budget_ms: float | None = None) -> tuple[str, dict]:
    sweep_report = Path(sweep_report)
    report_bytes = sweep_report.read_bytes()
    report = load_json(sweep_report)
    try:
        source = sweep_report.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        source = str(sweep_report)
    frontier = build_frontier(
        report,
        budget_ms=budget_ms,
        source=source,
        source_sha256=hashlib.sha256(report_bytes).hexdigest(),
    )
    return render(frontier), frontier


def write_copies(
    sweep_report: Path = DEFAULT_SWEEP,
    *,
    out: Path = DEFAULT_OUT,
    web_out: Path = DEFAULT_WEB_OUT,
    budget_ms: float | None = None,
) -> dict:
    text, frontier = build_from_file(sweep_report, budget_ms=budget_ms)
    out = Path(out)
    web_out = Path(web_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    web_out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    web_out.write_text(text, encoding="utf-8")
    return frontier


def check_copies(
    sweep_report: Path = DEFAULT_SWEEP,
    *,
    out: Path = DEFAULT_OUT,
    web_out: Path = DEFAULT_WEB_OUT,
    budget_ms: float | None = None,
) -> list[str]:
    text, _ = build_from_file(sweep_report, budget_ms=budget_ms)
    problems = []
    for path in (Path(out), Path(web_out)):
        if not path.is_file():
            problems.append(f"{path} is missing")
            continue
        if path.read_text(encoding="utf-8") != text:
            problems.append(f"{path} differs from the generated frontier")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sweep-report", type=Path, default=DEFAULT_SWEEP)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--web-out", type=Path, default=DEFAULT_WEB_OUT)
    parser.add_argument("--budget-ms", type=float, default=None)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail when either committed copy is missing or stale",
    )
    parser.add_argument("--json", action="store_true", help="print a small JSON summary")
    args = parser.parse_args(argv)
    if args.budget_ms is not None and args.budget_ms <= 0:
        parser.error("--budget-ms must be positive")
    try:
        if args.check:
            problems = check_copies(
                args.sweep_report,
                out=args.out,
                web_out=args.web_out,
                budget_ms=args.budget_ms,
            )
            if args.json:
                print(
                    json.dumps(
                        {
                            "schema": SCHEMA,
                            "ok": not problems,
                            "problems": problems,
                        },
                        indent=2,
                        sort_keys=True,
                    )
                )
            elif problems:
                for problem in problems:
                    print(f"lane frontier: {problem}", file=sys.stderr)
            else:
                print("lane frontier: PASS (both copies match the sweep report)")
            return 0 if not problems else 1
        frontier = write_copies(
            args.sweep_report,
            out=args.out,
            web_out=args.web_out,
            budget_ms=args.budget_ms,
        )
    except (OSError, ValueError, FrontierError) as error:
        print(f"lane frontier: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(
            json.dumps(
                {
                    "schema": frontier["schema"],
                    "rows": len(frontier["rows"]),
                    "budget_ms": frontier["budget_ms"],
                    "out": str(args.out),
                    "web_out": str(args.web_out),
                },
                indent=2,
                sort_keys=True,
            )
        )
    else:
        print(
            f"lane frontier: wrote {len(frontier['rows'])} rows to {args.out} "
            f"and {args.web_out}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
