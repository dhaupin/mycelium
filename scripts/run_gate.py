#!/usr/bin/env python3
"""Run one CI gate command and name it when it fails.

Usage:

    python scripts/run_gate.py <gate-name> -- <command> [args ...]

The command is executed directly as an argument list (never through a shell), so
its output streams unchanged and its exit code is preserved. On failure the
wrapper prints a GitHub Actions error annotation and appends a short markdown
line to ``$GITHUB_STEP_SUMMARY`` when that path is set.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")


def _summary_path() -> Path | None:
    value = os.environ.get("GITHUB_STEP_SUMMARY")
    if not value:
        return None
    return Path(value)


def _write_summary(name: str, returncode: int, command: list[str]) -> None:
    path = _summary_path()
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(
                f"- **Gate failed:** `{name}` (exit {returncode}) — "
                f"`{' '.join(command)}`\n"
            )
    except OSError as error:
        print(f"run_gate: cannot write step summary: {error}", file=sys.stderr)


def run_gate(name: str, command: list[str]) -> int:
    if not SAFE_NAME.match(name):
        print(f"run_gate: invalid gate name: {name!r}", file=sys.stderr)
        return 2
    if not command:
        print("run_gate: missing command after --", file=sys.stderr)
        return 2
    try:
        completed = subprocess.run(command, check=False)
        returncode = completed.returncode
    except FileNotFoundError:
        returncode = 127
        print(f"run_gate: command not found: {command[0]}", file=sys.stderr)
    except OSError as error:
        returncode = 126
        print(f"run_gate: cannot run {command[0]}: {error}", file=sys.stderr)
    if returncode != 0:
        if returncode < 0:
            returncode = 128 + abs(returncode)
        print(
            f"::error title=gate:{name}::gate {name} failed with exit code {returncode}"
        )
        _write_summary(name, returncode, command)
    return returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("name", help="gate name shown in the error annotation")
    parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
        help="command and arguments (prefix with --)",
    )
    args = parser.parse_args(argv)
    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    return run_gate(args.name, command)


if __name__ == "__main__":
    raise SystemExit(main())
