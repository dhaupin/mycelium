"""The community page reads only the committed public snapshot."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "web" / "src" / "pages"
PUBLIC = ROOT / "web" / "public"


def test_community_page_is_generated_and_reads_mycs3():
    source = (PAGES / "Community.jsx").read_text(encoding="utf-8")
    assert "community-reader.mjs" in source
    assert "/data/community/community.manifest.json" in source
    assert "No voters, aliases," in source
    assert "bounded validation surface" in source
    assert "database runtime." in source
    assert "fetch(" not in source


def test_community_artifacts_are_copied_to_the_site():
    base = PUBLIC / "data" / "community"
    pointer = json.loads((base / "community.manifest.json").read_text(encoding="utf-8"))
    snapshot = base / "community.mycs"
    assert pointer["snapshot"] == "community.mycs"
    assert snapshot.is_file()
    assert snapshot.stat().st_size == pointer["snapshot_bytes"]
    assert (base / "community_receipt.json").is_file()


def test_community_page_has_no_submit_or_upload_control():
    source = (PAGES / "Community.jsx").read_text(encoding="utf-8").lower()
    for forbidden in ("<form", "type=\"file\"", "navigator.sendbeacon", "xmlhttprequest", "fetch("):
        assert forbidden not in source
