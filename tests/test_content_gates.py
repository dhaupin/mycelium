"""Packstruct and poststruct stay pinned and wired into the site lane."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_pack_and_poststruct_are_pinned_and_wired():
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    dev = package["devDependencies"]
    assert dev["packstruct"] == "1.1.5"
    assert dev["poststruct"] == "1.5.0"
    assert package["scripts"]["lint:packs"] == "coreforge lint-packs"
    assert package["scripts"]["content"] == "npm run lint:packs && npm run check"
    workflow = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    assert "npm run lint:packs" in workflow
    assert "npm run check" in workflow
    assert (ROOT / "packs" / "public" / ".gitkeep").is_file()
    pack = ROOT / "packs" / "public" / "mycelium-content" / "pack.json"
    manifest = json.loads(pack.read_text(encoding="utf-8"))
    assert manifest["name"] == "mycelium-content"
    assert manifest["entry"] == "index.mjs"
    config = json.loads((ROOT / "poststruct.config.json").read_text(encoding="utf-8"))
    assert "packs/public/mycelium-content" in config["packs"]
