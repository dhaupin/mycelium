#!/usr/bin/env python3
"""Verify that public registries serve the artifacts built for a release.

The publish lane builds four artifact sets: the Python wheel/sdist, the native
wheels, the npm tarball, and the crates.io package. This script compares the
local SHA-256 digests of the Python, native, and crate artifacts with registry
metadata, and compares the npm tarball's SHA-512 integrity. It retries registry
reads so a slow CDN does not fail a good release. The publish lane's `verify`
job now uses `coreforge verify-release --npm` and `--gh` to check npm and the
GitHub Release. This script remains available as a manual cross-registry check
for all four artifacts.

Usage:
  python scripts/verify_release.py --version <version> \
    --python-dist python-dist --native-dist native-dist \
    --npm-dist npm-dist --crate-dist crate-dist
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PYPI_URL = "https://pypi.org/pypi/mycelium-db/json"
NATIVE_PYPI_URL = "https://pypi.org/pypi/mycelium-db-native/json"
NPM_URL = "https://registry.npmjs.org/mycelium-db/{version}"
CRATES_URL = "https://crates.io/api/v1/crates/mycelium-db/{version}"
USER_AGENT = "mycelium-release-verify (https://github.com/dhaupin/mycelium)"

NATIVE_PLATFORMS = {
    "linux-x86_64": re.compile(r"manylinux.*_x86_64\.whl$"),
    "linux-aarch64": re.compile(r"manylinux.*_aarch64\.whl$"),
    "macos-arm64": re.compile(r"macosx.*_(arm64|universal2)\.whl$"),
    "windows-x86_64": re.compile(r"win_amd64\.whl$"),
}


class VerificationError(RuntimeError):
    """A registry or local artifact disagrees with the release."""


def fetch_json(url: str, timeout: float = 20.0) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha512_integrity(path: Path) -> str:
    digest = hashlib.sha512()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha512-" + base64.b64encode(digest.digest()).decode("ascii")


def _release_files(payload: dict, version: str) -> dict[str, str]:
    release = payload.get("releases", {}).get(version)
    if not release:
        raise VerificationError(f"registry has no {version} release")
    files = {}
    for entry in release:
        try:
            files[entry["filename"]] = entry["digests"]["sha256"]
        except (KeyError, TypeError) as exc:
            raise VerificationError(f"malformed release entry: {entry!r}") from exc
    return files


def _local_files(directory: Path, pattern: str) -> list[Path]:
    if not directory.is_dir():
        raise VerificationError(f"artifact directory is missing: {directory}")
    files = sorted(directory.glob(pattern))
    if not files:
        raise VerificationError(f"no {pattern} artifacts in {directory}")
    return files


def verify_python(version: str, dist_dir: Path, fetch=fetch_json) -> None:
    remote = _release_files(fetch(PYPI_URL), version)
    local = _local_files(dist_dir, "*.whl") + _local_files(dist_dir, "*.tar.gz")
    for path in local:
        expected = remote.get(path.name)
        if expected is None:
            raise VerificationError(f"PyPI is missing {path.name}")
        actual = sha256_file(path)
        if actual != expected:
            raise VerificationError(
                f"PyPI {path.name} sha256 is {expected}, local is {actual}"
            )


def verify_native(version: str, dist_dir: Path, fetch=fetch_json) -> None:
    remote = _release_files(fetch(NATIVE_PYPI_URL), version)
    local = _local_files(dist_dir, "*.whl")

    for platform, pattern in NATIVE_PLATFORMS.items():
        matches = [path for path in local if pattern.search(path.name)]
        if not matches:
            raise VerificationError(f"native wheel is missing locally for {platform}")

    for path in local:
        expected = remote.get(path.name)
        if expected is None:
            raise VerificationError(f"native PyPI is missing {path.name}")
        actual = sha256_file(path)
        if actual != expected:
            raise VerificationError(
                f"native PyPI {path.name} sha256 is {expected}, local is {actual}"
            )


def verify_npm(version: str, dist_dir: Path, fetch=fetch_json) -> None:
    payload = fetch(NPM_URL.format(version=version))
    try:
        expected = payload["dist"]["integrity"]
    except (KeyError, TypeError) as exc:
        raise VerificationError("npm metadata has no dist.integrity") from exc

    local = _local_files(dist_dir, f"mycelium-db-{version}.tgz")
    if len(local) != 1:
        raise VerificationError(f"expected one npm tarball, found {len(local)}")
    actual = sha512_integrity(local[0])
    if actual != expected:
        raise VerificationError(
            f"npm integrity is {expected}, local is {actual}"
        )


def verify_crates(version: str, dist_dir: Path, fetch=fetch_json) -> None:
    payload = fetch(CRATES_URL.format(version=version))
    try:
        expected = payload["version"]["checksum"]
    except (KeyError, TypeError) as exc:
        raise VerificationError("crates.io metadata has no version checksum") from exc

    local = _local_files(dist_dir, "*.crate")
    if len(local) != 1:
        raise VerificationError(f"expected one .crate, found {len(local)}")
    actual = sha256_file(local[0])
    if actual != expected:
        raise VerificationError(
            f"crates.io checksum is {expected}, local is {actual}"
        )


def verify_once(
    version: str,
    *,
    python_dist: Path,
    native_dist: Path,
    npm_dist: Path,
    crate_dist: Path,
    fetch=fetch_json,
) -> list[str]:
    errors: list[str] = []
    checks = (
        ("PyPI", lambda: verify_python(version, python_dist, fetch)),
        ("native PyPI", lambda: verify_native(version, native_dist, fetch)),
        ("npm", lambda: verify_npm(version, npm_dist, fetch)),
        ("crates.io", lambda: verify_crates(version, crate_dist, fetch)),
    )
    for name, check in checks:
        try:
            check()
        except (OSError, ValueError, VerificationError) as exc:
            print(f"{name:<12} FAIL {exc}", file=sys.stderr)
            errors.append(f"{name}: {exc}")
        else:
            print(f"{name:<12} ok")
    return errors


def verify_with_retry(
    version: str,
    *,
    python_dist: Path,
    native_dist: Path,
    npm_dist: Path,
    crate_dist: Path,
    wait: float,
    interval: float,
    fetch=fetch_json,
) -> int:
    deadline = time.monotonic() + max(wait, 0.0)
    while True:
        errors = verify_once(
            version,
            python_dist=python_dist,
            native_dist=native_dist,
            npm_dist=npm_dist,
            crate_dist=crate_dist,
            fetch=fetch,
        )
        if not errors:
            print(f"release {version}: all registries serve the built artifacts")
            return 0
        if time.monotonic() >= deadline:
            print(f"release {version}: verification failed", file=sys.stderr)
            for error in errors:
                print(f"- {error}", file=sys.stderr)
            return 1
        print(f"retrying in {interval:g}s...", file=sys.stderr)
        time.sleep(max(interval, 0.0))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--python-dist", type=Path, default=Path("python-dist"))
    parser.add_argument("--native-dist", type=Path, default=Path("native-dist"))
    parser.add_argument("--npm-dist", type=Path, default=Path("npm-dist"))
    parser.add_argument("--crate-dist", type=Path, default=Path("crate-dist"))
    parser.add_argument("--wait", type=float, default=300.0)
    parser.add_argument("--interval", type=float, default=10.0)
    args = parser.parse_args(argv)

    return verify_with_retry(
        args.version,
        python_dist=args.python_dist,
        native_dist=args.native_dist,
        npm_dist=args.npm_dist,
        crate_dist=args.crate_dist,
        wait=args.wait,
        interval=args.interval,
    )


if __name__ == "__main__":
    raise SystemExit(main())
