#!/usr/bin/env python3
"""Check local Markdown links, and optionally the external URLs they cite."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
EXTERNAL = re.compile(r"(?:href=[\"']|\[[^\]]*\]\(|<)(https?://[^\"')\s>]+)")
BOT_BLOCKED_HOSTS = {"www.npmjs.com", "crates.io"}


def markdown_files() -> list[Path]:
    try:
        names = subprocess.check_output(
            ["git", "ls-files", "*.md"], cwd=ROOT, text=True
        ).splitlines()
    except (OSError, subprocess.CalledProcessError):
        names = [
            str(path.relative_to(ROOT))
            for path in ROOT.rglob("*.md")
            if not any(part in {"node_modules", "target", "build", ".git"} for part in path.parts)
        ]
    return [ROOT / name for name in names if name]


def docs_permalinks() -> dict[str, Path]:
    """Map the docs site's root-absolute links back to their source pages."""
    mapping = {}
    for path in (ROOT / "docs").rglob("*.md"):
        match = re.search(r"^permalink:\s*(\S+)", path.read_text(encoding="utf-8", errors="replace"), re.M)
        if not match:
            continue
        permalink = match.group(1).strip("/")
        mapping[permalink] = path
    return mapping


def local_missing(files: list[Path]) -> list[tuple[str, str]]:
    missing = []
    permalinks = docs_permalinks()
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        for pattern in (LINK, IMAGE):
            for match in pattern.finditer(text):
                target = match.group(1).strip("<>")
                if not target or target.startswith(("#", "http://", "https://", "mailto:", "tel:")):
                    continue
                parsed = urlsplit(target)
                if parsed.scheme or parsed.netloc:
                    continue
                rel = unquote(parsed.path)
                if not rel:
                    continue
                if rel == "/mycelium" or rel.startswith("/mycelium/"):
                    permalink = rel[len("/mycelium"):].strip("/")
                    candidate = permalinks.get(permalink)
                    if candidate is None or not candidate.exists():
                        missing.append((str(path.relative_to(ROOT)), target))
                    continue
                candidate = ROOT / rel.lstrip("/") if rel.startswith("/") else (path.parent / rel).resolve()
                if not candidate.exists():
                    missing.append((str(path.relative_to(ROOT)), target))
    return missing


def external_urls(files: list[Path]) -> list[str]:
    urls = set()
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in EXTERNAL.finditer(text):
            urls.add(match.group(1).rstrip(".,;"))
    return sorted(urls)


def check_url(url: str) -> tuple[str, int | str]:
    request = urllib.request.Request(url, headers={"User-Agent": "mycelium-docs-check"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return url, response.status
    except urllib.error.HTTPError as error:
        if error.code in {403, 405}:
            try:
                with urllib.request.urlopen(request, timeout=15) as response:
                    return url, response.status
            except Exception:
                pass
        return url, error.code
    except Exception as error:  # noqa: BLE001 - report the URL, not the exception type
        return url, type(error).__name__


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--external", action="store_true", help="also check every external URL")
    args = parser.parse_args()

    files = markdown_files()
    missing = local_missing(files)
    print(f"checked {len(files)} markdown files; local links: {len(missing)} missing")
    for path, target in missing:
        print(f"  {path}: {target}")

    failures = bool(missing)
    if args.external:
        urls = external_urls(files)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(check_url, urls))
        blocked = [
            (url, status)
            for url, status in results
            if urlsplit(url).netloc in BOT_BLOCKED_HOSTS and status in {403, 404, 429}
        ]
        bad = [
            (url, status)
            for url, status in results
            if (url, status) not in blocked and (not isinstance(status, int) or status >= 400)
        ]
        print(f"checked {len(urls)} external URLs; {len(bad)} failed; {len(blocked)} bot-blocked")
        for url, status in blocked:
            print(f"  {status} {url} (bot-blocked; verify in a browser)")
        for url, status in bad:
            print(f"  {status} {url}")
        failures = failures or bool(bad)

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
