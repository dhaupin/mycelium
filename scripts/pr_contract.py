#!/usr/bin/env python3
"""Check the pull-request contract without running pull-request code as data.

A pull request must declare either:

* a canonical task key with a nonce: ``T###-LANE-<nonce>``, or
* the external-proposal marker: ``Task ID: none (external proposal)``.

With ``--check-fresh-base`` the script also verifies that the base commit is an
ancestor of the head commit, so a stale branch must rebase before CI runs.

The GitHub event file is read as JSON data only. Git checks use argument lists,
never a shell.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SCHEMA = "mycelium-pr-contract@1"
TASK_KEY = re.compile(
    r"\bT(\d{3})-([A-Za-z][A-Za-z0-9]*)-([0-9A-HJKMNP-TV-Z]{5})\b",
    re.IGNORECASE,
)
TASK_KEY_LOOSE = re.compile(
    r"\bT(\d{3})-([A-Za-z][A-Za-z0-9]*)(?:-([A-Za-z0-9]{1,12}))?\b",
    re.IGNORECASE,
)
# A title such as "post-PR #243 follow-ups (T375-T382)" names a span of keys,
# not a key. Strip spans before the loose match so the diagnostic points at the
# missing declaration instead of calling the span malformed.
TASK_KEY_RANGE = re.compile(
    r"\bT\d{1,4}\s*[-\u2013]\s*T\d{1,4}\b",
    re.IGNORECASE,
)
EXTERNAL_MARKER = re.compile(
    r"Task\s+ID\s*:\s*none\s*\(\s*external\s+proposal\s*\)",
    re.IGNORECASE,
)
MAX_EVENT_BYTES = 4 * 1024 * 1024


def parse_event(path: Path) -> dict[str, Any]:
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise ValueError(f"cannot read event file: {error}") from error
    if len(raw) > MAX_EVENT_BYTES:
        raise ValueError(f"event file exceeds {MAX_EVENT_BYTES} bytes")
    try:
        event = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"event file is not valid JSON: {error}") from error
    if not isinstance(event, dict):
        raise ValueError("event file must contain a JSON object")
    pull = event.get("pull_request")
    if not isinstance(pull, dict):
        raise ValueError("event file has no pull_request object")
    title = pull.get("title")
    body = pull.get("body")
    if title is not None and not isinstance(title, str):
        raise ValueError("pull_request.title must be a string")
    if body is not None and not isinstance(body, str):
        raise ValueError("pull_request.body must be a string")
    base = pull.get("base") if isinstance(pull.get("base"), dict) else {}
    head = pull.get("head") if isinstance(pull.get("head"), dict) else {}
    return {
        "title": title or "",
        "body": body or "",
        "number": pull.get("number"),
        "draft": bool(pull.get("draft")),
        "base_sha": base.get("sha") if isinstance(base.get("sha"), str) else None,
        "head_sha": head.get("sha") if isinstance(head.get("sha"), str) else None,
        "base_ref": base.get("ref") if isinstance(base.get("ref"), str) else None,
        "head_ref": head.get("ref") if isinstance(head.get("ref"), str) else None,
    }


def check_task_declaration(title: str, body: str) -> dict[str, Any]:
    text = f"{title}\n{body}"
    external = bool(EXTERNAL_MARKER.search(text))
    keys: list[str] = []
    for number, lane, nonce in TASK_KEY.findall(text):
        key = f"T{int(number):03d}-{lane.upper()}-{nonce.upper()}"
        if key not in keys:
            keys.append(key)
    errors: list[str] = []
    if not keys and not external:
        loose = TASK_KEY_LOOSE.findall(TASK_KEY_RANGE.sub(" ", text))
        if loose:
            errors.append(
                "task key is malformed: a new key needs T###-LANE-<5-char Crockford nonce> "
                "or the body needs 'Task ID: none (external proposal)'"
            )
        else:
            errors.append(
                "PR title or body needs a canonical task key T###-LANE-<nonce> "
                "or 'Task ID: none (external proposal)'"
            )
    return {
        "external": external,
        "task_keys": keys,
        "errors": errors,
    }


def _git(repo_root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )


def _resolve(repo_root: Path, ref: str) -> str | None:
    completed = _git(repo_root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if completed.returncode != 0:
        return None
    value = completed.stdout.strip()
    return value or None


def check_fresh_base(
    repo_root: Path,
    *,
    base_sha: str | None = None,
    head_sha: str | None = None,
    base_ref: str | None = None,
    head_ref: str | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    if not (repo_root / ".git").exists():
        resolved = _git(repo_root, "rev-parse", "--git-dir")
        if resolved.returncode != 0:
            return {
                "checked": True,
                "fresh": False,
                "base_sha": None,
                "head_sha": None,
                "errors": [f"not a git repository: {repo_root}"],
                "warnings": [],
            }
    base = base_ref or base_sha
    head = head_ref or head_sha
    if not base:
        errors.append("fresh-base check needs --base-ref or base.sha from the event")
    if not head:
        errors.append("fresh-base check needs --head-ref or head.sha from the event")
    if errors:
        return {
            "checked": True,
            "fresh": False,
            "base_sha": None,
            "head_sha": None,
            "errors": errors,
            "warnings": warnings,
        }
    base_resolved = _resolve(repo_root, base)
    head_resolved = _resolve(repo_root, head)
    if base_resolved is None:
        errors.append(f"cannot resolve base ref: {base}")
    if head_resolved is None:
        errors.append(f"cannot resolve head ref: {head}")
    if errors:
        return {
            "checked": True,
            "fresh": False,
            "base_sha": base_resolved,
            "head_sha": head_resolved,
            "errors": errors,
            "warnings": warnings,
        }
    completed = _git(
        repo_root, "merge-base", "--is-ancestor", base_resolved, head_resolved
    )
    if completed.returncode == 0:
        fresh = True
    elif completed.returncode == 1:
        fresh = False
        errors.append(
            f"branch is stale: base {base_resolved[:12]} is not an ancestor of head "
            f"{head_resolved[:12]}; rebase onto the base branch and push again"
        )
    else:
        fresh = False
        detail = completed.stderr.strip() or f"git exited {completed.returncode}"
        errors.append(f"cannot compare base and head: {detail}")
    return {
        "checked": True,
        "fresh": fresh,
        "base_sha": base_resolved,
        "head_sha": head_resolved,
        "errors": errors,
        "warnings": warnings,
    }


def check(
    *,
    title: str,
    body: str,
    repo_root: Path,
    fresh_base: bool = False,
    base_sha: str | None = None,
    head_sha: str | None = None,
    base_ref: str | None = None,
    head_ref: str | None = None,
    number: int | None = None,
) -> dict[str, Any]:
    declaration = check_task_declaration(title, body)
    errors = list(declaration["errors"])
    freshness: dict[str, Any] | None = None
    if fresh_base:
        freshness = check_fresh_base(
            repo_root,
            base_sha=base_sha,
            head_sha=head_sha,
            base_ref=base_ref,
            head_ref=head_ref,
        )
        errors.extend(freshness["errors"])
    return {
        "schema": SCHEMA,
        "ok": not errors,
        "number": number,
        "external": declaration["external"],
        "task_keys": declaration["task_keys"],
        "fresh_base": freshness,
        "errors": errors,
        "warnings": (freshness["warnings"] if freshness else []),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--event-file", type=Path, default=None)
    parser.add_argument("--title", default=None)
    parser.add_argument("--body-file", type=Path, default=None)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--check-fresh-base", action="store_true")
    parser.add_argument("--base-sha", default=None)
    parser.add_argument("--head-sha", default=None)
    parser.add_argument("--base-ref", default=None)
    parser.add_argument("--head-ref", default=None)
    parser.add_argument("--json", action="store_true", help="emit JSON receipt")
    args = parser.parse_args(argv)

    title = args.title
    body = ""
    number = None
    base_sha = args.base_sha
    head_sha = args.head_sha
    base_ref = args.base_ref
    head_ref = args.head_ref
    try:
        if args.event_file is not None:
            event = parse_event(args.event_file)
            if title is None:
                title = event["title"]
            body = event["body"]
            number = event["number"] if isinstance(event["number"], int) else None
            if base_sha is None and base_ref is None:
                base_sha = event["base_sha"]
            if head_sha is None and head_ref is None:
                head_sha = event["head_sha"]
        if args.body_file is not None:
            body = args.body_file.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError) as error:
        print(f"pr contract: {error}", file=sys.stderr)
        return 2
    if title is None:
        print("pr contract: --event-file or --title is required", file=sys.stderr)
        return 2
    result = check(
        title=title,
        body=body,
        repo_root=args.repo_root.resolve(),
        fresh_base=args.check_fresh_base,
        base_sha=base_sha,
        head_sha=head_sha,
        base_ref=base_ref,
        head_ref=head_ref,
        number=number,
    )
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        if result["ok"]:
            parts = []
            if result["task_keys"]:
                parts.append("task key: " + ", ".join(result["task_keys"]))
            if result["external"]:
                parts.append("external proposal")
            if result["fresh_base"] and result["fresh_base"]["fresh"]:
                parts.append("base is fresh")
            print("pr contract: ok" + (f" ({'; '.join(parts)})" if parts else ""))
        else:
            print("pr contract: FAIL")
            for error in result["errors"]:
                print(f"  - {error}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
