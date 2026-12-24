from __future__ import annotations

import importlib.util
import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE_PATH = ROOT / "scripts" / "generate_releases.py"


def _version():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]


def _module():
    spec = importlib.util.spec_from_file_location("generate_releases", MODULE_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_changelog_parser_keeps_the_dated_releases():
    module = _module()
    releases, unreleased = module.parse_changelog((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    by_version = {release["version"]: release for release in releases}
    assert releases[0]["version"] == _version()
    assert by_version["0.1.0"]["date"]
    assert by_version["0.2.0"]["date"]
    assert by_version["0.2.0"]["summary"].startswith(
        "First tagged, provenance-bearing release."
    )
    assert all(release["date"] for release in releases)
    assert any(section["name"] == "Added" for section in by_version["0.2.0"]["sections"])
    assert by_version["0.3.1"]["sections"]
    assert unreleased is not None
    assert isinstance(unreleased["sections"], list)


def test_generated_release_data_matches_the_changelog():
    module = _module()
    data = json.loads((ROOT / "web" / "src" / "data" / "releases.json").read_text(encoding="utf-8"))
    releases, _ = module.parse_changelog((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))

    assert data["schema"] == module.SCHEMA
    assert data["local_version"] == _version()
    assert [release["version"] for release in data["releases"]] == [
        release["version"] for release in releases
    ]
    assert data["warnings"] == []
    assert {registry["id"] for registry in data["registries"]} == {
        "npm",
        "PyPI",
        "Native PyPI",
        "crates.io",
    }
    ui = json.loads(
        (ROOT / "web" / "src" / "data" / "releases_ui.json").read_text(encoding="utf-8")
    )
    assert ui == module.ui_payload(data)
    assert ui["schema"] == module.UI_SCHEMA
    assert all(release["note_count"] >= len(release["notes"]) for release in ui["releases"])
    assert all(len(release["notes"]) <= module.UI_NOTE_LIMIT for release in ui["releases"])


def test_release_check_rejects_a_stale_ui_slice(tmp_path, monkeypatch):
    module = _module()
    output = tmp_path / "releases.json"
    monkeypatch.setattr(module, "OUTPUT", output)
    module._write(module._payload({}, offline=True, timeout=0.1))
    ui = tmp_path / "releases_ui.json"
    assert ui.is_file()
    ui.write_text("{}", encoding="utf-8")
    assert module.main(["--check", "--quiet"]) == 1


def test_version_key_orders_prereleases_before_stable():
    module = _module()
    assert module._version_key("0.3.0-rc1") < module._version_key("0.3.0")
    assert module._version_key("0.3.0-rc1") < module._version_key("0.3.0-rc2")
    assert module._version_key("0.3.0-rc2") < module._version_key("0.3.0-rc10")
    assert module._version_key("0.3.0-beta2") < module._version_key("0.3.0-rc1")
    assert module._version_key("0.3.0+build.7") == module._version_key("0.3.0")
    assert module._status("0.3.0-rc1", "0.3.0") == "behind"
    assert module._status("0.3.0", "0.3.0-rc1") == "ahead"


def test_release_check_is_green():
    module = _module()
    assert module.main(["--check", "--quiet"]) == 0


def test_live_sync_persists_a_changed_registry_snapshot(tmp_path, monkeypatch):
    module = _module()
    output = tmp_path / "releases.json"
    monkeypatch.setattr(module, "OUTPUT", output)
    output.write_text(json.dumps(module._payload({}, offline=True, timeout=0.1)), encoding="utf-8")

    registry = {
        "id": "npm",
        "project": "mycelium-db",
        "page": "https://www.npmjs.com/package/mycelium-db",
        "version": "9.9.9",
        "published_at": "2026-12-12T00:00:00Z",
        "status": "ahead",
        "stale": False,
    }
    monkeypatch.setattr(module, "registry_snapshot", lambda local, timeout, previous: ([registry], "live"))
    assert module.main(["--quiet"]) == 0

    data = json.loads(output.read_text(encoding="utf-8"))
    assert data["registries"] == [registry]
    assert data["registry_status"] == "live"
