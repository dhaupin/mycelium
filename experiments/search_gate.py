"""Regression gate for ``mycelium-search-perf@1`` receipts.

    python -m experiments.search_gate \
      --baseline labs/data/search_perf_baseline_20k.json \
      --candidate /tmp/search-perf.json

The gate compares the chosen plan's recall, latency, QPS, and byte counters. It
also checks provenance first: the baseline must record a valid commit, the
same corpus hash and result-affecting config, and a source fingerprint that
still matches the current tree. A stale baseline fails closed with exit 2 and
names the changed source files and the regeneration command. It is data-only;
it never runs a benchmark. Exit 0 is pass, 1 is a regression, 2 is an invalid
input.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from . import reference_hardware
from .search_perf import (
    PROVENANCE_SCHEMA,
    PROVENANCE_SOURCES,
    SOURCE_SCHEMA,
    normalized_config,
    source_aggregate,
    source_fingerprint,
)

SCHEMA = "mycelium-search-perf@1"
GATE_SCHEMA = "mycelium-search-gate@1"
ROOT = Path(__file__).resolve().parent.parent
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
REGEN_COMMAND = (
    "MYCELIUM_NATIVE=off python -m experiments.search_perf "
    "--corpus synthetic --count 20000 --dim 64 --queries 50 --matrix quick "
    "--pin-baseline-plan labs/data/search_perf_baseline_20k.json "
    "--path /tmp/search-perf.npz --out /tmp/search-perf-baseline.json && "
    "cp /tmp/search-perf-baseline.json labs/data/search_perf_baseline_20k.json"
)


class GateError(ValueError):
    pass


def _regen_hint() -> str:
    return f"Regenerate the baseline with: {REGEN_COMMAND}"


def _diff_config(left: dict, right: dict, prefix: str = "") -> list[str]:
    diffs: list[str] = []
    for key in sorted(set(left) | set(right)):
        path = f"{prefix}.{key}" if prefix else key
        if key not in left:
            diffs.append(f"{path} (missing in baseline)")
        elif key not in right:
            diffs.append(f"{path} (missing in candidate)")
        elif isinstance(left[key], dict) and isinstance(right[key], dict):
            diffs.extend(_diff_config(left[key], right[key], path))
        elif left[key] != right[key]:
            diffs.append(f"{path}: baseline={left[key]!r} candidate={right[key]!r}")
    return diffs


def _validate_provenance(receipt: dict, label: str) -> dict:
    provenance = receipt.get("provenance")
    if not isinstance(provenance, dict):
        raise GateError(
            f"{label} receipt is missing provenance ({PROVENANCE_SCHEMA}); "
            + _regen_hint()
        )
    if provenance.get("schema") != PROVENANCE_SCHEMA:
        raise GateError(
            f"{label} provenance schema must be {PROVENANCE_SCHEMA}; "
            + _regen_hint()
        )
    commit = provenance.get("git_commit")
    if not isinstance(commit, str) or not COMMIT_RE.fullmatch(commit):
        raise GateError(
            f"{label} provenance.git_commit must be a 40-character lowercase "
            f"commit hash (got {commit!r}); " + _regen_hint()
        )
    if not isinstance(provenance.get("git_dirty"), bool):
        raise GateError(f"{label} provenance.git_dirty must be a boolean")
    if provenance.get("harness_version") != receipt.get("harness_version"):
        raise GateError(
            f"{label} provenance.harness_version does not match the receipt; "
            + _regen_hint()
        )
    corpus = receipt.get("corpus")
    if not isinstance(corpus, dict):
        raise GateError(f"{label} receipt needs corpus")
    corpus_hash = corpus.get("hash")
    if not isinstance(corpus_hash, str) or not DIGEST_RE.fullmatch(corpus_hash):
        raise GateError(f"{label} receipt corpus.hash must be a 64-character sha256")
    if provenance.get("corpus_hash") != corpus_hash:
        raise GateError(
            f"{label} provenance.corpus_hash does not match receipt corpus.hash; "
            + _regen_hint()
        )
    config = receipt.get("config")
    expected_config = normalized_config(
        corpus,
        config if isinstance(config, dict) else {},
        runtime=receipt.get("runtime") if isinstance(receipt.get("runtime"), dict) else None,
    )
    provenance_config = provenance.get("config")
    if not isinstance(provenance_config, dict):
        raise GateError(f"{label} provenance.config must be an object; " + _regen_hint())
    if provenance_config != expected_config:
        diffs = _diff_config(expected_config, provenance_config)
        raise GateError(
            f"{label} provenance.config does not match the receipt config: "
            + "; ".join(diffs[:6])
            + "; "
            + _regen_hint()
        )
    source = provenance.get("source")
    if not isinstance(source, dict) or source.get("schema") != SOURCE_SCHEMA:
        raise GateError(
            f"{label} provenance.source must have schema {SOURCE_SCHEMA}; "
            + _regen_hint()
        )
    if source.get("algorithm") != "sha256":
        raise GateError(f"{label} provenance.source.algorithm must be sha256")
    files = source.get("files")
    if not isinstance(files, dict) or not files:
        raise GateError(f"{label} provenance.source.files must be a non-empty object")
    for relative, digest in files.items():
        if not isinstance(relative, str) or not relative:
            raise GateError(f"{label} provenance.source has an invalid file path")
        if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
            raise GateError(
                f"{label} provenance.source.files[{relative!r}] is not a sha256"
            )
    expected_paths = set(PROVENANCE_SOURCES)
    missing = sorted(expected_paths - set(files))
    extra = sorted(set(files) - expected_paths)
    if missing or extra:
        detail = []
        if missing:
            detail.append("missing: " + ", ".join(missing))
        if extra:
            detail.append("unexpected: " + ", ".join(extra))
        raise GateError(
            f"{label} provenance source manifest is stale ("
            + "; ".join(detail)
            + "); "
            + _regen_hint()
        )
    if source.get("sha256") != source_aggregate(files):
        raise GateError(
            f"{label} provenance.source.sha256 does not match its files; "
            + _regen_hint()
        )
    return provenance


def _current_source(repo_root: Path | str | None) -> tuple[Path, dict]:
    root = Path(repo_root) if repo_root is not None else ROOT
    try:
        current = source_fingerprint(root)
    except ValueError as error:
        raise GateError(
            f"cannot compute current source fingerprint under {root}: {error}; "
            + _regen_hint()
        ) from error
    return root, current


def _check_source_matches(
    provenance: dict,
    current: dict,
    *,
    label: str,
    regen_hint: str,
) -> None:
    old_files = provenance["source"]["files"]
    new_files = current["files"]
    changed = sorted(
        path
        for path in set(old_files) | set(new_files)
        if old_files.get(path) != new_files.get(path)
    )
    if changed or provenance["source"]["sha256"] != current["sha256"]:
        names = ", ".join(changed) if changed else "aggregate digest only"
        raise GateError(
            f"stale {label}: source fingerprint differs from the current tree "
            f"for: {names}; {regen_hint}"
        )


def _check_git_history(
    provenance: dict,
    *,
    label: str,
    root: Path,
    regen_hint: str,
) -> None:
    if not (root / ".git").exists():
        return
    commit = provenance["git_commit"]
    try:
        completed = subprocess.run(
            ["git", "merge-base", "--is-ancestor", commit, "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise GateError(
            f"cannot check {label} provenance commit ancestry: {error}; "
            + regen_hint
        ) from error
    if completed.returncode != 0:
        raise GateError(
            f"{label} provenance.git_commit {commit} is not an ancestor of "
            f"current HEAD in {root}; {regen_hint}"
        )


def load_receipt(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise GateError(str(error)) from error
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise GateError(f"schema must be {SCHEMA}")
    chosen = data.get("chosen")
    if not isinstance(chosen, dict) or not isinstance(chosen.get("plan"), dict):
        raise GateError("receipt needs chosen.plan")
    for field in ("recall_at_10", "p50_ms", "p95_ms", "p99_ms", "qps", "bytes_per_query"):
        value = chosen.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise GateError(f"chosen.{field} must be a number")
    corpus = data.get("corpus")
    if not isinstance(corpus, dict):
        raise GateError("receipt needs corpus")
    for field in ("name", "dim", "count"):
        if field not in corpus:
            raise GateError(f"corpus missing {field}")
    _validate_provenance(data, "receipt")
    return data


def _check(
    name: str,
    baseline: float,
    candidate: float,
    *,
    max_growth: float | None = None,
    max_drop: float | None = None,
    min_ratio: float | None = None,
) -> dict:
    if max_growth is not None:
        allowed = baseline * (1.0 + max_growth)
        ok = candidate <= allowed
        rule = f"candidate <= baseline * {1.0 + max_growth}"
    elif max_drop is not None:
        allowed = baseline - max_drop
        ok = candidate >= allowed
        rule = f"candidate >= baseline - {max_drop}"
    elif min_ratio is not None:
        allowed = baseline * (1.0 - min_ratio)
        ok = candidate >= allowed
        rule = f"candidate >= baseline * {1.0 - min_ratio}"
    else:
        raise ValueError("one threshold is required")
    return {
        "name": name,
        "ok": ok,
        "baseline": baseline,
        "candidate": candidate,
        "allowed": allowed,
        "rule": rule,
    }


def compare(
    baseline: dict,
    candidate: dict,
    *,
    max_recall_drop: float = 0.02,
    max_p99_regression: float = 1.0,
    max_qps_regression: float = 0.50,
    max_bytes_regression: float = 0.10,
    require_same_plan: bool = False,
    require_same_hardware: bool = False,
    repo_root: Path | str | None = None,
) -> dict:
    for field in ("name", "dim", "count"):
        if baseline["corpus"][field] != candidate["corpus"][field]:
            raise GateError(f"corpus.{field} mismatch")
    base_provenance = _validate_provenance(baseline, "baseline")
    cand_provenance = _validate_provenance(candidate, "candidate")

    base = baseline["chosen"]
    cand = candidate["chosen"]
    plan_changed = base["plan"] != cand["plan"]
    if require_same_plan and plan_changed:
        raise GateError(
            "chosen plan changed with --require-same-plan: "
            f"baseline={base['plan']!r} candidate={cand['plan']!r}; "
            + _regen_hint()
        )

    hardware = reference_hardware.summary(
        baseline.get("hardware"), candidate.get("hardware")
    )
    if require_same_hardware and hardware["mismatch"]:
        raise GateError(
            "baseline and candidate were measured on different hardware classes "
            f"({hardware['mismatch']}; baseline {hardware['baseline']}; "
            f"candidate {hardware['candidate']}); latency and QPS are not "
            "comparable across classes - regenerate the baseline on the runner "
            "that produces the candidate"
        )

    base_hash = baseline["corpus"].get("hash")
    cand_hash = candidate["corpus"].get("hash")
    if base_hash != cand_hash:
        raise GateError(
            f"corpus hash mismatch: baseline={base_hash!r} candidate={cand_hash!r}; "
            + _regen_hint()
        )

    if base_provenance["config"] != cand_provenance["config"]:
        diffs = _diff_config(base_provenance["config"], cand_provenance["config"])
        raise GateError(
            "result-affecting config differs from baseline: "
            + "; ".join(diffs[:8])
            + "; "
            + _regen_hint()
        )

    root, current = _current_source(repo_root)
    _check_source_matches(
        base_provenance,
        current,
        label="baseline",
        regen_hint=_regen_hint(),
    )
    _check_source_matches(
        cand_provenance,
        current,
        label="candidate",
        regen_hint="Regenerate the candidate receipt on the current tree.",
    )
    _check_git_history(
        base_provenance,
        label="baseline",
        root=root,
        regen_hint=_regen_hint(),
    )
    _check_git_history(
        cand_provenance,
        label="candidate",
        root=root,
        regen_hint="Regenerate the candidate receipt on the current commit.",
    )

    checks = [
        _check(
            "recall_at_10",
            float(base["recall_at_10"]),
            float(cand["recall_at_10"]),
            max_drop=max_recall_drop,
        ),
        _check(
            "p99_ms",
            float(base["p99_ms"]),
            float(cand["p99_ms"]),
            max_growth=max_p99_regression,
        ),
        _check(
            "qps",
            float(base["qps"]),
            float(cand["qps"]),
            min_ratio=max_qps_regression,
        ),
        _check(
            "bytes_per_query",
            float(base["bytes_per_query"]),
            float(cand["bytes_per_query"]),
            max_growth=max_bytes_regression,
        ),
    ]
    failures = [check for check in checks if not check["ok"]]
    return {
        "schema": GATE_SCHEMA,
        "ok": not failures,
        "thresholds": {
            "max_recall_drop": max_recall_drop,
            "max_p99_regression": max_p99_regression,
            "max_qps_regression": max_qps_regression,
            "max_bytes_regression": max_bytes_regression,
            "require_same_plan": require_same_plan,
            "require_same_hardware": require_same_hardware,
        },
        "baseline_plan": base["plan"],
        "candidate_plan": cand["plan"],
        "plan_changed": plan_changed,
        "hardware": hardware,
        "provenance": {
            "baseline_commit": base_provenance["git_commit"],
            "candidate_commit": cand_provenance["git_commit"],
            "baseline_git_dirty": base_provenance["git_dirty"],
            "candidate_git_dirty": cand_provenance["git_dirty"],
            "corpus_hash": base_hash,
            "source_sha256": current["sha256"],
            "changed_sources": [],
        },
        "checks": checks,
        "failures": failures,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--max-recall-drop", type=float, default=0.02)
    parser.add_argument("--max-p99-regression", type=float, default=1.0)
    parser.add_argument("--max-qps-regression", type=float, default=0.50)
    parser.add_argument("--max-bytes-regression", type=float, default=0.10)
    parser.add_argument(
        "--require-same-plan",
        action="store_true",
        help="fail closed when the baseline and candidate chose different plans",
    )
    parser.add_argument(
        "--require-same-hardware",
        action="store_true",
        help=(
            "fail closed when the baseline and candidate were measured on "
            "different machine classes (same cores, ram within 25%)"
        ),
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="repo tree for source fingerprint and git ancestry checks",
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        baseline = load_receipt(args.baseline)
        candidate = load_receipt(args.candidate)
        result = compare(
            baseline,
            candidate,
            max_recall_drop=args.max_recall_drop,
            max_p99_regression=args.max_p99_regression,
            max_qps_regression=args.max_qps_regression,
            max_bytes_regression=args.max_bytes_regression,
            require_same_plan=args.require_same_plan,
            require_same_hardware=args.require_same_hardware,
            repo_root=args.repo_root,
        )
    except GateError as error:
        print(f"search gate: {error}")
        return 2
    result["baseline"] = str(args.baseline)
    result["candidate"] = str(args.candidate)
    if result["hardware"]["mismatch"]:
        print(
            "search gate: hardware class differs "
            f"({result['hardware']['mismatch']}); latency and QPS were measured "
            "across classes and the thresholds are not trustworthy for this pair",
            file=sys.stderr,
        )
    text = json.dumps(result, indent=2) + "\n"
    print(text, end="")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
