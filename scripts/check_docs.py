#!/usr/bin/env python3
"""Check local Markdown links, heading anchors, and release-version drift.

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
import html
import json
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
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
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


CORPUS_DIALECTS = ("postgres", "mysql", "sqlite")
DIALECT_ALIASES = {
    "postgres": r"postgres(?:ql)?",
    "mysql": r"mysql",
    "sqlite": r"sqlite",
}
SITE_VERSION_CLAIM = re.compile(
    r"(?i)(?<![A-Za-z0-9_])coreforge(?![A-Za-z0-9_/-])(?!\.[A-Za-z])"
    r"(?:"
    r"[^\n]{0,70}?\bpinned at\s+v?(\d+\.\d+(?:\.\d+|\.x)?)"
    r"|[^\n]{0,45}?(?<![\w.])v?(\d+\.\d+(?:\.\d+|\.x)?)(?![\w.])"
    r")"
)
ROUTE_CLAIM = re.compile(r"(?<![\w./-])(\d+)\s+(?:site\s+)?routes\b", re.I)
SITE_HISTORICAL_DOCS = HISTORICAL_DOCS | {"labs/COREFORGE_MIGRATION.md"}


def corpus_counts() -> dict[str, int]:
    counts = {}
    for dialect in CORPUS_DIALECTS:
        path = ROOT / "sql" / "corpus" / dialect / "corpus.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        counts[dialect] = len(data["cases"])
    return counts


def _dialect_mentions(line: str) -> list[tuple[int, str]]:
    mentions = []
    for dialect, alias in DIALECT_ALIASES.items():
        for match in re.finditer(rf"(?i)(?<![A-Za-z0-9_]){alias}(?![A-Za-z0-9_])", line):
            mentions.append((match.start(), dialect))
    for match in re.finditer(
        r"(?i)sql/corpus/(postgres|mysql|sqlite)/corpus\.json", line
    ):
        mentions.append((match.start(), match.group(1).lower()))
    return sorted(mentions)


def _nearest_dialect(line: str, position: int) -> str | None:
    mentions = _dialect_mentions(line)
    if not mentions:
        return None
    return min(mentions, key=lambda item: abs(item[0] - position))[1]


def _shared_context(line: str, start: int, end: int) -> bool:
    context = line[max(0, start - 40):min(len(line), end + 40)].lower()
    return any(word in context for word in ("shared", "conformance", "cross-dialect"))


def _corpus_issue(
    issues: list[str], dialect: str, value: int, expected: int, label: str
) -> None:
    if value != expected:
        issues.append(f"{dialect} {label} {value} != {expected}")


def corpus_claim_issues(text: str, counts: dict[str, int]) -> list[str]:
    """Return mismatched corpus-count claims in Markdown text."""
    issues: list[str] = []
    for line_no, line in enumerate(text.splitlines(), 1):
        if re.match(r"^\|\s*SQ(?!0\b)\w*\s*\|", line):
            continue  # PRD_SQLITE milestone rows record then-current counts
        if "shared conformance" in line.lower() and not re.search(r"\d+\s*/\s*\d+", line):
            continue
        line_issues: list[str] = []
        for dialect in CORPUS_DIALECTS:
            alias = DIALECT_ALIASES[dialect]
            direct = re.compile(
                rf"(?i)(?<![A-Za-z0-9_]){alias}(?![A-Za-z0-9_])[`*]*\s*"
                rf"(?:(?:corpus|passes|pass|has|holds|runs)\b[`*]*\s*)?:?\s*[`*]*"
                rf"(\d+)\s*/\s*(\d+)"
            )
            for match in direct.finditer(line):
                if _shared_context(line, match.start(), match.end()):
                    continue
                for value in (int(match.group(1)), int(match.group(2))):
                    _corpus_issue(
                        line_issues, dialect, value, counts[dialect], "fraction"
                    )
        for match in re.finditer(
            r"(?i)(\d+)\s*/\s*(\d+)\s+(?:postgres(?:ql)?|mysql|sqlite)\b",
            line,
        ):
            if _shared_context(line, match.start(), match.end()):
                continue
            dialect = match.group(0).lower()
            dialect = next(
                (d for d in CORPUS_DIALECTS if d in dialect), None
            )
            if dialect:
                for value in (int(match.group(1)), int(match.group(2))):
                    _corpus_issue(
                        line_issues, dialect, value, counts[dialect], "fraction"
                    )
        for match in re.finditer(r"(?i)\b(\d+)\s*/\s*(\d+)\s+corpus\b", line):
            if _shared_context(line, match.start(), match.end()):
                continue
            dialect = _nearest_dialect(line, match.start())
            if dialect:
                for value in (int(match.group(1)), int(match.group(2))):
                    _corpus_issue(
                        line_issues, dialect, value, counts[dialect], "fraction"
                    )
        for match in re.finditer(
            r"(?i)\bcorpus\s+counts?\s+(?:are|at|to)?\s*(\d+)\s*/\s*(\d+)\s*/\s*(\d+)",
            line,
        ):
            for dialect, value in zip(
                CORPUS_DIALECTS, (int(match.group(i)) for i in range(1, 4))
            ):
                _corpus_issue(line_issues, dialect, value, counts[dialect], "count")
        issues.extend(f"line {line_no}: {issue}" for issue in line_issues)
    # Case totals can wrap across lines after a corpus path.
    for match in re.finditer(
        r"(?is)sql/corpus/(postgres|mysql|sqlite)/corpus\.json"
        r"(?:(?!sql/corpus/).){0,100}?\b(\d+)\s+(?:executable\s+)?cases?\b",
        text,
    ):
        dialect = match.group(1).lower()
        value = int(match.group(2))
        expected = counts[dialect]
        if value != expected:
            line_no = text.count("\n", 0, match.start(2)) + 1
            issues.append(f"line {line_no}: {dialect} cases {value} != {expected}")
    for line_no, line in enumerate(text.splitlines(), 1):
        if re.match(r"^\|\s*SQ(?!0\b)\w*\s*\|", line):
            continue
        line_issues: list[str] = []
        for match in re.finditer(
            r"(?i)\b(\d+)-case\s+(postgres(?:ql)?|mysql|sqlite)\s+(?:grammar\s+)?corpus\b",
            line,
        ):
            dialect = match.group(2).lower().replace("postgresql", "postgres")
            _corpus_issue(
                line_issues, dialect, int(match.group(1)), counts[dialect], "cases"
            )
        for match in re.finditer(
            r"(?i)(?<![A-Za-z0-9_])(postgres(?:ql)?|mysql|sqlite)(?![A-Za-z0-9_])"
            r"[^.\n]{0,160}?\b(\d+)\s+(?:executable\s+)?cases?\b",
            line,
        ):
            dialect = match.group(1).lower().replace("postgresql", "postgres")
            context = line[max(0, match.start(2) - 30):match.end(2) + 30].lower()
            if any(word in context for word in ("shared", "conformance", "wire", "prepared")):
                continue
            _corpus_issue(
                line_issues, dialect, int(match.group(2)), counts[dialect], "cases"
            )
        for match in re.finditer(
            r"(?i)(?<![A-Za-z0-9_])(postgres(?:ql)?|mysql|sqlite)(?![A-Za-z0-9_])"
            r"[^.\n]{0,80}?\b(\d+)-case\s+corpus\b",
            line,
        ):
            dialect = match.group(1).lower().replace("postgresql", "postgres")
            _corpus_issue(
                line_issues, dialect, int(match.group(2)), counts[dialect], "cases"
            )
        for match in re.finditer(
            r"(?i)\bcorpus\b[^.\n]{0,60}?\b(\d+)\s+(?:executable\s+)?cases?\b",
            line,
        ):
            dialect = _nearest_dialect(line, match.start())
            if dialect and not _shared_context(line, match.start(), match.end()):
                _corpus_issue(
                    line_issues, dialect, int(match.group(1)), counts[dialect], "cases"
                )
        issues.extend(f"line {line_no}: {issue}" for issue in line_issues)
    return list(dict.fromkeys(issues))


def corpus_count_drift(files: list[Path]) -> list[tuple[str, list[str]]]:
    counts = corpus_counts()
    drift = []
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        if rel in HISTORICAL_DOCS or rel.startswith(HISTORICAL_PREFIXES):
            continue
        issues = corpus_claim_issues(path.read_text(encoding="utf-8", errors="replace"), counts)
        if issues:
            drift.append((rel, issues))
    return drift


def site_metadata() -> tuple[str, int]:
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    version = package.get("dependencies", {}).get("coreforge") or package.get(
        "devDependencies", {}
    ).get("coreforge")
    if not version:
        raise RuntimeError("package.json does not pin coreforge")
    site = (ROOT / "site.config.js").read_text(encoding="utf-8")
    start = site.index("routes: [") + len("routes: [")
    depth = 1
    end = start
    while end < len(site) and depth:
        if site[end] == "[":
            depth += 1
        elif site[end] == "]":
            depth -= 1
        end += 1
    routes = re.findall(r"\bpath:\s*['\"][^'\"]+['\"]", site[start:end - 1])
    return version, len(routes)


def site_claim_issues(
    text: str, coreforge_version: str, route_count: int
) -> list[str]:
    """Return mismatched coreforge-version and site-route claims in Markdown text."""
    issues: list[str] = []
    for match in SITE_VERSION_CLAIM.finditer(text):
        found = match.group(1) or match.group(2)
        if found != coreforge_version:
            issues.append(f"coreforge version {found} != {coreforge_version}")
    for match in ROUTE_CLAIM.finditer(text):
        found = int(match.group(1))
        if found != route_count:
            issues.append(f"route count {found} != {route_count}")
    return list(dict.fromkeys(issues))


def site_claim_drift(files: list[Path]) -> list[tuple[str, list[str]]]:
    version, route_count = site_metadata()
    drift = []
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        if rel in SITE_HISTORICAL_DOCS or rel.startswith(HISTORICAL_PREFIXES):
            continue
        issues = site_claim_issues(
            path.read_text(encoding="utf-8", errors="replace"), version, route_count
        )
        if issues:
            drift.append((rel, issues))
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


def heading_slug(heading: str) -> str:
    """Return the kramdown-style anchor for a Markdown heading."""
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", heading)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).strip().lower()
    text = re.sub(r"[^a-z0-9 -]", "", text)
    return text.replace(" ", "-")


def markdown_headings(text: str) -> list[tuple[int, str]]:
    """Return (line number, anchor) for ATX headings outside fences."""
    lines = text.splitlines()
    start = 0
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                start = index + 1
                break
    headings = []
    fence: tuple[str, int] | None = None
    for index in range(start, len(lines)):
        line = lines[index]
        fence_match = FENCE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if fence is None:
                fence = (marker[0], len(marker))
            elif marker[0] == fence[0] and len(marker) >= fence[1]:
                fence = None
            continue
        if fence is not None:
            continue
        heading = HEADING.match(line)
        if heading:
            headings.append((index + 1, heading_slug(heading.group(2))))
    return headings


def heading_issues(files: list[Path]) -> list[tuple[str, str]]:
    """Return broken local heading anchors and duplicate docs headings."""
    issues: list[tuple[str, str]] = []
    permalinks = docs_permalinks()
    cache: dict[Path, set[str]] = {}

    def slugs_for(target: Path) -> set[str]:
        resolved = target.resolve()
        if resolved not in cache:
            text = resolved.read_text(encoding="utf-8", errors="replace")
            cache[resolved] = {slug for _, slug in markdown_headings(text)}
        return cache[resolved]

    for path in files:
        rel_path = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        if rel_path.startswith("docs/") and rel_path.endswith(".md"):
            seen: dict[str, int] = {}
            for line_no, slug in markdown_headings(text):
                if slug in seen:
                    issues.append(
                        (
                            rel_path,
                            f"duplicate heading anchor #{slug} "
                            f"(lines {seen[slug]} and {line_no})",
                        )
                    )
                else:
                    seen[slug] = line_no
        shared_source = path.relative_to(ROOT).parts[:3] == SHARED_SOURCE_PARTS
        for pattern in (LINK, IMAGE):
            for match in pattern.finditer(text):
                target = match.group(1).strip("<>")
                if not target or target.startswith(("http://", "https://", "mailto:", "tel:")):
                    continue
                parsed = urlsplit(target)
                if parsed.scheme or parsed.netloc:
                    continue
                fragment = unquote(parsed.fragment)
                if not fragment:
                    continue
                rel = unquote(parsed.path)
                if rel == "/mycelium" or rel.startswith("/mycelium/"):
                    permalink = rel[len("/mycelium"):].strip("/")
                    entry = permalinks.get(permalink)
                    if entry is None or not permalink_link_resolves(rel, entry):
                        continue
                    target_path = entry[0]
                elif shared_source and rel.startswith("/"):
                    continue
                elif rel:
                    target_path = (
                        ROOT / rel.lstrip("/")
                        if rel.startswith("/")
                        else (path.parent / rel).resolve()
                    )
                else:
                    target_path = path
                if not target_path.is_file() or target_path.suffix.lower() != ".md":
                    continue
                if fragment not in slugs_for(target_path):
                    try:
                        display = target_path.resolve().relative_to(ROOT).as_posix()
                    except ValueError:
                        display = str(target_path)
                    issues.append(
                        (rel_path, f"missing heading #{fragment} in {display}")
                    )
    return issues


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
    anchors = heading_issues(files)
    drift = version_drift(files)
    corpus_drift = corpus_count_drift(files)
    site_drift = site_claim_drift(files)
    print(
        f"checked {len(files)} markdown files; local links: {len(missing)} missing; "
        f"heading anchors: {len(anchors)} issues; "
        f"release-version drift: {len(drift)}; corpus-count drift: {len(corpus_drift)}; "
        f"site-claim drift: {len(site_drift)}"
    )
    for path, target in missing:
        print(f"  {path}: {target}")
    for path, issue in anchors:
        print(f"  {path}: {issue}")
    for path, versions in drift:
        print(f"  {path}: {', '.join(versions)}")
    for path, claims in corpus_drift:
        print(f"  {path}: {'; '.join(claims)}")
    for path, claims in site_drift:
        print(f"  {path}: {'; '.join(claims)}")

    failures = (
        bool(missing)
        or bool(anchors)
        or bool(drift)
        or bool(corpus_drift)
        or bool(site_drift)
    )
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
