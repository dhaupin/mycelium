#!/usr/bin/env python3
"""Generate the live-stats frame from committed lane receipts.

The first frame compares the default stable lane with the measured frontier
from ``labs/data/lane_default.json`` and ``labs/data/lane_real_report.json``.
The frame carries source paths and source hashes. ``--check`` fails if the
committed JSON is missing, invalid, stale, or was not regenerated after a
receipt edit.

Usage:
  python scripts/live_frame.py          # build the JSON copies and Markdown blocks
  python scripts/live_frame.py --check  # fail if a committed output drifted
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-live-frame@1"
DEFAULT_SCHEMA = "mycelium-lane-default@1"
DEFAULT = ROOT / "labs" / "data" / "lane_default.json"
REPORT = ROOT / "labs" / "data" / "lane_real_report.json"


def output_paths(root: Path = ROOT) -> tuple[Path, Path]:
    """Return the canonical web frame and its Jekyll docs copy."""
    return (
        root / "web" / "public" / "data" / "live-frame.json",
        root / "docs" / "_data" / "live_frame.json",
    )

ALLOWED_STATUSES = ("stable", "frontier", "frontrunner", "deprecated")
COLUMNS = ["lane", "status", "bytes", "recall@10"]
HEADER = "Lane frontier"
MARKER_RE = re.compile(r"<!-- live-frame:([a-z0-9-]+) -->")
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


class FrameError(ValueError):
    """Raised when a receipt or a generated frame breaks the contract."""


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
    return float(value)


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


def _format_bytes(value: float) -> str:
    return f"{value:g} B"


def _format_recall(value: float) -> str:
    return f"{value * 100:.1f}%"


def build_payload(root: Path = ROOT) -> dict[str, Any]:
    """Build the frame document from receipts under ``root``."""
    default_path = root / "labs" / "data" / "lane_default.json"
    report_path = root / "labs" / "data" / "lane_real_report.json"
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
                "source": _relative(report_path, root),
                "scope": scope,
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

    payload = {
        "schema": SCHEMA,
        "generated_from": [
            _relative(default_path, root),
            _relative(report_path, root),
        ],
        "frames": {
            "lanes": {
                "title": HEADER,
                "scope": scope,
                "columns": list(COLUMNS),
                "rows": rows,
                "sources": [
                    {
                        "label": "default",
                        "path": _relative(default_path, root),
                        "sha256": _sha256(default_path),
                    },
                    {
                        "label": "receipt",
                        "path": _relative(report_path, root),
                        "sha256": _sha256(report_path),
                    },
                ],
            }
        },
    }
    validate_payload(payload)
    return payload


def validate_payload(payload: Any) -> None:
    """Validate a frame document, including every status and provenance row."""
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
            status = _frame_status(row.get("status"), row_label)
            scope = _text(row.get("scope"), f"{row_label}.scope")
            source = _text(row.get("source"), f"{row_label}.source")
            if source not in source_paths:
                raise FrameError(f"{row_label}.source {source!r} is not a declared frame source")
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
            if "status" in columns and cells[columns.index("status")] != status:
                raise FrameError(f"{row_label}.cells status disagrees with row.status")
            if scope != frame["scope"]:
                raise FrameError(f"{row_label}.scope disagrees with {label}.scope")


def serialize(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def _markdown_cell(value: str) -> str:
    return value.replace("|", "\\|")


def _relative_href(target: Path, destination: Path) -> str:
    return Path(os.path.relpath(destination, target.parent)).as_posix()


def render_markdown_block(frame: dict[str, Any], target: Path, root: Path) -> str:
    """Render one frame as a Markdown table with links relative to ``target``."""
    columns = frame["columns"]
    lines = [
        f"**{frame['title']}** · scope {frame['scope']} · `stable` is the default lane; "
        "`frontier` rows are measured candidates.",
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
        help="fail if a committed frame copy is missing, invalid, or stale",
    )
    parser.add_argument("--quiet", action="store_true", help="hide success messages")
    args = parser.parse_args(argv)

    try:
        payload = build_payload(ROOT)
        expected = serialize(payload)
        markers = render_marker_files(ROOT, payload)
    except FrameError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    outputs = output_paths(ROOT)
    targets = [(output, expected, True) for output in outputs]
    targets += [(path, text, False) for path, text in markers.items()]

    if args.check:
        for path, expected_text, json_output in targets:
            if not _check_file(path, expected_text, json_output=json_output):
                return 1
        if not args.quiet:
            print(
                f"{outputs[0]}, {outputs[1]}, and {len(markers)} marker file(s) "
                "match the lane receipts"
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
        lanes = payload["frames"].get("lanes", {})
        summary = f"{len(payload['frames'])} frame, {len(lanes.get('rows', []))} rows"
        if wrote:
            print(f"wrote {', '.join(str(path) for path in wrote)} ({summary})")
        else:
            print(
                f"{outputs[0]}, {outputs[1]}, and {len(markers)} marker file(s) are current"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
