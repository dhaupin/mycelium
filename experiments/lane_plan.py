"""Rank untried lane specs by spec hash against the committed evidence.

This is a local, data-only planner. It reads the score cache, sweep report,
candidate ledger, negative-result archive, and optional exported issue/PR JSON
files. It never calls the network, runs a submitted command, or imports code
named by an export.

    python -m experiments.lane_plan
    python -m experiments.lane_plan --dim 128 --limit 8 --json
    python -m experiments.lane_plan --issues-file /tmp/issues.json

Ranking is a transparent frontier-neighbour heuristic: an untried spec scores
higher when it is one or two parameter steps from a known Pareto lane on the
same kernel, and lower when its nearest known lane is dominated. The order is
deterministic, so two agents given the same evidence see the same next lanes.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCORES = ROOT / "labs/data/lane_scores.jsonl"
DEFAULT_REPORT = ROOT / "labs/data/lane_sweep_report.json"
DEFAULT_NEGATIVE = ROOT / "labs/data/codec_negative_results.json"
DEFAULT_CANDIDATES = ROOT / "labs/data/codec_candidates.json"
SCHEMA = "mycelium-lane-plan@1"
DEFAULT_DIMS = (64, 128, 384, 768)
PROFILES = {64: "fixed-64", 128: "fixed-128", 384: "fixed-384", 768: "fixed-768"}
LANE_RE = re.compile(
    r"\b(?:d4|e8(?:-hp|-e8)?)\.v1\.d\d+\.b\d+\.q\d+(?:\.r\d+)?"
    r"(?:\.search-[a-z0-9-]+)?\b"
)
HASH_RE = re.compile(r"\b[0-9a-f]{64}\b")
NEGATIVE_LANE_FIELDS = {"lane_id", "lane_ids", "tested_lane_id", "tested_lane_ids"}
NEGATIVE_HASH_FIELDS = {"spec_hash", "spec_hashes", "tested_spec_hash", "tested_spec_hashes"}


def _reject_constant(value: str):
    raise ValueError(f"non-finite JSON constant: {value}")


def _load_json(path: Path, label: str):
    try:
        return json.loads(
            Path(path).read_text(encoding="utf-8"), parse_constant=_reject_constant
        )
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise ValueError(f"cannot read {label} {path}: {error}") from error


def _iter_scores(path: Path):
    if not Path(path).is_file():
        return
    for number, line in enumerate(
        Path(path).read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            row = json.loads(line, parse_constant=_reject_constant)
        except (json.JSONDecodeError, ValueError) as error:
            raise ValueError(f"invalid score JSONL at line {number}: {error}") from error
        if isinstance(row, dict):
            yield row


def _flatten_row(row: dict) -> tuple[str | None, str | None, dict | None]:
    lane_id = row.get("lane_id")
    spec_hash = row.get("spec_hash")
    metrics = row.get("metrics")
    if not isinstance(metrics, dict):
        if "bytes_per_code" in row and "mse" in row:
            metrics = row
        else:
            metrics = None
    return (
        lane_id if isinstance(lane_id, str) else None,
        spec_hash if isinstance(spec_hash, str) else None,
        metrics if isinstance(metrics, dict) else None,
    )


def _numeric_metrics(metrics: dict | None) -> dict:
    if not isinstance(metrics, dict):
        return {}
    out = {}
    for key in ("bytes_per_code", "mse", "self_hit", "recall_at_10"):
        value = metrics.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        number = float(value)
        if math.isfinite(number):
            out[key] = number
    return out


def _dominance_score(metrics: dict) -> float | None:
    if "self_hit" in metrics:
        return metrics["self_hit"]
    if "recall_at_10" in metrics:
        return metrics["recall_at_10"]
    return None


def _dominates(left: dict, right: dict) -> bool:
    a = left.get("metrics")
    b = right.get("metrics")
    if not a or not b:
        return False
    if not {"bytes_per_code", "mse"} <= set(a) or not {"bytes_per_code", "mse"} <= set(b):
        return False
    ascore = _dominance_score(a)
    bscore = _dominance_score(b)
    no_worse = a["bytes_per_code"] <= b["bytes_per_code"] and a["mse"] <= b["mse"]
    strictly = a["bytes_per_code"] < b["bytes_per_code"] or a["mse"] < b["mse"]
    if ascore is not None and bscore is not None:
        no_worse = no_worse and ascore >= bscore
        strictly = strictly or ascore > bscore
    return no_worse and strictly


def _frontier(rows: dict[str, dict]) -> set[str]:
    frontier = set()
    for lane_id, row in rows.items():
        if not row.get("metrics"):
            continue
        if not any(
            other_id != lane_id and _dominates(other, row)
            for other_id, other in rows.items()
        ):
            frontier.add(lane_id)
    return frontier


def _add_id(target: set[str], value) -> None:
    if isinstance(value, str) and value:
        target.add(value)
    elif isinstance(value, list):
        for item in value:
            _add_id(target, item)


def _collect_negative(data) -> tuple[set[str], set[str]]:
    lane_ids: set[str] = set()
    hashes: set[str] = set()
    entries = data.get("results") if isinstance(data, dict) else data
    if not isinstance(entries, list):
        raise ValueError("negative results JSON needs a results list")

    def walk(node, *, in_control: bool = False) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                lowered = str(key).lower()
                if not in_control and lowered in NEGATIVE_LANE_FIELDS:
                    _add_id(lane_ids, value)
                if not in_control and lowered in NEGATIVE_HASH_FIELDS:
                    _add_id(hashes, value)
                walk(value, in_control=in_control or lowered == "control")
        elif isinstance(node, list):
            for item in node:
                walk(item, in_control=in_control)
        elif isinstance(node, str) and not in_control:
            lane_ids.update(LANE_RE.findall(node))
            hashes.update(HASH_RE.findall(node))

    for entry in entries:
        walk(entry)
    return lane_ids, hashes


def _collect_exports(paths: list[Path]) -> tuple[set[str], set[str]]:
    lane_ids: set[str] = set()
    hashes: set[str] = set()

    def walk(node) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(key, str):
                    lane_ids.update(LANE_RE.findall(key))
                    hashes.update(HASH_RE.findall(key))
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, str):
            lane_ids.update(LANE_RE.findall(node))
            hashes.update(HASH_RE.findall(node))

    for path in paths or []:
        path = Path(path)
        if not path.is_file():
            raise ValueError(f"export file does not exist: {path}")
        walk(_load_json(path, "export"))
    return lane_ids, hashes


def collect_known(
    *,
    scores_path: Path = DEFAULT_SCORES,
    report_path: Path = DEFAULT_REPORT,
    candidates_path: Path = DEFAULT_CANDIDATES,
    negative_path: Path = DEFAULT_NEGATIVE,
    issues_files: list[Path] | None = None,
    prs_files: list[Path] | None = None,
) -> dict:
    known_ids: set[str] = set()
    known_hashes: set[str] = set()
    metrics_by_lane: dict[str, dict] = {}

    def remember(lane_id, spec_hash, metrics) -> None:
        if lane_id:
            known_ids.add(lane_id)
        if spec_hash:
            known_hashes.add(spec_hash)
        if lane_id and metrics:
            parsed = _numeric_metrics(metrics)
            if parsed:
                existing = metrics_by_lane.setdefault(lane_id, {})
                existing.update(parsed)

    for row in _iter_scores(Path(scores_path)):
        lane_id, spec_hash, metrics = _flatten_row(row)
        remember(lane_id, spec_hash, metrics)

    for path in (Path(report_path), Path(candidates_path)):
        if not path.is_file():
            continue
        data = _load_json(path, "evidence")
        if isinstance(data, dict):
            for key in ("rows", "pareto", "frontier"):
                rows = data.get(key)
                if not isinstance(rows, list):
                    continue
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    lane_id, spec_hash, metrics = _flatten_row(row)
                    remember(lane_id, spec_hash, metrics)

    negative_ids: set[str] = set()
    negative_hashes: set[str] = set()
    if Path(negative_path).is_file():
        negative_ids, negative_hashes = _collect_negative(
            _load_json(Path(negative_path), "negative results")
        )
    issue_ids, issue_hashes = _collect_exports(list(issues_files or []))
    pr_ids, pr_hashes = _collect_exports(list(prs_files or []))

    known_rows = {
        lane_id: {"lane_id": lane_id, "metrics": metrics}
        for lane_id, metrics in metrics_by_lane.items()
    }
    return {
        "known_lane_ids": known_ids,
        "known_hashes": known_hashes,
        "metrics": metrics_by_lane,
        "frontier_lanes": _frontier(known_rows),
        "negative_lane_ids": negative_ids,
        "negative_hashes": negative_hashes,
        "issue_lane_ids": issue_ids,
        "issue_hashes": issue_hashes,
        "pr_lane_ids": pr_ids,
        "pr_hashes": pr_hashes,
    }


def _spec_bits(spec) -> tuple[int, int]:
    return int(spec.base_bits), int(spec.residual_bits)


def suggested_command(spec) -> str:
    profile = PROFILES.get(spec.dim)
    if profile:
        return (
            f"python -m experiments.lane_worker --lane {spec.lane_id()} "
            f"--profile {profile} --output /tmp/lane-result.json"
        )
    return (
        f"python -m experiments.lane_sweep --dim {spec.dim} --samples 128 "
        f"--force --out /tmp/lane-sweep-{spec.dim}.json "
        "--scores-out /tmp/lane-scores.jsonl"
    )


def _known_spec_params(lane_id: str):
    from mycelium.store.lane_spec import LaneSpec

    try:
        spec = LaneSpec.from_lane_id(lane_id)
    except ValueError:
        return None
    return spec


def rank_untried(
    dim: int,
    known: dict,
    *,
    limit: int = 10,
    transform: str = "identity",
    transform_seed: int = 0,
) -> list[dict]:
    from mycelium.lane_lab import generate_specs

    known_specs = []
    for lane_id in sorted(known["known_lane_ids"]):
        spec = _known_spec_params(lane_id)
        if spec is None:
            continue
        known_specs.append(
            {
                "lane_id": lane_id,
                "spec": spec,
                "frontier": lane_id in known["frontier_lanes"],
                "metrics": known["metrics"].get(lane_id, {}),
            }
        )

    exclusions_ids = (
        known["known_lane_ids"]
        | known["negative_lane_ids"]
        | known["issue_lane_ids"]
        | known["pr_lane_ids"]
    )
    exclusions_hashes = (
        known["known_hashes"]
        | known["negative_hashes"]
        | known["issue_hashes"]
        | known["pr_hashes"]
    )

    rows = []
    for spec in generate_specs(dim, transform, transform_seed):
        if spec.lane_id() in exclusions_ids or spec.spec_hash() in exclusions_hashes:
            continue
        candidates = [
            item
            for item in known_specs
            if item["spec"].kernel == spec.kernel
            and item["spec"].transform == spec.transform
            and item["spec"].search.policy == "flat"
        ]
        nearest = None
        distance = None
        if candidates:
            base_bits, residual_bits = _spec_bits(spec)

            def key(item):
                other_base, other_residual = _spec_bits(item["spec"])
                step_distance = abs(base_bits - other_base) + abs(
                    residual_bits - other_residual
                )
                # Prefer a same-dimension lane, then the nearest dimension
                # (64 is the shared baseline), before frontier membership.
                dim_penalty = 0 if item["spec"].dim == spec.dim else 1
                dim_distance = abs(math.log2(item["spec"].dim / spec.dim))
                return (
                    step_distance,
                    dim_penalty,
                    dim_distance,
                    0 if item["frontier"] else 1,
                    item["metrics"].get("bytes_per_code", math.inf),
                    item["lane_id"],
                )

            nearest = min(candidates, key=key)
            other_base, other_residual = _spec_bits(nearest["spec"])
            distance = abs(base_bits - other_base) + abs(
                residual_bits - other_residual
            )
            frontier_weight = 1.0 if nearest["frontier"] else 0.35
            score = frontier_weight / (1.0 + distance)
            if nearest["frontier"] and distance == 0:
                reason = (
                    f"same bit parameters as frontier lane {nearest['lane_id']}; "
                    "test on this dimension"
                )
            elif nearest["frontier"]:
                reason = (
                    f"{distance} bit step(s) from frontier lane {nearest['lane_id']}"
                )
            else:
                reason = (
                    f"{distance} bit step(s) from known non-frontier lane "
                    f"{nearest['lane_id']}"
                )
        else:
            score = 0.1
            frontier_weight = 0.0
            reason = "no known lane on this kernel and transform"
        rows.append(
            {
                "lane_id": spec.lane_id(),
                "spec_hash": spec.spec_hash(),
                "dim": spec.dim,
                "kernel": spec.kernel,
                "base_bits": int(spec.base_bits),
                "residual_bits": int(spec.residual_bits),
                "score": round(score, 6),
                "nearest_known": nearest["lane_id"] if nearest else None,
                "nearest_known_frontier": bool(nearest and nearest["frontier"]),
                "parameter_distance": distance,
                "reason": reason,
                "suggested_command": suggested_command(spec),
            }
        )
    rows.sort(
        key=lambda row: (
            -row["score"],
            row["dim"],
            row["kernel"],
            row["base_bits"],
            row["residual_bits"],
            row["lane_id"],
        )
    )
    return rows[:limit]


def build_plan(
    *,
    dims: list[int] | tuple[int, ...] | None = None,
    limit: int = 10,
    scores_path: Path = DEFAULT_SCORES,
    report_path: Path = DEFAULT_REPORT,
    candidates_path: Path = DEFAULT_CANDIDATES,
    negative_path: Path = DEFAULT_NEGATIVE,
    issues_files: list[Path] | None = None,
    prs_files: list[Path] | None = None,
    transform: str = "identity",
    transform_seed: int = 0,
) -> dict:
    selected_dims = tuple(dims) if dims else DEFAULT_DIMS
    known = collect_known(
        scores_path=scores_path,
        report_path=report_path,
        candidates_path=candidates_path,
        negative_path=negative_path,
        issues_files=issues_files,
        prs_files=prs_files,
    )
    rows = []
    for dim in selected_dims:
        rows.extend(
            rank_untried(
                int(dim),
                known,
                limit=max(limit * 4, 20),
                transform=transform,
                transform_seed=transform_seed,
            )
        )
    rows.sort(
        key=lambda row: (
            -row["score"],
            row["dim"],
            row["kernel"],
            row["base_bits"],
            row["residual_bits"],
            row["lane_id"],
        )
    )
    return {
        "schema": SCHEMA,
        "dims": list(selected_dims),
        "limit": limit,
        "known_lanes": len(known["known_lane_ids"]),
        "frontier_lanes": len(known["frontier_lanes"]),
        "rows": rows[:limit],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--dim",
        type=int,
        action="append",
        default=None,
        help="dimension to plan; repeatable (default: 64, 128, 384, 768)",
    )
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--scores", type=Path, default=DEFAULT_SCORES)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--negative", type=Path, default=DEFAULT_NEGATIVE)
    parser.add_argument("--issues-file", type=Path, action="append", default=[])
    parser.add_argument("--prs-file", type=Path, action="append", default=[])
    parser.add_argument("--transform", default="identity")
    parser.add_argument("--transform-seed", type=int, default=0)
    parser.add_argument("--json", action="store_true", help="emit one JSON plan")
    args = parser.parse_args(argv)
    if args.limit <= 0:
        parser.error("--limit must be positive")
    if args.dim is not None and any(dim <= 0 for dim in args.dim):
        parser.error("--dim must be positive")
    try:
        plan = build_plan(
            dims=args.dim,
            limit=args.limit,
            scores_path=args.scores,
            report_path=args.report,
            candidates_path=args.candidates,
            negative_path=args.negative,
            issues_files=args.issues_file,
            prs_files=args.prs_file,
            transform=args.transform,
            transform_seed=args.transform_seed,
        )
    except (OSError, ValueError) as error:
        print(f"lane plan: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(plan, indent=2, sort_keys=True, allow_nan=False))
    else:
        print(
            f"{plan['known_lanes']} known lanes, {plan['frontier_lanes']} frontier "
            f"lanes; next untried candidates:"
        )
        for index, row in enumerate(plan["rows"], start=1):
            print(
                f"{index:2d}. {row['lane_id']}  score={row['score']:.3f}  "
                f"{row['reason']}"
            )
            print(f"    {row['suggested_command']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
