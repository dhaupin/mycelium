#!/usr/bin/env python3
"""Compare the live registry versions with the local release version.

Run before tagging. A registry that is missing the local version, or is ahead
of it, exits non-zero. Network failures are reported as errors too, so a green
run means every public project was actually read.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USER_AGENT = "mycelium-release-check (https://github.com/dhaupin/mycelium)"

PROJECTS = (
    ("npm", "mycelium-db", "https://registry.npmjs.org/mycelium-db/latest"),
    ("PyPI", "mycelium-db", "https://pypi.org/pypi/mycelium-db/json"),
    ("PyPI", "mycelium-db-native", "https://pypi.org/pypi/mycelium-db-native/json"),
    ("crates.io", "mycelium-db", "https://crates.io/api/v1/crates/mycelium-db"),
)


def local_version() -> str:
    text = (ROOT / "mycelium/__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if match is None:
        raise ValueError("mycelium/__init__.py has no __version__")
    return match.group(1)


def fetch(url: str, timeout: float) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def published_version(registry: str, payload: dict) -> str:
    if registry == "npm":
        return str(payload["version"])
    if registry == "PyPI":
        return str(payload["info"]["version"])
    return str(payload["crate"]["max_version"])


def check(expected: str, timeout: float) -> list[str]:
    errors = []
    print(f"{'registry':<10} {'project':<20} {'published':<12} status")
    for registry, project, url in PROJECTS:
        try:
            version = published_version(registry, fetch(url, timeout))
        except (OSError, KeyError, ValueError, urllib.error.URLError) as exc:
            print(f"{registry:<10} {project:<20} {'?':<12} error: {exc}")
            errors.append(f"{registry} {project}: {exc}")
            continue

        status = "ok" if version == expected else "MISMATCH"
        print(f"{registry:<10} {project:<20} {version:<12} {status}")
        if version != expected:
            errors.append(f"{registry} {project}: {version}, expected {expected}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected", default=local_version())
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args(argv)

    errors = check(args.expected, args.timeout)
    if errors:
        print("\nregistry versions do not match:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    print(f"\nall registries publish {args.expected}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
