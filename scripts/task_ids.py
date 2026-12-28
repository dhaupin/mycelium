#!/usr/bin/env python3
"""Allocate and check Mycelium task keys.

A new task key is ``T<number>-<LANE>-<nonce>``. The numeric part is a shared
ordering hint; the lane suffix is part of the key; the nonce is five Crockford
Base32 characters generated at allocation. Legacy T1-T254 keys without a nonce
stay valid. The main thread allocates a key before a branch starts:

    python scripts/task_ids.py next --lane SQL

The scan covers ``labs/TASKS.md``, ``labs/reports/``, ``labs/data/``, and open
pull request titles, bodies, and changed files. A GitHub scan is required by
default so draft PRs cannot hide a claimed ID. Pass ``--offline`` only when
GitHub auth is unavailable.

``check`` validates the local tree and exits 1 on duplicate canonical keys,
missing lane or nonce suffixes for recent IDs, duplicate base keys, or
artifacts without a TASKS mention. ``check --github`` also validates open PR
declarations.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASK_ID = re.compile(r"\bT(\d{3})\b")
NONCE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
NONCE_LENGTH = 5
NONCE_PATTERN = r"[0-9A-HJKMNP-TV-Z]{5}"
TASK_KEY = re.compile(
    rf"\bT(\d{{3}})-([A-Za-z][A-Za-z0-9]*)(?:-({NONCE_PATTERN}))?\b",
    re.IGNORECASE,
)
TASK_ROW = re.compile(
    rf"^\|\s*T(\d{{3}})(?:\s*[-\u2013]\s*([A-Za-z][A-Za-z0-9]*))?"
    rf"(?:-({NONCE_PATTERN}))?\s*\|",
    re.IGNORECASE,
)
NONCE_SUFFIX = re.compile(rf"-{NONCE_PATTERN}$", re.IGNORECASE)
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
NONCE_REQUIRED_FROM = 255


def _new_nonce() -> str:
    return "".join(secrets.choice(NONCE_ALPHABET) for _ in range(NONCE_LENGTH))


def _base_key(key: str) -> str:
    if key.count("-") < 2 or not NONCE_SUFFIX.search(key):
        return key
    return key.rsplit("-", 1)[0]


@dataclass(frozen=True)
class TaskRow:
    number: int
    lane: str | None
    line: int
    nonce: str | None = None

    @property
    def base_key(self) -> str | None:
        if self.lane is None:
            return None
        return f"T{self.number:03d}-{self.lane}"

    @property
    def key(self) -> str | None:
        base = self.base_key
        if base is None:
            return None
        return base if self.nonce is None else f"{base}-{self.nonce}"


@dataclass
class LocalState:
    ids: set[int] = field(default_factory=set)
    rows: list[TaskRow] = field(default_factory=list)
    artifacts: dict[int, list[str]] = field(default_factory=dict)
    tasks_text: str = ""
    keys: set[str] = field(default_factory=set)


@dataclass
class GitHubScan:
    prs: list[dict] = field(default_factory=list)
    ids: set[int] = field(default_factory=set)
    keys: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def canonical_lane(value: str | None) -> str | None:
    if value is None:
        return None
    # The key grammar is T###-LANE[-nonce] with an alphanumeric lane, so
    # separators such as "_" and "-" fold into the lane token. Keeping a
    # hyphen here would produce a key that TASK_KEY, TASK_ROW, and
    # pr_contract.TASK_KEY cannot parse.
    token = re.sub(r"[^a-z0-9]", "", value.strip().lower())
    if not token:
        return None
    return LANE_ALIASES.get(token, token.upper())


def parse_task_rows(text: str) -> list[TaskRow]:
    rows: list[TaskRow] = []
    for line_number, line in enumerate(text.splitlines(), 1):
        match = TASK_ROW.match(line)
        if match:
            nonce = match.group(3)
            rows.append(
                TaskRow(
                    number=int(match.group(1)),
                    lane=canonical_lane(match.group(2)),
                    line=line_number,
                    nonce=nonce.upper() if nonce else None,
                )
            )
    return rows


def _collect_artifact(state: LocalState, path: Path, number: int) -> None:
    state.ids.add(number)
    state.artifacts.setdefault(number, []).append(path.as_posix())


def collect_local(
    root: Path = ROOT,
    artifact_dirs: tuple[str, ...] = ARTIFACT_DIRS,
    tasks_path: Path | None = None,
) -> LocalState:
    tasks_path = tasks_path or (root / "labs/TASKS.md")
    text = tasks_path.read_text(encoding="utf-8") if tasks_path.exists() else ""
    state = LocalState(tasks_text=text, rows=parse_task_rows(text))
    state.ids.update(int(value) for value in TASK_ID.findall(text))
    state.keys.update(row.key for row in state.rows if row.key)

    for relative in artifact_dirs:
        directory = root / relative
        if not directory.exists():
            continue
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            match = REPORT_ID.match(path.name) or DATA_ID.search(path.name)
            if match:
                _collect_artifact(
                    state, path.relative_to(root), int(match.group(1))
                )
    return state


def collect_github(
    root: Path = ROOT, artifact_dirs: tuple[str, ...] = ARTIFACT_DIRS
) -> GitHubScan:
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
        for task_number, lane, nonce in TASK_KEY.findall(text):
            base = f"T{int(task_number):03d}-{canonical_lane(lane)}"
            key = f"{base}-{nonce.upper()}" if nonce else base
            scan.keys[key] = number
        for path in pr.get("files") or []:
            raw_path = path.get("path") or ""
            if not any(raw_path.startswith(prefix) for prefix in artifact_dirs):
                continue
            name = Path(raw_path).name
            match = REPORT_ID.match(name) or DATA_ID.search(name)
            if match:
                scan.ids.add(int(match.group(1)))
    return scan


def next_key(state: LocalState, lane: str, nonce_factory=None) -> str:
    canonical = canonical_lane(lane)
    if canonical is None:
        raise ValueError("lane must not be empty")
    existing = set(state.keys)
    existing.update(row.key for row in state.rows if row.key)
    existing_bases = {_base_key(key) for key in existing}
    number = max(state.ids, default=0) + 1
    while True:
        base = f"T{number:03d}-{canonical}"
        if base not in existing_bases:
            break
        number += 1
    factory = nonce_factory or _new_nonce
    for _ in range(100):
        nonce = factory().upper()
        if len(nonce) != NONCE_LENGTH or any(
            char not in NONCE_ALPHABET for char in nonce
        ):
            raise ValueError(
                f"nonce must be {NONCE_LENGTH} Crockford Base32 characters"
            )
        key = f"{base}-{nonce}"
        if key not in existing:
            return key
    raise RuntimeError("could not allocate a unique nonce")


def check_local(
    state: LocalState,
    lane_required_from: int = LANE_REQUIRED_FROM,
    nonce_required_from: int = NONCE_REQUIRED_FROM,
) -> list[str]:
    errors: list[str] = []
    seen: dict[str, int] = {}
    bases: dict[str, list[tuple[str, int]]] = {}
    for row in state.rows:
        if row.key is None:
            if row.number >= lane_required_from:
                errors.append(
                    f"T{row.number:03d} at line {row.line} lacks a lane suffix"
                )
            continue
        if row.number >= nonce_required_from and row.nonce is None:
            errors.append(
                f"{row.base_key} at line {row.line} lacks a nonce suffix"
            )
        if row.key in seen:
            errors.append(
                f"duplicate task key {row.key} at lines "
                f"{seen[row.key]} and {row.line}"
            )
        else:
            seen[row.key] = row.line
        if row.base_key is not None:
            bases.setdefault(row.base_key, []).append((row.key, row.line))

    for base, entries in sorted(bases.items()):
        if len({key for key, _ in entries}) > 1:
            lines = ", ".join(str(line) for _, line in entries)
            errors.append(
                f"duplicate task base {base} at lines {lines}; renumber one task"
            )

    mentioned = {int(value) for value in TASK_ID.findall(state.tasks_text)}
    for number, paths in sorted(state.artifacts.items()):
        if number not in mentioned:
            errors.append(
                f"T{number:03d} has artifacts but no TASKS.md mention: "
                f"{', '.join(paths)}"
            )
    return errors


def check_github(
    state: LocalState,
    scan: GitHubScan,
    nonce_required_from: int = NONCE_REQUIRED_FROM,
    artifact_dirs: tuple[str, ...] = ARTIFACT_DIRS,
) -> list[str]:
    errors: list[str] = []
    local_keys = {row.key for row in state.rows if row.key}
    local_bases = {row.base_key for row in state.rows if row.base_key}
    seen: dict[str, int] = {}
    for pr in scan.prs:
        number = int(pr["number"])
        title = pr.get("title") or ""
        body = pr.get("body") or ""
        text = f"{title}\n{body}"
        declared: dict[str, str] = {}
        for task_number, lane, nonce in TASK_KEY.findall(text):
            nonce = nonce or None
            base = f"T{int(task_number):03d}-{canonical_lane(lane)}"
            if int(task_number) >= nonce_required_from and nonce is None:
                errors.append(
                    f"PR #{number} declares {base} without a nonce suffix"
                )
                continue
            key = f"{base}-{nonce.upper()}" if nonce else base
            declared[key] = base
        if not declared:
            errors.append(
                f"PR #{number} title/body has no canonical T###-LANE key"
            )
        for key, base in sorted(declared.items()):
            if key in local_keys:
                errors.append(
                    f"PR #{number} declares {key}, already used in TASKS.md"
                )
            elif base in local_bases:
                errors.append(
                    f"PR #{number} declares {base}, whose base is already used "
                    "in TASKS.md; renumber one task"
                )
            if key in seen and seen[key] != number:
                errors.append(
                    f"PR #{number} and PR #{seen[key]} both declare {key}"
                )
            seen[key] = number

        declared_ids = {int(value) for value in TASK_ID.findall(text)}
        artifact_ids = set()
        for path in pr.get("files") or []:
            raw_path = path.get("path") or ""
            if not any(raw_path.startswith(prefix) for prefix in artifact_dirs):
                continue
            name = Path(raw_path).name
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
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument(
        "--tasks",
        type=Path,
        default=None,
        help="task log path, relative to --root or absolute",
    )
    parser.add_argument(
        "--artifact-dir",
        action="append",
        default=None,
        help="artifact directory relative to --root; repeatable",
    )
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
        "--nonce-required-from", type=int, default=NONCE_REQUIRED_FROM
    )
    check_parser.add_argument(
        "--github",
        action="store_true",
        help="also validate open pull request declarations",
    )

    subparsers.add_parser("used", help="print the highest used number")

    args = parser.parse_args(argv)
    artifact_dirs = tuple(args.artifact_dir) if args.artifact_dir else ARTIFACT_DIRS
    tasks_path = args.tasks
    if tasks_path is not None and not tasks_path.is_absolute():
        tasks_path = args.root / tasks_path
    state = collect_local(args.root, artifact_dirs, tasks_path)

    if args.command == "next":
        warnings: list[str] = []
        if not args.offline:
            try:
                scan = collect_github(args.root, artifact_dirs)
                state.ids.update(scan.ids)
                state.keys.update(scan.keys)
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
            base_key, nonce = key.rsplit("-", 1)
            print(
                json.dumps(
                    {
                        "task_key": key,
                        "base_key": base_key,
                        "nonce": nonce,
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

    errors = check_local(
        state, args.lane_required_from, args.nonce_required_from
    )
    if args.github:
        try:
            scan = collect_github(args.root, artifact_dirs)
        except RuntimeError as exc:
            errors.append(f"GitHub scan failed: {exc}")
        else:
            errors.extend(
                check_github(
                    state,
                    scan,
                    args.nonce_required_from,
                    artifact_dirs,
                )
            )
            _print_warnings(scan.warnings)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    summary = f"max T{max(state.ids):03d}" if state.ids else "no keys yet"
    print(f"task keys ok ({len(state.rows)} rows, {summary})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
