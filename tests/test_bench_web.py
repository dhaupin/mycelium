"""B1: the browser benchmark page and its committed field example."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "web" / "src" / "pages"
PUBLIC = ROOT / "web" / "public"


def test_bench_page_uses_the_local_worker_and_no_background_fetch():
    source = (PAGES / "Bench.jsx").read_text(encoding="utf-8")
    assert "bench-worker.mjs" in source
    assert "memoryBudgetMb: 512" in source
    assert "codeVersion: releases.local_version" in source
    assert "field" in source
    assert "Submit report" in source
    assert "fetch(" not in source
    assert "navigator.sendBeacon" not in source


def test_bench_core_has_the_typed_memory_gate():
    core = (PUBLIC / "js" / "bench-core.mjs").read_text(encoding="utf-8")
    assert "memory_budget_exceeded" in core
    assert "estimateMemoryBytes" in core
    assert "WORKLOADS" in core
    assert "TIERS" in core


def test_committed_example_is_field_only_and_aggregate():
    report = json.loads((ROOT / "labs" / "data" / "browser_bench_example.json").read_text(encoding="utf-8"))
    package_version = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    assert report["schema"] == "mycelium-browser-bench-example@1"
    assert report["label"] == "field"
    assert report["engine_path"] == "browser-codec-index"
    assert report["command"] == "node experiments/bench_example.mjs"
    assert len(report["runs"]) == 6
    for run in report["runs"]:
        assert run["label"] == "field"
        assert run["network"] is False
        assert run["verification"] is False
        assert run["code_version"] == package_version
        assert "vectors" not in run
        assert "keys" not in run
        assert "payloads" not in run
        assert "user_agent" not in run
        assert "ip_address" not in run
        assert run["bytes_per_code"] > 0


def test_example_is_copied_to_the_site():
    assert (PUBLIC / "data" / "browser_bench_example.json").is_file()
