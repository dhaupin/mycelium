"""The generated community page reads only the committed public snapshot."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web" / "dist"


def test_community_page_is_generated_and_reads_mycs3():
    html = (WEB / "community.html").read_text(encoding="utf-8")
    assert "community-reader.mjs" in html
    assert "/data/community/community.manifest.json" in html
    assert "No voters, aliases," in html
    assert "edge remains validation only" in html
    assert "fetch(" not in html


def test_community_artifacts_are_copied_to_the_site():
    pointer = json.loads((WEB / "data" / "community" / "community.manifest.json").read_text(encoding="utf-8"))
    snapshot = WEB / "data" / "community" / "community.mycs"
    assert pointer["snapshot"] == "community.mycs"
    assert snapshot.is_file()
    assert snapshot.stat().st_size == pointer["snapshot_bytes"]
    assert (WEB / "data" / "community" / "community_receipt.json").is_file()


def test_community_page_has_no_submit_or_upload_control():
    html = (WEB / "community.html").read_text(encoding="utf-8")
    for forbidden in ("<form", "type=\"file\"", "navigator.sendbeacon", "xmlhttprequest", "fetch("):
        assert forbidden not in html.lower()
