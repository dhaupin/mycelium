#!/usr/bin/env python3
"""Extract a dated release section from CHANGELOG.md.

The tag lane refuses to create an empty or unreleased GitHub Release body. This
local helper applies the same rule: a version must have a dated
``## [version] - YYYY-MM-DD`` heading and at least one non-blank line before the
next release heading.

Usage:
  python scripts/release_notes.py --version <version>
  python scripts/release_notes.py --version <version> --changelog CHANGELOG.md
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
HEADING = re.compile(r"^## \[([^\]]+)\](?: - (\d{4}-\d{2}-\d{2}))?\s*$")


def extract_notes(text: str, version: str) -> str:
    """Return the markdown body for *version*, or raise ValueError."""
    if not version or version.lower() == "unreleased":
        raise ValueError("release notes require a dated version, not Unreleased")

    lines = text.splitlines()
    start = date = None
    for index, line in enumerate(lines):
        match = HEADING.match(line)
        if match is None:
            continue
        if start is not None:
            break
        if match.group(1) == version:
            start = index + 1
            date = match.group(2)

    if start is None:
        raise ValueError(f"CHANGELOG.md has no [{version}] section")
    if date is None:
        raise ValueError(f"CHANGELOG.md [{version}] section has no date")

    body: list[str] = []
    for line in lines[start:]:
        if HEADING.match(line):
            break
        body.append(line)

    notes = "\n".join(body).strip()
    if not notes:
        raise ValueError(f"CHANGELOG.md [{version}] section is empty")
    return notes + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--changelog", type=Path, default=CHANGELOG)
    args = parser.parse_args(argv)

    try:
        notes = extract_notes(args.changelog.read_text(encoding="utf-8"), args.version)
    except (OSError, ValueError) as exc:
        print(f"release-notes: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(notes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
