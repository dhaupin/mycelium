"""Transitional guard for the source move out of ``web/dist``.

``web/public/js`` is the source of truth for browser code. The legacy Python
builder still copies it into ``web/dist/js`` so the old committed site keeps
working until the coreforge cutover. This test disappears with ``web/dist``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PUBLIC_JS = ROOT / "web" / "public" / "js"
DIST_JS = ROOT / "web" / "dist" / "js"
SOURCES = sorted(PUBLIC_JS.glob("*"))


@pytest.mark.parametrize("source", SOURCES, ids=lambda path: path.name)
def test_legacy_dist_copy_matches_public_source(source: Path):
    target = DIST_JS / source.name
    assert target.is_file(), f"missing legacy copy of {source.name}"
    assert target.read_bytes() == source.read_bytes()
