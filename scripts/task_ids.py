#!/usr/bin/env python3
"""Allocate and check Mycelium task keys.

A task key is ``T<number>-<LANE>``. The numeric part is a shared sequence; the
lane suffix is part of the key. The main thread allocates a key before a branch
starts:

    python scripts/task_ids.py next --lane SQL

The scan covers ``labs/TASKS.md``, ``labs/reports/``, ``labs/data/``, and open
pull request titles, bodies, and changed files. A GitHub scan is required by
default so draft PRs cannot hide a claimed ID. Pass ``--offline`` only when
GitHub auth is unavailable.

``check`` validates the local tree and exits 1 on duplicate canonical keys,
missing lane suffixes for recent IDs, or artifacts without a TASKS mention.
``check --github`` also validates open PR declarations.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASK_ID = re.compile(r"\bT(\d{3})\b")
TASK_KEY = re.compile(r"\bT(\d{3})-([A-Za-z][A-Za-z0-9]*)")
TASK_ROW = re.compile(
    r"^\|\s*T(\d{3})(?:\s*[-\u2013]\s*([A-Za-z][A-Za-z0-9_-]*))?\s*\|"
)
REPORT_ID = re.compile(r"^T(\d{3})")
DATA_ID = re.compile(r"(?:^|[_-])t(\d{3})(?:[_.-]|$)", re.IGNORECASE)
ARTIFACT_DIRS = ("labs/reports/", "labs/data/")
LANE_ALIASES = {
    "sql": "SQL",
    "perf": "PERF",
    "performance": "PERF",
    "rel": "REL",
    "reliability": "REL",
    "site": "SITE",
    "routing": "ROUTING",
    "web": "WEB",
    "core": "CORE",
    "ops": "OPS",
    "docs": "DOCS",
}
LANE_REQUIRED_FROM = 249


@dataclass(frozen=True)
class TaskRow:
    number: int
    lane: str | None
    line: int

    @property
    def key(self) -> str | None:
        if self.lane is None:
            return None
        return f"T{self.number:03d}-{self.lane}"


@dataclass
class LocalState:
    ids: set[int] = field(default_factory=set)
    rows: list[TaskRow] = field(default_factory=list)
    artifacts: dict[int, list[str]] = field(default_factory=dict)
    tasks_text: str = ""


@dataclass
class GitHubScan:
    prs: list[dict] = field(default_factory=list)
    ids: set[int] = field(default_factory=set)
    keys: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def canonical_lane(value: str | None) -> str | None:
    if value is None:
        return None
    token = value.strip().lower().replace("_", "-")
    token = re.sub(r"[^a-z0-9-]", "", token)
    if not token:
        return None
    return LANE_ALIASES.get(token, token.upper())


def parse_task_rows(text: str) -> list[TaskRow]:
    rows: list[TaskRow] = []
    for line_number, line in enumerate(text.splitlines(), 1):
        match = TASK_ROW.match(line)
        if match:
            rows.append(
                TaskRow(
                    number=int(match.group(1)),
                    lane=canonical_lane(match.group(2)),
                    line=line_number,
                )
            )
    return rows


def _collect_artifact(state: LocalState, path: Path, number: int) -> None:
    state.ids.add(number)
    state.artifacts.setdefault(number, []).append(path.as_posix())


def collect_local(root: Path = ROOT) -> LocalState:
    tasks_path = root / "labs/TASKS.md"
    text = tasks_path.read_text(encoding="utf-8") if tasks_path.exists() else ""
    state = LocalState(tasks_text=text, rows=parse_task_rows(text))
    state.ids.update(int(value) for value in TASK_ID.findall(text))

    reports = root / "labs/reports"
    if reports.exists():
        for path in sorted(reports.glob("T[0-9][0-9][0-9]*")):
            if path.is_file():
                match = REPORT_ID.match(path.name)
                if match:
                    _collect_artifact(
                        state, path.relative_to(root), int(match.group(1))
                    )

    data = root / "labs/data"
    if data.exists():
        for path in sorted(data.rglob("*")):
            if not path.is_file():
                continue
            match = DATA_ID.search(path.name)
            if match:
                _collect_artifact(
                    state, path.relative_to(root), int(match.group(1))
                )
    return state


def collect_github(root: Path = ROOT) -> GitHubScan:
    scan = GitHubScan()
    if not shutil.which("gh"):
        raise RuntimeError("gh is not installed")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GH_TOKEN or GITHUB_TOKEN is not set")
    env = dict(os.environ, GH_TOKEN=token)
    try:
        output = subprocess.check_output(
            [
                "gh",
                "pr",
                "list",
                "--state",
                "open",
                "--limit",
                "100",
                "--json",
                "number,title,body,files",
            ],
            cwd=root,
            text=True,
            env=env,
            stderr=subprocess.PIPE,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        raise RuntimeError(detail.strip()) from exc

    scan.prs = json.loads(output)
    for pr in scan.prs:
        number = int(pr["number"])
        title = pr.get("title") or ""
        body = pr.get("body") or ""
        text = f"{title}\n{body}"
        scan.ids.update(int(value) for value in TASK_ID.findall(text))
        for task_number, lane in TASK_KEY.findall(text):
            key = f"T{int(task_number):03d}-{canonical_lane(lane)}"
            scan.keys[key] = number
        for path in pr.get("files") or []:
            name = Path(path.get("path") or "").name
            match = REPORT_ID.match(name) or DATA_ID.search(name)
            if match:
                scan.ids.add(int(match.group(1)))
    return scan


def next_key(state: LocalState, lane: str) -> str:
    canonical = canonical_lane(lane)
    if canonical is None:
        raise ValueError("lane must not be empty")
    number = max(state.ids, default=0) + 1
    existing = {row.key for row in state.rows if row.key}
    while f"T{number:03d}-{canonical}" in existing:
        number += 1
    return f"T{number:03d}-{canonical}"


def check_local(
    state: LocalState, lane_required_from: int = LANE_REQUIRED_FROM
) -> list[str]:
    errors: list[str] = []
    seen: dict[str, int] = {}
    for row in state.rows:
        if row.key is None:
            if row.number >= lane_required_from:
                errors.append(
                    f"T{row.number:03d} at line {row.line} lacks a lane suffix"
                )
            continue
        if row.key in seen:
            errors.append(
                f"duplicate task key {row.key} at lines "
                f"{seen[row.key]} and {row.line}"
            )
        else:
            seen[row.key] = row.line

    mentioned = {int(value) for value in TASK_ID.findall(state.tasks_text)}
    for number, paths in sorted(state.artifacts.items()):
        if number not in mentioned:
            errors.append(
                f"T{number:03d} has artifacts but no TASKS.md mention: "
                f"{', '.join(paths)}"
            )
    return errors


def check_github(state: LocalState, scan: GitHubScan) -> list[str]:
    errors: list[str] = []
    local_keys = {row.key for row in state.rows if row.key}
    seen: dict[str, int] = {}
    for pr in scan.prs:
        number = int(pr["number"])
        title = pr.get("title") or ""
        body = pr.get("body") or ""
        text = f"{title}\n{body}"
        declared = {
            f"T{int(task_number):03d}-{canonical_lane(lane)}"
            for task_number, lane in TASK_KEY.findall(text)
        }
        if not declared:
            errors.append(
                f"PR #{number} title/body has no canonical T###-LANE key"
            )
        for key in sorted(declared):
            if key in local_keys:
                errors.append(
                    f"PR #{number} declares {key}, already used in TASKS.md"
                )
            if key in seen and seen[key] != number:
                errors.append(
                    f"PR #{number} and PR #{seen[key]} both declare {key}"
                )
            seen[key] = number

        declared_ids = {int(value) for value in TASK_ID.findall(text)}
        artifact_ids = set()
        for path in pr.get("files") or []:
            name = Path(path.get("path") or "").name
            if not any(
                (path.get("path") or "").startswith(prefix)
                for prefix in ARTIFACT_DIRS
            ):
                continue
            match = REPORT_ID.match(name) or DATA_ID.search(name)
            if match:
                artifact_ids.add(int(match.group(1)))
        for artifact_id in sorted(artifact_ids - declared_ids):
            errors.append(
                f"PR #{number} adds a T{artifact_id:03d} artifact but does "
                "not declare that ID in its title or body"
            )
    return errors


def _print_warnings(warnings: list[str]) -> None:
    for warning in warnings:
        print(f"WARNING: {warning}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    next_parser = subparsers.add_parser("next", help="print the next free key")
    next_parser.add_argument("--lane", required=True)
    next_parser.add_argument("--offline", action="store_true")
    next_parser.add_argument("--json", action="store_true")

    check_parser = subparsers.add_parser("check", help="validate task keys")
    check_parser.add_argument(
        "--lane-required-from", type=int, default=LANE_REQUIRED_FROM
    )
    check_parser.add_argument(
        "--github",
        action="store_true",
        help="also validate open pull request declarations",
    )

    subparsers.add_parser("used", help="print the highest used number")

    args = parser.parse_args(argv)
    state = collect_local()

    if args.command == "next":
        warnings: list[str] = []
        if not args.offline:
            try:
                scan = collect_github()
                state.ids.update(scan.ids)
                warnings.extend(scan.warnings)
            except RuntimeError as exc:
                print(
                    "ERROR: GitHub scan failed; rerun with --offline to "
                    f"allocate from local files only: {exc}",
                    file=sys.stderr,
                )
                return 2
        key = next_key(state, args.lane)
        _print_warnings(warnings)
        if args.json:
            print(
                json.dumps(
                    {
                        "task_key": key,
                        "used_max": max(state.ids, default=0),
                        "lane": canonical_lane(args.lane),
                    },
                    sort_keys=True,
                )
            )
        else:
            print(key)
        return 0

    if args.command == "used":
        print(f"T{max(state.ids, default=0):03d}")
        return 0

    errors = check_local(state, args.lane_required_from)
    if args.github:
        try:
            scan = collect_github()
        except RuntimeError as exc:
            errors.append(f"GitHub scan failed: {exc}")
        else:
            errors.extend(check_github(state, scan))
            _print_warnings(scan.warnings)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"task keys ok ({len(state.rows)} rows, max T{max(state.ids):03d})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
