#!/usr/bin/env python3
"""Generate the live-stats frames from committed receipts.

Frames: ``lanes``, ``sql``, ``durability``, ``scale``, and ``releases``. Each
frame carries source paths and source hashes. ``--check`` fails if a committed
JSON copy, the lanes SVG badge, or a generated Markdown block is missing,
invalid, stale, or was not regenerated after a receipt edit.

Usage:
  python scripts/live_frame.py          # build the JSON copies, badge, and Markdown blocks
  python scripts/live_frame.py --check  # fail if a committed output drifted
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-live-frame@1"
DEFAULT_SCHEMA = "mycelium-lane-default@1"
SOAK_SCHEMA = "mycelium-soak@1"
SCALE_RUN_SCHEMA = "mycelium-scale-run@1"
PRODUCT_FANOUT_SCHEMA = "mycelium-product-fanout@1"
RELEASES_SCHEMA = "mycelium-releases@1"

LANE_DEFAULT = "labs/data/lane_default.json"
LANE_REPORT = "labs/data/lane_real_report.json"
SQL_RECEIPT = "labs/data/sql_index_counts_t305.json"
RELEASES_LEDGER = "web/src/data/releases.json"
SOAK_RECEIPTS = (
    ("labs/data/t227_soak_smoke.json", "T227"),
    ("labs/data/s5_soak_600.json", "T191"),
    ("labs/data/t228_soak_24h.json", "T228"),
)
SCALE_RECEIPTS = (
    ("labs/data/stream_sift10m_q8_np40_r3.json", "T216"),
    ("labs/data/stream_sift1m_graph_m12_batch8.json", "T234"),
    ("labs/data/product_fanout_sift1m_vectors_t245.json", "T245"),
    ("labs/data/product_fanout_sift10m_bounded_vectors_r4.json", "T240-PERF"),
)
LANE_NOTE = "Stable is the default lane; frontier rows are measured candidates."
SQL_NOTE = "Fewer milliseconds means faster. Every row comes from the same receipt."
DURABILITY_NOTE = "Each row is a completed mycelium-soak@1 receipt with verify_ok true and zero errors."
SCALE_NOTE = "Committed SIFT scale and fanout receipts measured on the common host in scope."
RELEASES_NOTE = "Local version is compared with the published registry snapshot; run releases:sync to refresh."

ALLOWED_STATUSES = ("stable", "frontier", "frontrunner", "deprecated")
COLUMNS = ["lane", "status", "bytes", "recall@10"]
HEADER = "Lane frontier"
MARKER_RE = re.compile(r"<!-- live-frame:([a-z0-9-]+) -->")
TASK_RE = re.compile(r"^T\d+(?:-[A-Za-z0-9]+)*$")
SKIP_DIRS = {
    "node_modules",
    "target",
    "build",
    "dist",
    "_site",
    "_includes",
    "site-packages",
    "venv",
}
RAW_FRAME_PATH = "web/public/data/live-frame.json"
BADGE_PATH = "web/public/data/live-frame-lanes.svg"


class FrameError(ValueError):
    """Raised when a receipt or a generated frame breaks the contract."""


def output_paths(root: Path = ROOT) -> tuple[Path, Path]:
    """Return the canonical web frame and its Jekyll docs copy."""
    return (
        root / "web" / "public" / "data" / "live-frame.json",
        root / "docs" / "_data" / "live_frame.json",
    )


def badge_output_path(root: Path = ROOT) -> Path:
    """Return the generated SVG badge path for the lanes frame."""
    return root / BADGE_PATH


def _read_json(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise FrameError(f"cannot read {path}: {exc}") from exc
    try:
        return json.loads(text)
    except ValueError as exc:
        raise FrameError(f"{path} is not valid JSON: {exc}") from exc


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise FrameError(f"{label} must be an object")
    return value


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FrameError(f"{label} must be a non-empty string")
    return value


def _integer(value: Any, label: str, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise FrameError(f"{label} must be an integer")
    if minimum is not None and value < minimum:
        raise FrameError(f"{label} must be >= {minimum}")
    return value


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FrameError(f"{label} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise FrameError(f"{label} must be finite")
    return number


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        digest.update(path.read_bytes())
    except OSError as exc:
        raise FrameError(f"cannot read {path}: {exc}") from exc
    return digest.hexdigest()


def _relative(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _frame_status(value: Any, label: str) -> str:
    if not isinstance(value, str) or value not in ALLOWED_STATUSES:
        allowed = ", ".join(ALLOWED_STATUSES)
        raise FrameError(f"{label} has unknown frame status {value!r}; expected one of {allowed}")
    return value


def _task(value: Any, label: str) -> str:
    task = _text(value, label)
    if not TASK_RE.fullmatch(task):
        raise FrameError(f"{label} must look like a task key such as T39 or T305-SQL-WXK5N")
    return task


def _record_source(sources: list[dict[str, str]], root: Path, path: str, label: str) -> str:
    file_path = root / path
    if not file_path.is_file():
        raise FrameError(f"cannot read {file_path}: source receipt is missing")
    sources.append(
        {
            "label": label,
            "path": path,
            "sha256": _sha256(file_path),
        }
    )
    return path


def _validate_default(data: Any) -> dict[str, Any]:
    default = _mapping(data, "lane default receipt")
    if default.get("schema") != DEFAULT_SCHEMA:
        raise FrameError(
            f"lane default schema is {default.get('schema')!r}, expected {DEFAULT_SCHEMA!r}"
        )
    _text(default.get("codec"), "lane default codec")
    _integer(default.get("base_bits"), "lane default base_bits", minimum=0)
    _integer(default.get("residual_bits"), "lane default residual_bits", minimum=0)
    _text(default.get("example_lane_id"), "lane default example_lane_id")
    _text(default.get("status"), "lane default status")
    return default


def _validate_report(data: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    report = _mapping(data, "lane real report")
    dataset = _mapping(report.get("dataset"), "report dataset")
    _text(dataset.get("source"), "report dataset source")
    _integer(dataset.get("dim"), "report dataset dim", minimum=1)
    if not isinstance(dataset.get("holdout"), bool):
        raise FrameError("report dataset holdout must be a boolean")

    _mapping(report.get("corpus"), "report corpus")
    candidates = _integer(report.get("candidates"), "report candidates", minimum=0)
    passed = _integer(report.get("passed"), "report passed", minimum=0)
    failed = _integer(report.get("failed"), "report failed", minimum=0)
    if passed + failed != candidates:
        raise FrameError("report passed + failed must equal candidates")
    if failed != 0:
        raise FrameError(f"report has {failed} failed candidates; the frame needs a clean receipt")

    pareto = report.get("pareto")
    if not isinstance(pareto, list) or not pareto:
        raise FrameError("report pareto must be a non-empty list")
    pareto_count = _integer(report.get("pareto_count"), "report pareto_count", minimum=0)
    if pareto_count != len(pareto):
        raise FrameError(
            f"report pareto_count is {pareto_count}, but pareto has {len(pareto)} rows"
        )

    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(pareto):
        row = _mapping(raw, f"pareto[{index}]")
        lane_id = _text(row.get("lane_id"), f"pareto[{index}].lane_id")
        if lane_id in seen:
            raise FrameError(f"duplicate lane_id {lane_id!r} in report")
        seen.add(lane_id)
        receipt_status = row.get("status")
        if receipt_status != "ok":
            raise FrameError(
                f"pareto[{index}] {lane_id} has unsupported lane receipt status "
                f"{receipt_status!r}; expected 'ok'"
            )
        metrics = _mapping(row.get("metrics"), f"pareto[{index}].metrics")
        bytes_per_code = _number(
            metrics.get("bytes_per_code"), f"pareto[{index}].metrics.bytes_per_code"
        )
        if bytes_per_code <= 0:
            raise FrameError(f"pareto[{index}].metrics.bytes_per_code must be > 0")
        recall = _number(
            metrics.get("recall_at_10"), f"pareto[{index}].metrics.recall_at_10"
        )
        if not 0.0 <= recall <= 1.0:
            raise FrameError(f"pareto[{index}].metrics.recall_at_10 must be between 0 and 1")
        rows.append(
            {
                "lane_id": lane_id,
                "bytes_per_code": bytes_per_code,
                "recall_at_10": recall,
            }
        )
    return dataset, rows


def _scope(dataset: dict[str, Any]) -> str:
    split = "holdout" if dataset["holdout"] else "evaluation"
    return f"{dataset['source']} {split}, {dataset['dim']}D"


def _format_trim(value: float, digits: int) -> str:
    text = f"{value:.{digits}f}".rstrip("0").rstrip(".")
    return text if text else "0"


def _format_bytes(value: float) -> str:
    return f"{value:g} B"


def _format_recall(value: float) -> str:
    return f"{value * 100:.1f}%"


def _format_ms(value: float) -> str:
    return f"{_format_trim(value, 3)} ms"


def _format_seconds(value: float) -> str:
    return f"{_format_trim(value, 3)} s"


def _format_speedup(value: float) -> str:
    return f"{_format_trim(value, 2)}x"


def _format_qps(value: float) -> str:
    return _format_trim(value, 2)


def _format_rss(value: float) -> str:
    return f"{_format_trim(value, 1)} MB"


def _build_lanes_frame(root: Path) -> dict[str, Any]:
    default_path = root / LANE_DEFAULT
    report_path = root / LANE_REPORT
    default = _validate_default(_read_json(default_path))
    dataset, source_rows = _validate_report(_read_json(report_path))
    scope = _scope(dataset)

    default_lane_id = default["example_lane_id"]
    if not any(row["lane_id"] == default_lane_id for row in source_rows):
        raise FrameError(
            f"default lane {default_lane_id!r} is absent from the real report pareto"
        )

    default_label = (
        f"{default['codec']} {default['base_bits']}+{default['residual_bits']}"
    )
    rows: list[dict[str, Any]] = []
    for source_row in source_rows:
        lane_id = source_row["lane_id"]
        status = _frame_status(
            "stable" if lane_id == default_lane_id else "frontier",
            f"lanes row {lane_id}",
        )
        label = default_label if status == "stable" else lane_id
        rows.append(
            {
                "cells": [
                    label,
                    status,
                    _format_bytes(source_row["bytes_per_code"]),
                    _format_recall(source_row["recall_at_10"]),
                ],
                "lane_id": lane_id,
                "status": status,
                "source": LANE_REPORT,
                "scope": scope,
                "task": "T39",
                "_sort_bytes": source_row["bytes_per_code"],
            }
        )
    rows.sort(
        key=lambda row: (
            0 if row["status"] == "stable" else 1,
            row["_sort_bytes"],
            row["lane_id"],
        )
    )
    for row in rows:
        row.pop("_sort_bytes")

    sources: list[dict[str, str]] = []
    _record_source(sources, root, LANE_DEFAULT, "default")
    _record_source(sources, root, LANE_REPORT, "receipt")
    return {
        "title": HEADER,
        "scope": scope,
        "note": LANE_NOTE,
        "columns": list(COLUMNS),
        "rows": rows,
        "sources": sources,
    }


def _sql_case_task(sql: str) -> str:
    upper = sql.upper()
    if (
        "GROUP BY" in upper
        or "DISTINCT" in upper
        or re.search(r"\bCOUNT\(\s*[A-Za-z_][A-Za-z0-9_]*\s*\)", sql, re.IGNORECASE)
    ):
        return "T305-SQL-WXK5N"
    return "T306-SQL-Z8E5X"


def _build_sql_frame(root: Path) -> dict[str, Any]:
    path = root / SQL_RECEIPT
    data = _mapping(_read_json(path), "sql index receipt")
    count = _integer(data.get("count"), "sql receipt count", minimum=1)
    dim = _integer(data.get("dim"), "sql receipt dim", minimum=1)
    dialect = _text(data.get("dialect"), "sql receipt dialect")
    build_s = _number(data.get("build_s"), "sql receipt build_s")
    index_s = _number(data.get("index_s"), "sql receipt index_s")
    if build_s <= 0 or index_s <= 0:
        raise FrameError("sql receipt build_s and index_s must be > 0")

    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        raise FrameError("sql receipt cases must be a non-empty list")
    scope = (
        f"{dialect} {count} rows, dim {dim}; build {_format_seconds(build_s)}, "
        f"index {_format_seconds(index_s)}"
    )
    rows: list[dict[str, Any]] = []
    seen_sql: set[str] = set()
    for index, raw in enumerate(cases):
        case = _mapping(raw, f"sql cases[{index}]")
        sql = _text(case.get("sql"), f"sql cases[{index}].sql")
        if sql in seen_sql:
            raise FrameError(f"sql receipt has duplicate case {sql!r}")
        seen_sql.add(sql)
        fast = _number(case.get("fast_ms"), f"sql cases[{index}].fast_ms")
        fallback = _number(case.get("fallback_ms"), f"sql cases[{index}].fallback_ms")
        speedup = _number(case.get("speedup"), f"sql cases[{index}].speedup")
        _integer(case.get("groups"), f"sql cases[{index}].groups", minimum=1)
        if fast <= 0 or fallback <= 0 or speedup <= 0:
            raise FrameError(f"sql cases[{index}] timings and speedup must be > 0")
        rows.append(
            {
                "cells": [
                    sql,
                    _format_ms(fast),
                    _format_ms(fallback),
                    _format_speedup(speedup),
                ],
                "source": SQL_RECEIPT,
                "scope": scope,
                "task": _sql_case_task(sql),
                "_sort_speedup": speedup,
            }
        )
    rows.sort(key=lambda row: (-row["_sort_speedup"], row["cells"][0]))
    for row in rows:
        row.pop("_sort_speedup")

    sources: list[dict[str, str]] = []
    _record_source(sources, root, SQL_RECEIPT, "receipt")
    return {
        "title": "SQL payload-index cases",
        "scope": scope,
        "note": SQL_NOTE,
        "columns": ["sql", "fast ms", "fallback ms", "speedup"],
        "rows": rows,
        "sources": sources,
    }


def _build_durability_frame(root: Path) -> dict[str, Any]:
    scope = "complete committed soak receipts with zero errors"
    sources: list[dict[str, str]] = []
    rows: list[dict[str, Any]] = []
    for rel, task in SOAK_RECEIPTS:
        data = _mapping(_read_json(root / rel), f"soak receipt {rel}")
        if data.get("schema") != SOAK_SCHEMA:
            raise FrameError(
                f"{rel} schema is {data.get('schema')!r}, expected {SOAK_SCHEMA!r}"
            )
        soak = _mapping(data.get("soak"), f"{rel}.soak")
        if soak.get("complete") is not True:
            raise FrameError(f"{rel} soak is not complete")
        errors = soak.get("errors")
        if not isinstance(errors, list):
            raise FrameError(f"{rel}.soak.errors must be a list")
        if errors:
            raise FrameError(f"{rel} soak has {len(errors)} errors; the frame needs a clean run")
        if soak.get("verify_ok") is not True:
            raise FrameError(f"{rel} soak verify_ok must be true")
        active = _number(soak.get("cumulative_seconds"), f"{rel}.soak.cumulative_seconds")
        cycles = _integer(soak.get("cycles"), f"{rel}.soak.cycles", minimum=0)
        operations = _integer(soak.get("operations"), f"{rel}.soak.operations", minimum=0)
        p99 = _number(soak.get("p99_ms"), f"{rel}.soak.p99_ms")
        rss = _number(soak.get("rss_peak_mb"), f"{rel}.soak.rss_peak_mb")
        if active <= 0 or p99 <= 0 or rss <= 0:
            raise FrameError(f"{rel} soak duration, p99, and peak RSS must be > 0")
        label = Path(rel).stem
        _record_source(sources, root, rel, label)
        rows.append(
            {
                "cells": [
                    label,
                    _format_seconds(active),
                    f"{cycles:,}",
                    f"{operations:,}",
                    str(len(errors)),
                    _format_ms(p99),
                    _format_rss(rss),
                ],
                "source": rel,
                "scope": scope,
                "task": _task(task, f"soak task for {rel}"),
                "_sort_active": active,
            }
        )
    rows.sort(key=lambda row: (row["_sort_active"], row["cells"][0]))
    for row in rows:
        row.pop("_sort_active")
    return {
        "title": "Durability soak runs",
        "scope": scope,
        "note": DURABILITY_NOTE,
        "columns": ["run", "active", "cycles", "operations", "errors", "p99", "peak RSS"],
        "rows": rows,
        "sources": sources,
    }


def _scale_common(
    data: dict[str, Any], rel: str
) -> tuple[dict[str, Any], tuple[str, int, float]]:
    corpus = _mapping(data.get("corpus"), f"{rel}.corpus")
    _text(corpus.get("name"), f"{rel}.corpus.name")
    _integer(corpus.get("count"), f"{rel}.corpus.count", minimum=1)
    _integer(corpus.get("dim"), f"{rel}.corpus.dim", minimum=1)
    if corpus.get("synthetic") is not False:
        raise FrameError(f"{rel} corpus must be non-synthetic")
    hardware = _mapping(data.get("hardware"), f"{rel}.hardware")
    cpu = _text(hardware.get("cpu"), f"{rel}.hardware.cpu")
    cores = _integer(hardware.get("cores"), f"{rel}.hardware.cores", minimum=1)
    ram_gb = _number(hardware.get("ram_gb"), f"{rel}.hardware.ram_gb")
    if ram_gb <= 0:
        raise FrameError(f"{rel}.hardware.ram_gb must be > 0")
    return corpus, (cpu, cores, ram_gb)


def _build_scale_frame(root: Path) -> dict[str, Any]:
    sources: list[dict[str, str]] = []
    rows: list[dict[str, Any]] = []
    hardware: tuple[str, int, float] | None = None
    dim: int | None = None
    counts: set[int] = set()
    for rel, task in SCALE_RECEIPTS:
        data = _mapping(_read_json(root / rel), f"scale receipt {rel}")
        corpus, receipt_hardware = _scale_common(data, rel)
        if hardware is None:
            hardware = receipt_hardware
        elif receipt_hardware != hardware:
            raise FrameError(f"{rel} hardware differs from the other scale receipts")
        receipt_dim = corpus["dim"]
        if dim is None:
            dim = receipt_dim
        elif receipt_dim != dim:
            raise FrameError(f"{rel} corpus dim differs from the other scale receipts")
        counts.add(corpus["count"])
        schema = data.get("schema")
        label = Path(rel).stem
        _record_source(sources, root, rel, label)
        if schema == SCALE_RUN_SCHEMA:
            metrics = _mapping(data.get("metrics"), f"{rel}.metrics")
            recall = _number(metrics.get("recall_at_10"), f"{rel}.metrics.recall_at_10")
            p50 = _number(metrics.get("p50_ms"), f"{rel}.metrics.p50_ms")
            qps = _number(metrics.get("qps"), f"{rel}.metrics.qps")
            rss = _number(metrics.get("rss_mb"), f"{rel}.metrics.rss_mb")
            if not 0.0 <= recall <= 1.0:
                raise FrameError(f"{rel}.metrics.recall_at_10 must be between 0 and 1")
            if p50 <= 0 or qps <= 0 or rss <= 0:
                raise FrameError(f"{rel} metrics p50, qps, and rss must be > 0")
            rows.append(
                {
                    "cells": [
                        label,
                        corpus["name"],
                        _format_recall(recall),
                        _format_ms(p50),
                        _format_qps(qps),
                        _format_rss(rss),
                    ],
                    "source": rel,
                    "scope": "",
                    "task": _task(task, f"scale task for {rel}"),
                    "_sort": (-corpus["count"], label),
                }
            )
        elif schema == PRODUCT_FANOUT_SCHEMA:
            results = data.get("results")
            if not isinstance(results, list) or not results:
                raise FrameError(f"{rel}.results must be a non-empty list")
            for index, raw in enumerate(results):
                result = _mapping(raw, f"{rel}.results[{index}]")
                workers = _integer(
                    result.get("workers"), f"{rel}.results[{index}].workers", minimum=1
                )
                recall = _number(
                    result.get("recall_at_k"), f"{rel}.results[{index}].recall_at_k"
                )
                p50 = _number(result.get("p50_ms"), f"{rel}.results[{index}].p50_ms")
                qps = _number(result.get("qps"), f"{rel}.results[{index}].qps")
                rss = _number(result.get("rss_mb"), f"{rel}.results[{index}].rss_mb")
                if not 0.0 <= recall <= 1.0:
                    raise FrameError(f"{rel}.results[{index}].recall_at_k must be between 0 and 1")
                if p50 <= 0 or qps <= 0 or rss <= 0:
                    raise FrameError(f"{rel}.results[{index}] p50, qps, and rss must be > 0")
                run_label = f"{label} w{workers}"
                rows.append(
                    {
                        "cells": [
                            run_label,
                            corpus["name"],
                            _format_recall(recall),
                            _format_ms(p50),
                            _format_qps(qps),
                            _format_rss(rss),
                        ],
                        "source": rel,
                        "scope": "",
                        "task": _task(task, f"scale task for {rel}"),
                        "_sort": (-corpus["count"], run_label),
                    }
                )
        else:
            raise FrameError(
                f"{rel} schema is {schema!r}, expected {SCALE_RUN_SCHEMA!r} or "
                f"{PRODUCT_FANOUT_SCHEMA!r}"
            )

    if hardware is None or dim is None:
        raise FrameError("scale frame has no receipts")
    if not {1_000_000, 10_000_000}.issubset(counts):
        raise FrameError("scale frame needs both 1M and 10M SIFT receipts")
    _cpu, cores, ram_gb = hardware
    scope = f"SIFT 1M/10M, {dim}D, {cores} cores, {_format_trim(ram_gb, 1)} GB RAM"
    rows.sort(key=lambda row: row["_sort"])
    for row in rows:
        row.pop("_sort")
        row["scope"] = scope
    return {
        "title": "SIFT scale receipts",
        "scope": scope,
        "note": SCALE_NOTE,
        "columns": ["run", "corpus", "recall@10", "p50", "QPS", "RSS"],
        "rows": rows,
        "sources": sources,
    }


def _build_releases_frame(root: Path) -> dict[str, Any]:
    path = root / RELEASES_LEDGER
    data = _mapping(_read_json(path), "releases ledger")
    if data.get("schema") != RELEASES_SCHEMA:
        raise FrameError(
            f"releases ledger schema is {data.get('schema')!r}, expected {RELEASES_SCHEMA!r}"
        )
    local_version = _text(data.get("local_version"), "releases local_version")
    registry_status = _text(data.get("registry_status"), "releases registry_status")
    checked_at = _text(data.get("registry_checked_at"), "releases registry_checked_at")
    registries = data.get("registries")
    if not isinstance(registries, list) or not registries:
        raise FrameError("releases registries must be a non-empty list")
    scope = (
        f"local version {local_version}; {registry_status} registry snapshot "
        f"{checked_at[:10]}"
    )
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(registries):
        registry = _mapping(raw, f"releases registries[{index}]")
        registry_id = _text(registry.get("id"), f"releases registries[{index}].id")
        if registry_id in seen:
            raise FrameError(f"releases ledger has duplicate registry {registry_id!r}")
        seen.add(registry_id)
        _text(registry.get("project"), f"releases registries[{index}].project")
        version = _text(registry.get("version"), f"releases registries[{index}].version")
        status = _text(registry.get("status"), f"releases registries[{index}].status")
        rows.append(
            {
                "cells": [registry_id, version, status],
                "source": RELEASES_LEDGER,
                "scope": scope,
                "_sort": registry_id.lower(),
            }
        )
    rows.sort(key=lambda row: row["_sort"])
    for row in rows:
        row.pop("_sort")
    sources: list[dict[str, str]] = []
    _record_source(sources, root, RELEASES_LEDGER, "ledger")
    return {
        "title": "Release registry status",
        "scope": scope,
        "note": RELEASES_NOTE,
        "columns": ["registry", "published", "state"],
        "rows": rows,
        "sources": sources,
    }


FRAME_BUILDERS = (
    ("lanes", _build_lanes_frame),
    ("sql", _build_sql_frame),
    ("durability", _build_durability_frame),
    ("scale", _build_scale_frame),
    ("releases", _build_releases_frame),
)


def build_payload(root: Path = ROOT) -> dict[str, Any]:
    """Build the frame document from receipts under ``root``."""
    frames = {name: builder(root) for name, builder in FRAME_BUILDERS}
    generated_from = sorted(
        {source["path"] for frame in frames.values() for source in frame["sources"]}
    )
    payload = {
        "schema": SCHEMA,
        "generated_from": generated_from,
        "frames": frames,
    }
    validate_payload(payload)
    return payload


def validate_payload(payload: Any) -> None:
    """Validate a frame document, including every status, task, and provenance row."""
    data = _mapping(payload, "frame payload")
    if data.get("schema") != SCHEMA:
        raise FrameError(f"frame schema is {data.get('schema')!r}, expected {SCHEMA!r}")
    generated_from = data.get("generated_from")
    if (
        not isinstance(generated_from, list)
        or not generated_from
        or any(not isinstance(item, str) or not item for item in generated_from)
    ):
        raise FrameError("generated_from must be a non-empty list of paths")
    frames = data.get("frames")
    if not isinstance(frames, dict) or not frames:
        raise FrameError("frames must be a non-empty object")

    for name, frame_raw in frames.items():
        label = f"frames[{name!r}]"
        _text(name, "frame name")
        frame = _mapping(frame_raw, label)
        _text(frame.get("title"), f"{label}.title")
        _text(frame.get("scope"), f"{label}.scope")
        if "note" in frame:
            _text(frame.get("note"), f"{label}.note")
        columns = frame.get("columns")
        if (
            not isinstance(columns, list)
            or not columns
            or any(not isinstance(column, str) or not column for column in columns)
        ):
            raise FrameError(f"{label}.columns must be a non-empty list of strings")
        if len(set(columns)) != len(columns):
            raise FrameError(f"{label}.columns must be unique")

        sources = frame.get("sources")
        if not isinstance(sources, list) or not sources:
            raise FrameError(f"{label}.sources must be a non-empty list")
        source_paths: set[str] = set()
        for index, source_raw in enumerate(sources):
            source_label = f"{label}.sources[{index}]"
            source = _mapping(source_raw, source_label)
            _text(source.get("label"), f"{source_label}.label")
            path = _text(source.get("path"), f"{source_label}.path")
            digest = _text(source.get("sha256"), f"{source_label}.sha256")
            if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
                raise FrameError(f"{source_label}.sha256 must be a lowercase SHA-256 hex digest")
            if path not in generated_from:
                raise FrameError(f"{source_label}.path {path!r} is not in generated_from")
            source_paths.add(path)

        rows = frame.get("rows")
        if not isinstance(rows, list) or not rows:
            raise FrameError(f"{label}.rows must be a non-empty list")
        seen_lanes: set[str] = set()
        for index, row_raw in enumerate(rows):
            row_label = f"{label}.rows[{index}]"
            row = _mapping(row_raw, row_label)
            if name == "lanes":
                status: str | None = _frame_status(row.get("status"), row_label)
            elif "status" in row:
                status = _text(row.get("status"), f"{row_label}.status")
            else:
                status = None
            scope = _text(row.get("scope"), f"{row_label}.scope")
            source = _text(row.get("source"), f"{row_label}.source")
            if source not in source_paths:
                raise FrameError(f"{row_label}.source {source!r} is not a declared frame source")
            if "task" in row:
                _task(row.get("task"), f"{row_label}.task")
            if name == "lanes":
                lane_id = _text(row.get("lane_id"), f"{row_label}.lane_id")
                if lane_id in seen_lanes:
                    raise FrameError(f"{row_label}.lane_id {lane_id!r} is duplicated")
                seen_lanes.add(lane_id)
            cells = row.get("cells")
            if (
                not isinstance(cells, list)
                or len(cells) != len(columns)
                or any(not isinstance(cell, str) or not cell for cell in cells)
            ):
                raise FrameError(
                    f"{row_label}.cells must have {len(columns)} non-empty string values"
                )
            if "status" in columns:
                if status is None:
                    raise FrameError(f"{row_label}.status is required by the status column")
                if cells[columns.index("status")] != status:
                    raise FrameError(f"{row_label}.cells status disagrees with row.status")
            if scope != frame["scope"]:
                raise FrameError(f"{row_label}.scope disagrees with {label}.scope")


def serialize(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def render_badge_svg(payload: dict[str, Any]) -> str:
    """Render a small SVG badge from the lanes frame JSON, never from typed stats."""
    validate_payload(payload)
    lanes = payload["frames"].get("lanes")
    if not lanes:
        raise FrameError("the SVG badge needs a lanes frame")
    columns = lanes["columns"]
    if "bytes" not in columns or "recall@10" not in columns:
        raise FrameError("the SVG badge needs bytes and recall@10 columns")
    stable_rows = [row for row in lanes["rows"] if row.get("status") == "stable"]
    if len(stable_rows) != 1:
        raise FrameError("the SVG badge needs exactly one stable lane row")
    cells = stable_rows[0]["cells"]
    left_text = "mycelium lanes"
    right_text = f"default {cells[columns.index('bytes')]} · {cells[columns.index('recall@10')]}"
    aria = f"{left_text}: {right_text}"

    def width_of(text: str) -> int:
        return round(len(text) * 6.4) + 16

    left_w = width_of(left_text)
    right_w = width_of(right_text)
    total = left_w + right_w
    left_x = round(left_w / 2, 1)
    right_x = round(left_w + right_w / 2, 1)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total}" height="20" '
        f'role="img" aria-label="{html.escape(aria, quote=True)}">\n'
        f"  <title>{html.escape(aria)}</title>\n"
        f'  <rect width="{left_w}" height="20" rx="3" fill="#3f4d46"/>\n'
        f'  <rect x="{left_w}" width="{right_w}" height="20" rx="3" fill="#2f7d57"/>\n'
        f'  <rect x="{left_w}" width="3" height="20" fill="#2f7d57"/>\n'
        f'  <g fill="#ffffff" font-family="DejaVu Sans,Verdana,sans-serif" font-size="11" '
        f'text-anchor="middle">\n'
        f'    <text x="{left_x}" y="14">{html.escape(left_text)}</text>\n'
        f'    <text x="{right_x}" y="14">{html.escape(right_text)}</text>\n'
        f"  </g>\n"
        f"</svg>\n"
    )


def _markdown_cell(value: str) -> str:
    return value.replace("|", "\\|")


def _relative_href(target: Path, destination: Path) -> str:
    return Path(os.path.relpath(destination, target.parent)).as_posix()


def render_markdown_block(frame: dict[str, Any], target: Path, root: Path) -> str:
    """Render one frame as a Markdown table with links relative to ``target``."""
    columns = frame["columns"]
    header = f"**{frame['title']}** · scope {frame['scope']}"
    if frame.get("note"):
        header += f" · {frame['note']}"
    lines = [
        header,
        "",
        "| " + " | ".join(_markdown_cell(column) for column in columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for row in frame["rows"]:
        cells = " | ".join(_markdown_cell(cell) for cell in row["cells"])
        lines.append(f"| {cells} |")
    source_links = []
    for source in frame["sources"]:
        href = _relative_href(target, root / source["path"])
        source_links.append(f"[{source['path']}]({href})")
    if len(source_links) == 1:
        sources_text = source_links[0]
    else:
        sources_text = ", ".join(source_links[:-1]) + " and " + source_links[-1]
    raw_href = _relative_href(target, root / RAW_FRAME_PATH)
    lines.extend(
        [
            "",
            f"Generated from {sources_text}. Raw frame: [live-frame.json]({raw_href}).",
        ]
    )
    return "\n".join(lines)


def _marker_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for current, dirs, names in os.walk(root):
        dirs[:] = sorted(
            name for name in dirs if not name.startswith(".") and name not in SKIP_DIRS
        )
        for name in sorted(names):
            if not name.endswith(".md"):
                continue
            path = Path(current) / name
            if not path.is_file():
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except OSError as exc:
                raise FrameError(f"cannot read {path}: {exc}") from exc
            if any(
                line.strip().startswith("<!-- live-frame:") for line in text.splitlines()
            ):
                files.append(path)
    return sorted(files)


def _declared_markers(text: str, rel: str) -> list[str]:
    ids: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("<!-- live-frame:"):
            continue
        match = MARKER_RE.fullmatch(stripped)
        if not match:
            raise FrameError(f"{rel} has a malformed live-frame marker")
        ids.append(match.group(1))
    return ids


def _replace_marker_block(text: str, rel: str, frame_id: str, block: str) -> str:
    marker = f"<!-- live-frame:{frame_id} -->"
    pattern = re.compile(rf"(?m)^[ \t]*{re.escape(marker)}[ \t]*$")
    positions = [(match.start(), match.end()) for match in pattern.finditer(text)]
    if len(positions) != 2:
        raise FrameError(
            f"{rel} has {len(positions)} {marker} markers; expected a start and end marker"
        )
    (_, first_end), (second_start, _) = positions
    return text[:first_end] + "\n" + block + "\n" + text[second_start:]


def render_marker_files(root: Path, payload: dict[str, Any]) -> dict[Path, str]:
    """Return the expected text for every Markdown file with live-frame markers."""
    frames = payload["frames"]
    rendered: dict[Path, str] = {}
    for path in _marker_files(root):
        rel = _relative(path, root)
        try:
            original = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise FrameError(f"cannot read {path}: {exc}") from exc
        ids = _declared_markers(original, rel)
        text = original
        for frame_id in sorted(set(ids)):
            if frame_id not in frames:
                raise FrameError(f"{rel} references unknown frame {frame_id!r}")
            block = render_markdown_block(frames[frame_id], path, root)
            text = _replace_marker_block(text, rel, frame_id, block)
        rendered[path] = text
    return rendered


def _check_file(path: Path, expected: str, *, json_output: bool = False) -> bool:
    if not path.is_file():
        print(f"{path} is missing; run scripts/live_frame.py", file=sys.stderr)
        return False
    try:
        actual = path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"error: cannot read {path}: {exc}", file=sys.stderr)
        return False
    if json_output:
        try:
            validate_payload(json.loads(actual))
        except ValueError as exc:
            print(f"{path} is not a valid frame: {exc}", file=sys.stderr)
            return False
    if actual != expected:
        print(f"{path} is stale; run scripts/live_frame.py", file=sys.stderr)
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail if a committed frame copy, badge, or marker block is missing, invalid, or stale",
    )
    parser.add_argument("--quiet", action="store_true", help="hide success messages")
    args = parser.parse_args(argv)

    try:
        payload = build_payload(ROOT)
        expected = serialize(payload)
        badge = render_badge_svg(payload)
        markers = render_marker_files(ROOT, payload)
    except FrameError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    outputs = output_paths(ROOT)
    badge_path = badge_output_path(ROOT)
    targets = [(output, expected, True) for output in outputs]
    targets.append((badge_path, badge, False))
    targets += [(path, text, False) for path, text in markers.items()]

    if args.check:
        for path, expected_text, json_output in targets:
            if not _check_file(path, expected_text, json_output=json_output):
                return 1
        if not args.quiet:
            print(
                f"{outputs[0]}, {outputs[1]}, {badge_path}, and {len(markers)} marker file(s) "
                f"match the receipts ({len(payload['frames'])} frames)"
            )
        return 0

    wrote: list[Path] = []
    for path, expected_text, _ in targets:
        try:
            actual_text = path.read_text(encoding="utf-8") if path.is_file() else None
        except OSError:
            actual_text = None
        if actual_text == expected_text:
            continue
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(expected_text, encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot write {path}: {exc}", file=sys.stderr)
            return 1
        wrote.append(path)

    if not args.quiet:
        frames = payload["frames"]
        rows = sum(len(frame["rows"]) for frame in frames.values())
        summary = f"{len(frames)} frames, {rows} rows"
        if wrote:
            print(f"wrote {', '.join(str(path) for path in wrote)} ({summary})")
        else:
            print(
                f"{outputs[0]}, {outputs[1]}, {badge_path}, and {len(markers)} marker file(s) "
                f"are current ({summary})"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
