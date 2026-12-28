#!/usr/bin/env python3
"""Check local Markdown links and release-version drift.

Pass --external to also check every external URL. Git-tracked Markdown is
checked by default, so generated or ignored files stay out of the sweep.

A root-absolute link is resolved twice: `/mycelium/<permalink>` through the
docs front matter, and anything else as a path in the tree. `web/src/shared/`
is the exception - those bodies are rendered by the landing, so `/what/` is a
client route there, and the docs half reads the copy `coreforge sync` writes
to `docs/<name>.md` with the baseurl already applied. That copy is in the
sweep and its links are checked, so skipping the source loses no coverage.
"""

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
HISTORICAL_DOCS = {"CHANGELOG.md", "labs/TASKS.md", "labs/DECISIONS.md"}
HISTORICAL_PREFIXES = ("labs/reports/",)
DOC_SOURCE_FILES = (
    "experiments/build_web.py",
    "experiments/web_marketing.py",
    "scripts/release_notes.py",
    "scripts/verify_release.py",
)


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
    return [ROOT / name for name in names if name and (ROOT / name).is_file()]


def release_versions() -> list[str]:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8", errors="replace")
    return sorted(set(re.findall(r"^## \[(\d+\.\d+\.\d+)\]", text, re.M)))


def version_patterns() -> list[tuple[str, str]]:
    versions = release_versions()
    series = sorted(
        {".".join(version.split(".")[:2]) + ".x" for version in versions}
    )
    labels = versions + series
    return [
        (label, rf"(?<![\w.])v?{re.escape(label)}(?![\w.])")
        for label in labels
    ]


def version_drift(files: list[Path]) -> list[tuple[str, list[str]]]:
    patterns = version_patterns()
    candidates = [
        path
        for path in files
        if path.relative_to(ROOT).as_posix() not in HISTORICAL_DOCS
        and not path.relative_to(ROOT).as_posix().startswith(HISTORICAL_PREFIXES)
    ]
    candidates.extend(ROOT / name for name in DOC_SOURCE_FILES)
    for pattern in (
        "web/public/js/**/*.js",
        "web/public/js/**/*.mjs",
        "web/src/**/*.js",
        "web/src/**/*.jsx",
    ):
        candidates.extend(ROOT.glob(pattern))
    drift = []
    for path in candidates:
        text = path.read_text(encoding="utf-8", errors="replace")
        # Docs frontmatter `version:` is the site version, not a release claim.
        text = re.sub(r"^version:\s*[^\n]*$", "", text, flags=re.M)
        found = [
            label
            for label, pattern in patterns
            if re.search(pattern, text)
        ]
        if found:
            drift.append((path.relative_to(ROOT).as_posix(), found))
    return drift


def docs_permalinks() -> dict[str, tuple[Path, bool]]:
    """Map the docs site's root-absolute links back to their source pages.

    The flag records whether the permalink names a directory. A page that writes
    `permalink: publishing` emits `publishing.html`, so `/mycelium/publishing/`
    is a dead link there even though the bare path resolves; freestruct's strict
    build rejects exactly that pair.
    """
    mapping = {}
    for path in (ROOT / "docs").rglob("*.md"):
        match = re.search(r"^permalink:\s*(\S+)", path.read_text(encoding="utf-8", errors="replace"), re.M)
        if not match:
            continue
        raw = match.group(1)
        mapping[raw.strip("/")] = (path, raw.endswith("/") or raw == "/")
    return mapping


def permalink_link_resolves(rel: str, entry: tuple[Path, bool]) -> bool:
    path, directory = entry
    return path.exists() and (not rel.endswith("/") or directory)


SHARED_SOURCE_PARTS = ("web", "src", "shared")


def local_missing(files: list[Path]) -> list[tuple[str, str]]:
    missing = []
    permalinks = docs_permalinks()
    for path in files:
        shared_source = path.relative_to(ROOT).parts[:3] == SHARED_SOURCE_PARTS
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
                    entry = permalinks.get(permalink)
                    if entry is None or not permalink_link_resolves(rel, entry):
                        missing.append((str(path.relative_to(ROOT)), target))
                    continue
                if shared_source and rel.startswith("/"):
                    # a landing route, not a file: the projected docs copy is checked instead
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
    drift = version_drift(files)
    print(
        f"checked {len(files)} markdown files; local links: {len(missing)} missing; "
        f"release-version drift: {len(drift)}"
    )
    for path, target in missing:
        print(f"  {path}: {target}")
    for path, versions in drift:
        print(f"  {path}: {', '.join(versions)}")

    failures = bool(missing) or bool(drift)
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
