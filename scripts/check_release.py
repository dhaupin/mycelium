#!/usr/bin/env python3
"""Fail when the release version surfaces disagree.

Checks ``pyproject.toml``, ``mycelium.__version__``, ``Cargo.toml``,
``crates/mycelium-core/pyproject.toml``, ``package.json``, both version fields
in ``package-lock.json``, and ``Cargo.lock`` against the canonical project
version. ``--tag`` also requires ``v<version>``. A product version in
``web/package.json`` or ``web/package-lock.json`` is rejected.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _toml_version(path: Path, *keys: str) -> str:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    for key in keys:
        data = data[key]
    return str(data)


def _module_version() -> str:
    text = (ROOT / "mycelium/__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if match is None:
        raise ValueError("mycelium/__init__.py has no __version__")
    return match.group(1)


def _package_version() -> str:
    data = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    return str(data["version"])


def _package_lock_versions() -> dict[str, str]:
    data = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    out = {}
    if "version" in data:
        out["package-lock.json"] = str(data["version"])
    root = data.get("packages", {}).get("")
    if isinstance(root, dict) and "version" in root:
        out['package-lock.json packages[""]'] = str(root["version"])
    return out


def _cargo_lock_version() -> str:
    data = tomllib.loads((ROOT / "Cargo.lock").read_text(encoding="utf-8"))
    for package in data.get("package", []):
        if package.get("name") == "mycelium-db":
            return str(package["version"])
    raise ValueError("Cargo.lock has no mycelium-db package")


def versions() -> dict[str, str]:
    return {
        "pyproject.toml": _toml_version(ROOT / "pyproject.toml", "project", "version"),
        "mycelium/__init__.py": _module_version(),
        "Cargo.toml": _toml_version(ROOT / "Cargo.toml", "workspace", "package", "version"),
        "crates/mycelium-core/pyproject.toml": _toml_version(
            ROOT / "crates/mycelium-core/pyproject.toml", "project", "version"
        ),
        "package.json": _package_version(),
        **_package_lock_versions(),
        "Cargo.lock": _cargo_lock_version(),
    }


def check(tag: str | None = None) -> list[str]:
    found = versions()
    errors = [
        f"{path} has {version}, expected {found['pyproject.toml']}"
        for path, version in found.items()
        if version != found["pyproject.toml"]
    ]
    if tag is not None and tag != f"v{found['pyproject.toml']}":
        errors.append(
            f"tag {tag} does not match the packaged version v{found['pyproject.toml']}"
        )
    site = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    if "version" in site:
        errors.append("web/package.json must not carry a product version")
    site_lock = json.loads(
        (ROOT / "web" / "package-lock.json").read_text(encoding="utf-8")
    )
    if "version" in site_lock or "version" in site_lock.get("packages", {}).get("", {}):
        errors.append("web/package-lock.json must not carry a product version")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="release tag to compare, for example v<version>")
    args = parser.parse_args(argv)

    errors = check(args.tag)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    version = versions()["pyproject.toml"]
    suffix = f" (tag {args.tag})" if args.tag else ""
    print(f"release versions agree: {version}{suffix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
