#!/usr/bin/env python3
"""Publish wheel files with PyPI Trusted Publishing from any GitHub runner.

The official ``pypa/gh-action-pypi-publish`` action is a Linux-only Docker
action, so the native wheel matrix cannot use it on macOS or Windows. This
script performs the same OIDC exchange directly and then hands the short-lived
token to twine. It is intentionally limited to uploading the paths it is given.
"""

from __future__ import annotations

import glob
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request


def _request(url: str, *, data: bytes | None = None, headers: dict[str, str] | None = None) -> dict:
    request = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")
        raise SystemExit(f"PyPI OIDC request failed ({error.code}): {body}") from error


def _wheel_paths(patterns: list[str]) -> list[str]:
    paths: list[str] = []
    for pattern in patterns:
        matches = sorted(glob.glob(pattern))
        if not matches:
            raise SystemExit(f"no wheel files matched {pattern!r}")
        paths.extend(matches)
    return paths


def main() -> int:
    token_url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL")
    request_token = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not token_url or not request_token:
        raise SystemExit("GitHub OIDC request variables are not set")

    audience = _request("https://pypi.org/_/oidc/audience")["audience"]
    separator = "&" if "?" in token_url else "?"
    oidc = _request(
        f"{token_url}{separator}audience={urllib.parse.quote(audience)}",
        headers={"Authorization": f"bearer {request_token}"},
    )["value"]
    token = _request(
        "https://pypi.org/_/oidc/mint-token",
        data=json.dumps({"token": oidc}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )["token"]
    print(f"::add-mask::{token}")

    env = {**os.environ, "TWINE_USERNAME": "__token__", "TWINE_PASSWORD": token}
    subprocess.run(
        [sys.executable, "-m", "twine", "upload", "--skip-existing", *_wheel_paths(sys.argv[1:])],
        env=env,
        check=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
