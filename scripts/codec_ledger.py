#!/usr/bin/env python3
"""Build and check the committed verified-candidate ledger.

The ledger is a static, data-only summary of lane submissions that reproduced
locally.  It never executes a submitted command or imports anything named by a
submission.  Verification reuses :func:`mycelium.lane_lab.verify_submission`.

Usage:
    python scripts/codec_ledger.py build submissions/*.json \
        --out labs/data/codec_candidates.json \
        --web-out web/public/data/codec_candidates.json
    python scripts/codec_ledger.py check \
        --ledger labs/data/codec_candidates.json \
        --web-out web/public/data/codec_candidates.json
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCHEMA = "mycelium-codec-candidates@1"
DEFAULT_LEDGER = "labs/data/codec_candidates.json"
DEFAULT_WEB_LEDGER = "web/public/data/codec_candidates.json"
MAX_SUBMISSION_BYTES = 256 * 1024
MAX_SUBMISSION_FILES = 1000
GENERATED_BY = (
    "python scripts/codec_ledger.py build --submissions <files-or-dirs> "
    "--out labs/data/codec_candidates.json "
    "--web-out web/public/data/codec_candidates.json"
)
DESCRIPTION = (
    "Verified candidate ledger: data-only lane submissions that reproduced "
    "locally through mycelium.lane_lab.verify_submission. Rows are candidates "
    "for inspection, not default lanes and not promotions; declared status and "
    "default-lane decisions stay separate."
)
POLICY = (
    "Only schema-valid submissions with verification status 'reproduced' and "
    "no mismatched deterministic metrics are accepted. Submitted commands are "
    "never executed. Wall-clock timings are omitted from committed rows. "
    "Promotion to a default lane requires a separate reviewed decision and release."
)
TIMING_FIELDS = frozenset({"fit_ms", "encode_ms", "decode_ms", "search_ms"})


def _reject_constant(value: str):
    raise ValueError(f"non-finite JSON number: {value}")


def _read_submission(path: Path) -> Any:
    """Read one submission with a byte cap and strict JSON parsing."""
    try:
        info = path.stat()
    except OSError as error:
        raise ValueError(f"cannot stat submission: {error}") from error
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("submission is not a regular file")
    if info.st_size > MAX_SUBMISSION_BYTES:
        raise ValueError(
            f"submission is larger than {MAX_SUBMISSION_BYTES} bytes"
        )
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise ValueError(f"cannot read submission: {error}") from error
    if len(raw) > MAX_SUBMISSION_BYTES:
        raise ValueError(
            f"submission is larger than {MAX_SUBMISSION_BYTES} bytes"
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("submission is not valid UTF-8") from error
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except ValueError as error:
        raise ValueError(f"invalid JSON: {error}") from error


def _collect_inputs(paths: Iterable[str]) -> list[Path]:
    files: list[Path] = []
    for value in paths:
        path = Path(value)
        if path.is_dir():
            files.extend(
                sorted(
                    child
                    for child in path.iterdir()
                    if child.is_file() and child.suffix.lower() == ".json"
                )
            )
        else:
            files.append(path)
    unique: list[Path] = []
    seen: set[str] = set()
    for path in files:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path.absolute())
        if key not in seen:
            seen.add(key)
            unique.append(path)
    if len(unique) > MAX_SUBMISSION_FILES:
        raise ValueError(
            f"too many submission files (limit {MAX_SUBMISSION_FILES})"
        )
    return sorted(unique, key=lambda item: (item.name, str(item)))


def _safe_source(path: Path) -> str:
    try:
        relative = path.resolve().relative_to(Path.cwd().resolve())
        return relative.as_posix()
    except (OSError, ValueError):
        return path.name


def _profile_kind(profile_name: str | None) -> str:
    if not isinstance(profile_name, str) or not profile_name:
        return "unknown"
    try:
        from mycelium import lane_lab

        info = lane_lab.profile_info(profile_name)
    except Exception:
        return "unknown"
    kind = info.get("kind") if isinstance(info, dict) else None
    if not isinstance(kind, str) or not kind:
        return "unknown"
    return kind


def _search_id_from_spec(spec: Any) -> str:
    if not isinstance(spec, dict):
        return "unknown"
    search = spec.get("search")
    if not isinstance(search, dict):
        return "flat.v1.c0.n0.rnone"
    policy = search.get("policy", "flat")
    version = search.get("spec", 1)
    budget = search.get("candidate_budget", 0)
    nprobe = search.get("nprobe", 0)
    rerank = search.get("rerank", "none")
    return f"{policy}.v{version}.c{budget}.n{nprobe}.r{rerank}"


def _normalize_metrics(metrics: Any) -> dict:
    if not isinstance(metrics, dict):
        return {}
    normalized = copy.deepcopy(metrics)
    # Keep deterministic JSON-safe values only; timings are repaint noise.
    for key, value in list(normalized.items()):
        if key in TIMING_FIELDS:
            normalized.pop(key, None)
        elif isinstance(value, float) and not math.isfinite(value):
            normalized.pop(key, None)
    return normalized


def _row_identity(row: dict) -> tuple:
    return (
        str(row.get("spec_hash") or ""),
        str(row.get("corpus_profile") or ""),
        str(row.get("corpus_hash") or ""),
        str(row.get("bench_backend") or "compute"),
        str(row.get("search_profile") or ""),
    )


def _recall_value(row: dict) -> tuple[float | None, str]:
    metrics = row.get("metrics") or {}
    recall = metrics.get("recall_at_10")
    if isinstance(recall, (int, float)) and not isinstance(recall, bool) and math.isfinite(recall):
        return float(recall), "recall_at_10"
    self_hit = metrics.get("self_hit")
    if isinstance(self_hit, (int, float)) and not isinstance(self_hit, bool) and math.isfinite(self_hit):
        return float(self_hit), "self_hit"
    return None, "none"


def _numeric(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value):
        return None
    return float(value)


def compute_pareto(rows: list[dict]) -> list[dict]:
    """Return non-dominated rows grouped by profile and backend.

    Objectives: smaller bytes_per_code, smaller MSE, larger recall.  Ties are
    deterministic and do not create a dominance relation unless at least one
    objective is strictly better.
    """
    groups: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        group = (
            str(row.get("corpus_profile") or ""),
            str(row.get("bench_backend") or "compute"),
        )
        groups.setdefault(group, []).append(row)

    pareto: list[dict] = []
    for group_key in sorted(groups):
        scored: list[tuple[dict, float, float, float | None, str]] = []
        for row in groups[group_key]:
            metrics = row.get("metrics") or {}
            bytes_per_code = _numeric(metrics.get("bytes_per_code"))
            mse = _numeric(metrics.get("mse"))
            recall, recall_name = _recall_value(row)
            if bytes_per_code is None or mse is None:
                continue
            scored.append((row, bytes_per_code, mse, recall, recall_name))

        frontier: list[tuple[dict, float, float, float | None, str]] = []
        for candidate in scored:
            _row, c_bytes, c_mse, c_recall, _c_name = candidate
            dominated = False
            for other in scored:
                if other is candidate:
                    continue
                _o_row, o_bytes, o_mse, o_recall, _o_name = other
                no_worse = o_bytes <= c_bytes and o_mse <= c_mse
                strictly_better = o_bytes < c_bytes or o_mse < c_mse
                if c_recall is not None:
                    if o_recall is None:
                        no_worse = False
                    else:
                        no_worse = no_worse and o_recall >= c_recall
                        strictly_better = strictly_better or o_recall > c_recall
                if no_worse and strictly_better:
                    dominated = True
                    break
            if not dominated:
                frontier.append(candidate)

        frontier.sort(
            key=lambda item: (
                item[1],
                item[2],
                -(item[3] if item[3] is not None else -1.0),
                str(item[0].get("lane_id") or ""),
                str(item[0].get("spec_hash") or ""),
            )
        )
        for row, bytes_per_code, mse, recall, recall_name in frontier:
            metrics = row.get("metrics") or {}
            entry = {
                "lane_id": row.get("lane_id"),
                "spec_hash": row.get("spec_hash"),
                "corpus_profile": row.get("corpus_profile"),
                "corpus_kind": row.get("corpus_kind"),
                "bench_backend": row.get("bench_backend"),
                "search_profile": row.get("search_profile"),
                "bytes_per_code": metrics.get("bytes_per_code"),
                "mse": metrics.get("mse"),
                "recall_at_10": metrics.get("recall_at_10"),
                "recall_metric": recall_name if recall is not None else "none",
                "self_hit": metrics.get("self_hit"),
                "query_count": metrics.get("query_count"),
            }
            pareto.append(entry)
    return pareto


def build_ledger(input_paths: Iterable[str]) -> tuple[dict, dict]:
    """Verify submissions and build the deterministic ledger payload."""
    files = _collect_inputs(input_paths)
    try:
        from mycelium.lane_lab import verify_submission
    except Exception as error:  # pragma: no cover - depends on environment
        raise RuntimeError(f"cannot import mycelium.lane_lab: {error}") from error

    accepted_by_key: dict[tuple, dict] = {}
    rejected: list[dict] = []
    duplicates = 0

    for path in files:
        source = _safe_source(path)
        try:
            data = _read_submission(path)
            if not isinstance(data, dict):
                raise ValueError("submission must be a JSON object")
            receipt = verify_submission(data)
            if not isinstance(receipt, dict) or not receipt.get("valid"):
                errors = receipt.get("errors") if isinstance(receipt, dict) else None
                reason = "; ".join(str(item) for item in errors) if errors else "validation failed"
                raise ValueError(reason)
            checks = receipt.get("checks") or {}
            mismatches = checks.get("mismatched_metrics") or []
            if receipt.get("status") != "reproduced" or mismatches:
                reason = "verification status is not reproduced"
                if mismatches:
                    reason += ": " + ", ".join(str(item) for item in mismatches)
                raise ValueError(reason)
            if checks.get("reproduced_metrics") is False:
                raise ValueError("verification did not reproduce the metrics")
        except Exception as error:
            rejected.append({"source": source, "reason": str(error)})
            continue

        try:
            spec = data.get("spec")
            spec_hash = data.get("spec_hash")
            lane_id = checks.get("lane_id")
            if not isinstance(lane_id, str) or not lane_id:
                lane_id = spec.get("lane_id") if isinstance(spec, dict) else None
            if not isinstance(lane_id, str) or not lane_id:
                raise ValueError("verified submission has no lane id")
            if not isinstance(spec_hash, str) or not spec_hash:
                raise ValueError("verified submission has no spec hash")
            corpus_profile = receipt.get("corpus_profile") or data.get("corpus_profile")
            if not isinstance(corpus_profile, str) or not corpus_profile:
                raise ValueError("verified submission has no corpus profile")
            corpus_hash = data.get("corpus_hash")
            if not isinstance(corpus_hash, str) or not corpus_hash:
                raise ValueError("verified submission has no corpus hash")
            backend = data.get("bench_backend") or "compute"
            if backend not in ("compute", "store"):
                raise ValueError(f"unsupported bench_backend: {backend!r}")
            metrics = _normalize_metrics(data.get("metrics"))
            if not metrics:
                raise ValueError("verified submission has no metrics")
            search_profile = data.get("search_profile") or metrics.get("search_profile")
            if not isinstance(search_profile, str) or not search_profile:
                search_profile = _search_id_from_spec(spec)
            row = {
                "lane_id": lane_id,
                "spec_hash": spec_hash,
                "spec": copy.deepcopy(spec),
                "corpus_profile": corpus_profile,
                "corpus_hash": corpus_hash,
                "corpus_kind": _profile_kind(corpus_profile),
                "bench_backend": backend,
                "search_profile": search_profile,
                "metrics": metrics,
                "submitter": data.get("submitter") if isinstance(data.get("submitter"), str) else "",
                "verified_status": "reproduced",
                "promotion_status": "not-promoted",
                "sources": [source],
            }
        except Exception as error:
            rejected.append({"source": source, "reason": str(error)})
            continue

        key = _row_identity(row)
        if key in accepted_by_key:
            duplicates += 1
            existing = accepted_by_key[key]
            if source not in existing["sources"]:
                existing["sources"] = sorted([*existing["sources"], source])
            continue
        accepted_by_key[key] = row

    rows = sorted(
        accepted_by_key.values(),
        key=lambda row: (
            str(row.get("corpus_profile") or ""),
            str(row.get("lane_id") or ""),
            str(row.get("spec_hash") or ""),
            str(row.get("bench_backend") or ""),
            str(row.get("search_profile") or ""),
        ),
    )
    pareto = compute_pareto(rows)
    summary = {
        "accepted": len(rows),
        "rejected": len(rejected),
        "duplicates": duplicates,
        "input_files": len(files),
    }
    ledger = {
        "schema": SCHEMA,
        "description": DESCRIPTION,
        "generated_by": GENERATED_BY,
        "policy": POLICY,
        "summary": summary,
        "rows": rows,
        "pareto": pareto,
    }
    report = {
        "schema": SCHEMA,
        "out": None,
        "web_out": None,
        "summary": summary,
        "rejected": rejected,
        "rows": [
            {
                "lane_id": row["lane_id"],
                "corpus_profile": row["corpus_profile"],
                "bench_backend": row["bench_backend"],
                "spec_hash": row["spec_hash"],
            }
            for row in rows
        ],
        "pareto": len(pareto),
    }
    return ledger, report


def _dumps(payload: dict) -> bytes:
    return (
        json.dumps(
            payload,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")


def _atomic_write(path_value: str | os.PathLike, payload: bytes) -> None:
    path = Path(path_value)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_name, 0o644)
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _check_ledger_payload(payload: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["ledger must be a JSON object"]
    if payload.get("schema") != SCHEMA:
        errors.append(f"schema must be {SCHEMA}")
    for field in ("description", "generated_by", "policy"):
        if not isinstance(payload.get(field), str) or not payload[field].strip():
            errors.append(f"{field} must be a non-empty string")
    rows = payload.get("rows")
    pareto = payload.get("pareto")
    summary = payload.get("summary")
    if not isinstance(rows, list):
        errors.append("rows must be a list")
        rows = []
    if not isinstance(pareto, list):
        errors.append("pareto must be a list")
        pareto = []
    if not isinstance(summary, dict):
        errors.append("summary must be an object")
        summary = {}
    for field in ("accepted", "rejected", "duplicates", "input_files"):
        value = summary.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            errors.append(f"summary.{field} must be a non-negative integer")
    if summary.get("accepted") != len(rows):
        errors.append("summary.accepted must equal len(rows)")
    seen: set[tuple] = set()
    identities: list[tuple] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            errors.append(f"rows[{index}] must be an object")
            continue
        required = (
            "lane_id",
            "spec_hash",
            "spec",
            "corpus_profile",
            "corpus_hash",
            "corpus_kind",
            "bench_backend",
            "search_profile",
            "metrics",
            "verified_status",
            "promotion_status",
            "sources",
        )
        for field in required:
            if field not in row:
                errors.append(f"rows[{index}] missing {field}")
        if row.get("verified_status") != "reproduced":
            errors.append(f"rows[{index}].verified_status must be reproduced")
        if row.get("promotion_status") != "not-promoted":
            errors.append(f"rows[{index}].promotion_status must be not-promoted")
        if row.get("bench_backend") not in ("compute", "store"):
            errors.append(f"rows[{index}].bench_backend must be compute or store")
        if not isinstance(row.get("sources"), list) or not row.get("sources"):
            errors.append(f"rows[{index}].sources must be a non-empty list")
        metrics = row.get("metrics")
        if not isinstance(metrics, dict) or not metrics:
            errors.append(f"rows[{index}].metrics must be a non-empty object")
        identity = _row_identity(row)
        if identity in seen:
            errors.append(f"rows[{index}] is a duplicate")
        seen.add(identity)
        identities.append(identity)
    # Rows are sorted by profile, lane, spec hash, backend, search.
    sort_keys = [
        (
            str(row.get("corpus_profile") or ""),
            str(row.get("lane_id") or ""),
            str(row.get("spec_hash") or ""),
            str(row.get("bench_backend") or ""),
            str(row.get("search_profile") or ""),
        )
        for row in rows
        if isinstance(row, dict)
    ]
    if sort_keys != sorted(sort_keys):
        errors.append("rows must be in deterministic sorted order")
    expected_pareto = compute_pareto(rows)
    if pareto != expected_pareto:
        errors.append("pareto does not match rows")
    # Reject absolute paths or timestamps in the committed rows.
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        for source in row.get("sources") or []:
            if isinstance(source, str) and (source.startswith("/") or "\\" in source):
                errors.append(f"rows[{index}].sources must be relative basenames")
    return errors


def _check_ledger_files(ledger_path: str, web_out: str | None) -> tuple[list[str], dict]:
    errors: list[str] = []
    try:
        payload = json.loads(
            Path(ledger_path).read_text(encoding="utf-8"),
            parse_constant=_reject_constant,
        )
    except Exception as error:
        return [f"cannot read ledger {ledger_path}: {error}"], {}
    errors.extend(_check_ledger_payload(payload))
    if web_out:
        try:
            web_raw = Path(web_out).read_bytes()
            ledger_raw = Path(ledger_path).read_bytes()
            if web_raw != ledger_raw:
                errors.append("web ledger is not byte-identical to the labs ledger")
        except OSError as error:
            errors.append(f"cannot read web ledger {web_out}: {error}")
    return errors, payload


def _print_json(payload: dict) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def cmd_build(args) -> int:
    paths = list(args.submissions or []) + list(args.paths or [])
    if not paths:
        print("error: provide at least one submission file or directory", file=sys.stderr)
        return 2
    try:
        ledger, report = build_ledger(paths)
        payload = _dumps(ledger)
        _atomic_write(args.out, payload)
        if args.web_out:
            _atomic_write(args.web_out, payload)
        report["out"] = _safe_source(Path(args.out))
        if args.web_out:
            report["web_out"] = _safe_source(Path(args.web_out))
        report["valid"] = True
    except Exception as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    _print_json(report)
    if args.strict and report["summary"]["rejected"]:
        return 1
    return 0


def cmd_check(args) -> int:
    errors, payload = _check_ledger_files(args.ledger, args.web_out)
    report = {
        "schema": SCHEMA,
        "valid": not errors,
        "ledger": _safe_source(Path(args.ledger)),
        "web_out": _safe_source(Path(args.web_out)) if args.web_out else None,
        "rows": len(payload.get("rows", [])) if isinstance(payload, dict) else 0,
        "pareto": len(payload.get("pareto", [])) if isinstance(payload, dict) else 0,
        "errors": errors,
    }
    _print_json(report)
    return 0 if not errors else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build and check the verified codec candidate ledger."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser(
        "build",
        help="verify submissions and write the committed ledger",
    )
    build.add_argument(
        "paths",
        nargs="*",
        help="submission JSON files or directories (directories use *.json)",
    )
    build.add_argument(
        "--submissions",
        action="append",
        default=[],
        help="submission JSON file or directory (repeatable)",
    )
    build.add_argument("--out", default=DEFAULT_LEDGER, help="labs ledger path")
    build.add_argument("--web-out", default=DEFAULT_WEB_LEDGER, help="site ledger path")
    build.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 if any input submission is rejected",
    )
    build.set_defaults(handler=cmd_build)

    check = subparsers.add_parser(
        "check",
        help="validate a committed ledger and its web copy",
    )
    check.add_argument("--ledger", default=DEFAULT_LEDGER, help="committed ledger path")
    check.add_argument(
        "--web-out",
        default=DEFAULT_WEB_LEDGER,
        help="web ledger path to compare byte-for-byte",
    )
    check.set_defaults(handler=cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
