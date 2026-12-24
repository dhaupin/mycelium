#!/usr/bin/env python3
"""Generate the /releases data from CHANGELOG.md and the public registries.

The releases page is a rendering of this file, never a second copy of the
release story. Changelog entries are parsed locally on every run; registry
versions are fetched when the network is available and reused from the last
snapshot when it is not. The registry stamp moves only when the registry facts
change.

Usage:
  python scripts/generate_releases.py             # fetch registries, write JSON
  python scripts/generate_releases.py --offline   # changelog only, keep registry cache
  python scripts/generate_releases.py --check     # fail if the changelog or local version drifted
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
OUTPUT = ROOT / "web" / "src" / "data" / "releases.json"
REPO = "https://github.com/dhaupin/mycelium"
USER_AGENT = "mycelium-releases (https://github.com/dhaupin/mycelium)"

SCHEMA = "mycelium-releases@1"
UI_SCHEMA = "mycelium-releases-ui@1"
UI_NOTE_LIMIT = 6
HEADING = re.compile(r"^## \[([^\]]+)\](?: - (\d{4}-\d{2}-\d{2}))?\s*$")
SECTION = re.compile(r"^### (.+?)\s*$")

REGISTRIES = (
    {
        "id": "npm",
        "project": "mycelium-db",
        "url": "https://registry.npmjs.org/mycelium-db",
        "page": "https://www.npmjs.com/package/mycelium-db",
        "version_page": "https://www.npmjs.com/package/mycelium-db/v/{version}",
    },
    {
        "id": "PyPI",
        "project": "mycelium-db",
        "url": "https://pypi.org/pypi/mycelium-db/json",
        "page": "https://pypi.org/project/mycelium-db/",
        "version_page": "https://pypi.org/project/mycelium-db/{version}/",
    },
    {
        "id": "Native PyPI",
        "project": "mycelium-db-native",
        "url": "https://pypi.org/pypi/mycelium-db-native/json",
        "page": "https://pypi.org/project/mycelium-db-native/",
        "version_page": "https://pypi.org/project/mycelium-db-native/{version}/",
    },
    {
        "id": "crates.io",
        "project": "mycelium-db",
        "url": "https://crates.io/api/v1/crates/mycelium-db",
        "page": "https://crates.io/crates/mycelium-db",
        "version_page": "https://crates.io/crates/mycelium-db/{version}",
    },
)


def local_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def _clean(text: str) -> str:
    # Inline code keeps its backticks: the releases page renders a `span` as
    # <code>, and a changelog entry that names a file is normal prose - stripping
    # the markers baked 8 bare filenames into releases/index.html, which the
    # shipped-tree prose pack refuses ("wrap it in <code> or drop it").
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _notes(lines: list[str]) -> list[str]:
    notes: list[str] = []
    for line in lines:
        if line.startswith("- "):
            notes.append(line[2:].strip())
        elif notes and line.startswith(("  ", "\t")) and line.strip():
            notes[-1] += " " + line.strip()
    return [_clean(note) for note in notes if _clean(note)]


def _summary(lines: list[str]) -> str:
    paragraphs: list[list[str]] = [[]]
    for line in lines:
        if line.strip():
            paragraphs[-1].append(line.strip())
        elif paragraphs[-1]:
            paragraphs.append([])
    for paragraph in paragraphs:
        if paragraph:
            return _clean(" ".join(paragraph))
    return ""


def _sections(lines: list[str]) -> tuple[str, list[dict]]:
    intro: list[str] = []
    sections: list[dict] = []
    current: dict | None = None
    for line in lines:
        match = SECTION.match(line)
        if match:
            current = {"name": match.group(1).strip(), "lines": []}
            sections.append(current)
        elif current is None:
            intro.append(line)
        else:
            current["lines"].append(line)
    out = []
    for section in sections:
        notes = _notes(section["lines"])
        if notes:
            out.append({"name": section["name"], "notes": notes})
    return _summary(intro), out


def _anchor(version: str, date: str) -> str:
    slug = version.replace(".", "")
    return f"{REPO}/blob/main/CHANGELOG.md#{slug}---{date}"


def parse_changelog(text: str) -> tuple[list[dict], dict | None]:
    releases: list[dict] = []
    unreleased: dict | None = None
    version = date = None
    block: list[str] = []

    def flush() -> None:
        nonlocal version, date, block, unreleased
        if version is None:
            return
        summary, sections = _sections(block)
        entry = {
            "version": version,
            "date": date,
            "summary": summary,
            "sections": sections,
        }
        if version.lower() == "unreleased":
            unreleased = entry
        elif date:
            entry["url"] = _anchor(version, date)
            releases.append(entry)
        version = date = None
        block = []

    for line in text.splitlines():
        match = HEADING.match(line)
        if match:
            flush()
            version, date = match.group(1), match.group(2)
        elif version is not None:
            block.append(line)
    flush()

    releases.sort(key=lambda item: _version_key(item["version"]), reverse=True)
    return releases, unreleased


def _version_key(version: str) -> tuple:
    core, separator, prerelease = version.split("+", 1)[0].partition("-")
    parts = tuple(int(part) if part.isdigit() else -1 for part in core.split("."))
    if not separator:
        return parts + (1,)
    prerelease_parts = tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in re.findall(r"\d+|[A-Za-z]+", prerelease)
    )
    return parts + (0, prerelease_parts)


def _fetch(url: str, timeout: float) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _registry_payload(spec: dict, timeout: float) -> dict:
    payload = _fetch(spec["url"], timeout)
    if spec["id"] == "npm":
        version = payload["dist-tags"]["latest"]
        published = payload.get("time", {}).get(version)
    elif spec["id"] == "crates.io":
        version = payload["crate"]["max_version"]
        published = next(
            (item.get("created_at") for item in payload.get("versions", []) if item.get("num") == version),
            None,
        )
    else:
        version = payload["info"]["version"]
        files = payload.get("releases", {}).get(version) or []
        published = files[0].get("upload_time_iso_8601") if files else None
    return {"version": version, "published_at": published}


def _status(version: str | None, local: str) -> str:
    if not version:
        return "unknown"
    if version == local:
        return "current"
    return "ahead" if _version_key(version) > _version_key(local) else "behind"


def registry_snapshot(local: str, timeout: float, previous: list[dict]) -> tuple[list[dict], str]:
    cached = {item.get("id"): item for item in previous}
    out: list[dict] = []
    live = 0
    for spec in REGISTRIES:
        entry = {
            "id": spec["id"],
            "project": spec["project"],
            "page": spec["page"],
            "version": None,
            "published_at": None,
            "status": "unknown",
            "stale": True,
        }
        try:
            data = _registry_payload(spec, timeout)
            entry.update(data)
            entry["status"] = _status(data["version"], local)
            entry["stale"] = False
            entry["version_page"] = spec["version_page"].format(version=data["version"])
            live += 1
        except (OSError, KeyError, ValueError, urllib.error.URLError) as exc:
            old = cached.get(spec["id"]) or {}
            for key in ("version", "published_at", "status", "version_page"):
                if old.get(key) is not None:
                    entry[key] = old[key]
            entry["error"] = str(exc)
            entry["stale"] = True
        out.append(entry)
    if live == len(REGISTRIES):
        state = "live"
    elif live:
        state = "partial"
    elif any(item.get("version") for item in out):
        state = "cached"
    else:
        state = "unavailable"
    return out, state


def _read_existing() -> dict:
    if not OUTPUT.is_file():
        return {}
    try:
        return json.loads(OUTPUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _payload(existing: dict, offline: bool, timeout: float) -> dict:
    local = local_version()
    releases, unreleased = parse_changelog(CHANGELOG.read_text(encoding="utf-8"))
    warnings = []
    if not releases:
        warnings.append("CHANGELOG.md has no dated release entries")
    else:
        latest = releases[0]["version"]
        if latest != local:
            warnings.append(f"CHANGELOG latest is {latest}, local version is {local}")
        if local not in {item["version"] for item in releases}:
            warnings.append(f"local version {local} has no dated CHANGELOG entry")

    previous = existing.get("registries", [])
    if offline:
        registries = previous
        state = "cached" if previous else "unavailable"
        checked_at = existing.get("registry_checked_at")
    else:
        registries, state = registry_snapshot(local, timeout, previous)
        # The stamp is content, not a run log. Re-verifying the same registry
        # facts must not change the file, or every regeneration is a diff and
        # `--check` cannot be a byte comparison; it moves when the facts move.
        stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        keep = existing.get("registry_checked_at")
        checked_at = keep if registries == previous and keep else stamp

    return {
        "schema": SCHEMA,
        "local_version": local,
        "registry_status": state,
        "registry_checked_at": checked_at,
        "registries": registries,
        "releases": releases,
        "unreleased": unreleased,
        "warnings": warnings,
    }


def _comparable(payload: dict) -> dict:
    data = dict(payload)
    data.pop("generated_at", None)
    data.pop("registry_status", None)
    data.pop("registry_checked_at", None)
    data.pop("registries", None)
    return data


def _ui_output() -> Path:
    return OUTPUT.with_name("releases_ui.json")


def ui_payload(payload: dict) -> dict:
    """Page-facing subset: only the fields /releases renders.

    The page shows at most the first six notes per release, so the full
    sections stay in releases.json and never ride in the JavaScript bundle.
    """
    releases = []
    for release in payload.get("releases", []):
        notes = [
            note
            for section in release.get("sections", [])
            for note in section.get("notes", [])
        ]
        releases.append(
            {
                "version": release.get("version"),
                "date": release.get("date"),
                "summary": release.get("summary", ""),
                "url": release.get("url"),
                "notes": notes[:UI_NOTE_LIMIT],
                "note_count": len(notes),
            }
        )
    return {
        "schema": UI_SCHEMA,
        "local_version": payload.get("local_version"),
        "registry_status": payload.get("registry_status"),
        "registry_checked_at": payload.get("registry_checked_at"),
        "registries": payload.get("registries", []),
        "releases": releases,
        "warnings": payload.get("warnings", []),
    }


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _write(payload: dict) -> None:
    _write_json(OUTPUT, payload)
    _write_json(_ui_output(), ui_payload(payload))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="do not fetch registries")
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail if the JSON does not match CHANGELOG.md and the local version",
    )
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    existing = _read_existing()
    payload = _payload(existing, offline=args.offline or args.check, timeout=args.timeout)

    if args.check:
        if not existing:
            print(f"{OUTPUT} is missing; run scripts/generate_releases.py", file=sys.stderr)
            return 1
        if existing.get("schema") != SCHEMA:
            print(f"{OUTPUT} schema is {existing.get('schema')!r}, expected {SCHEMA!r}", file=sys.stderr)
            return 1
        if _comparable(existing) != _comparable(payload):
            print(f"{OUTPUT} is stale; run scripts/generate_releases.py", file=sys.stderr)
            return 1
        ui_output = _ui_output()
        if not ui_output.is_file():
            print(f"{ui_output} is missing; run scripts/generate_releases.py", file=sys.stderr)
            return 1
        if _read_json(ui_output) != ui_payload(existing):
            print(f"{ui_output} is stale; run scripts/generate_releases.py", file=sys.stderr)
            return 1
        if not args.quiet:
            print(f"{OUTPUT} matches CHANGELOG.md and the local version")
        return 0

    if _comparable(existing) == _comparable(payload):
        if args.offline:
            ui_output = _ui_output()
            expected_ui = ui_payload(existing)
            if _read_json(ui_output) != expected_ui:
                _write_json(ui_output, expected_ui)
                if not args.quiet:
                    print(f"wrote {ui_output} ({len(expected_ui['releases'])} releases)")
                return 0
            if not args.quiet:
                print(f"{OUTPUT} is current")
            return 0
        # A live run must persist the new registry snapshot and check time even
        # when the changelog and local version did not change.
        _write(payload)
        if not args.quiet:
            print(f"wrote {OUTPUT} ({len(payload['releases'])} releases, {payload['registry_status']} registries)")
        return 0

    _write(payload)
    if not args.quiet:
        print(f"wrote {OUTPUT} ({len(payload['releases'])} releases, {payload['registry_status']} registries)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
