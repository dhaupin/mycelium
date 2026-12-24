"""Starter hypotheses and the searchable negative-results archive stay grounded."""

from __future__ import annotations

import json
import re
from pathlib import Path

from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
IDEAS = ROOT / "labs/data/codec_ideas.json"
NEGATIVES = ROOT / "labs/data/codec_negative_results.json"
WEB_IDEAS = ROOT / "web/public/data/codec_ideas.json"
WEB_NEGATIVES = ROOT / "web/public/data/codec_negative_results.json"
PAGE = ROOT / "web/src/pages/Ideas.jsx"
SITE = ROOT / "site.config.js"
ROUTES = ROOT / "web/src/pages/routes.jsx"

FORBIDDEN_KEYS = {
    "code",
    "source",
    "import",
    "imports",
    "module",
    "script",
    "command",
    "exec",
    "eval",
    "path",
    "url",
    "callable",
    "factory",
    "hook",
}
VERDICTS = {
    "rejected-no-go",
    "rejected-measured",
    "inconclusive",
    "reverted",
    "deferred",
}
PROFILES = {
    "fixed-64": 64,
    "fixed-128": 128,
    "fixed-384": 384,
    "fixed-768": 768,
}
SAFE_COMMAND_PREFIXES = (
    "mycelium lane bench ",
    "python -m experiments.lane_worker",
    "python -m experiments.algo_arena --check-submission",
)
UNSAFE_SHELL = (";", "&&", "||", "|", "`", "$(", "\n")


def _strict_json(path: Path) -> dict:
    def reject_constant(value: str):
        raise AssertionError(f"non-finite JSON constant {value} in {path}")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)


def _assert_data_only(value, trail: str = "root") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            assert key.lower() not in FORBIDDEN_KEYS, f"forbidden key {key!r} at {trail}"
            _assert_data_only(child, f"{trail}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _assert_data_only(child, f"{trail}[{index}]")


def _assert_repo_path(relative: str) -> None:
    assert isinstance(relative, str) and relative, relative
    path = Path(relative)
    assert not path.is_absolute(), relative
    assert ".." not in path.parts, relative
    assert (ROOT / path).is_file(), f"missing source path: {relative}"


def _assert_safe_command(command: str) -> None:
    assert isinstance(command, str) and command, command
    assert command.startswith(SAFE_COMMAND_PREFIXES), command
    for token in UNSAFE_SHELL:
        assert token not in command, f"unsafe shell token {token!r} in {command!r}"


def test_archive_files_are_valid_json_and_copied_byte_identical():
    for path in (IDEAS, NEGATIVES, WEB_IDEAS, WEB_NEGATIVES):
        assert path.is_file(), path
    assert IDEAS.read_bytes() == WEB_IDEAS.read_bytes()
    assert NEGATIVES.read_bytes() == WEB_NEGATIVES.read_bytes()
    _assert_data_only(_strict_json(IDEAS))
    _assert_data_only(_strict_json(NEGATIVES))


def test_starter_hypotheses_are_grounded_and_runnable():
    data = _strict_json(IDEAS)
    assert data["schema"] == "mycelium-codec-ideas@1"
    assert data["title"] and data["description"]
    hypotheses = data["hypotheses"]
    assert 5 <= len(hypotheses) <= 7
    ids = [item["id"] for item in hypotheses]
    assert len(ids) == len(set(ids))
    required = {
        "id",
        "title",
        "track",
        "kernel",
        "profile",
        "dim",
        "params",
        "hypothesis",
        "why",
        "expected_tradeoff",
        "status",
        "sources",
        "next_command",
    }
    for item in hypotheses:
        assert required <= set(item), item.get("id")
        assert item["track"] in {"lane-result", "proposal"}
        assert item["status"] == "starter"
        assert item["profile"] in PROFILES
        assert item["dim"] == PROFILES[item["profile"]]
        if item["track"] == "lane-result":
            spec = LaneSpec.from_lane_id(item["lane_id"])
            assert spec.dim == item["dim"], item["id"]
            assert spec.kernel == item["kernel"], item["id"]
        else:
            assert item.get("proposal_type") or item.get("kernel"), item["id"]
        assert isinstance(item["params"], dict) and item["params"], item["id"]
        for key, value in item["params"].items():
            assert isinstance(key, str) and key
            assert isinstance(value, (str, int, float, bool)), (item["id"], key)
        assert isinstance(item["hypothesis"], str) and item["hypothesis"].strip()
        assert isinstance(item["why"], str) and item["why"].strip()
        assert isinstance(item["expected_tradeoff"], str) and item["expected_tradeoff"].strip()
        assert isinstance(item["sources"], list) and item["sources"], item["id"]
        for source in item["sources"]:
            _assert_repo_path(source)
        _assert_safe_command(item["next_command"])


def test_negative_results_are_documented_negative_evidence():
    data = _strict_json(NEGATIVES)
    assert data["schema"] == "mycelium-codec-negative-results@1"
    assert data["description"]
    results = data["results"]
    assert 6 <= len(results) <= 10
    ids = [item["id"] for item in results]
    assert len(ids) == len(set(ids))
    for item in results:
        for field in ("id", "title", "hypothesis", "verdict", "summary", "reason", "evidence", "sources", "tags"):
            assert item.get(field), f"{item.get('id')}: missing {field}"
        assert item["verdict"] in VERDICTS, item["id"]
        assert isinstance(item["evidence"], list) and item["evidence"], item["id"]
        assert isinstance(item["sources"], list) and item["sources"], item["id"]
        assert isinstance(item["tags"], list) and item["tags"], item["id"]
        for relative in item["evidence"] + item["sources"]:
            _assert_repo_path(relative)
        if "date" in item:
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", item["date"]), item["id"]


def test_ideas_page_reads_both_archives_with_local_filters():
    source = PAGE.read_text(encoding="utf-8")
    assert "const IDEAS_URL = '/data/codec_ideas.json'" in source
    assert "const NEGATIVES_URL = '/data/codec_negative_results.json'" in source
    assert "fetch(IDEAS_URL)" in source
    assert "fetch(NEGATIVES_URL)" in source
    assert "from '../../public/data/" not in source
    assert "routeMeta('/ideas')" in source
    assert source.count('type="search"') >= 2
    assert "Search hypotheses" in source
    assert "Search negative results" in source
    assert "All tracks" in source
    assert "All verdicts" in source
    assert "All tags" in source
    assert "No hypotheses match" in source
    assert "No negative results match" in source
    assert "aria-live" in source
    assert "next_command" in source
    assert "loads the committed JSON from this site" in source
    assert "reads committed JSON at build time" not in source
    for forbidden in ("http://", "https://", "navigator.sendBeacon", "XMLHttpRequest", "<form", 'type="file"'):
        assert forbidden.lower() not in source.lower(), forbidden
    for source_name in ("coverage", "analytics", "sendBeacon"):
        assert source_name not in source


def test_ideas_route_is_registered_for_the_site_and_router():
    site = SITE.read_text(encoding="utf-8")
    assert "path: '/ideas'" in site
    assert "title: 'Codec ideas and negative results | mycelium'" in site
    assert "{ label: 'Ideas', to: '/ideas', group: 'site' }" in site
    routes = ROUTES.read_text(encoding="utf-8")
    assert "import Ideas from './Ideas.jsx'" in routes
    assert "{ path: '/ideas', element: <Ideas /> }" in routes
