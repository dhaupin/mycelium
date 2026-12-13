"""B1: the browser benchmark page and its committed field example."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web" / "dist"
PUBLIC_JS = ROOT / "web" / "public" / "js"


def test_bench_page_uses_the_local_worker_and_no_background_fetch():
    html = (WEB / "bench.html").read_text(encoding="utf-8")
    assert "bench-worker.mjs" in html
    assert "memoryBudgetMb: 512" in html
    assert "field" in html
    assert "Submit report" in html
    assert "fetch(" not in html
    assert "navigator.sendBeacon" not in html


def test_bench_core_has_the_typed_memory_gate():
    core = (PUBLIC_JS / "bench-core.mjs").read_text(encoding="utf-8")
    assert "memory_budget_exceeded" in core
    assert "estimateMemoryBytes" in core
    assert "WORKLOADS" in core
    assert "TIERS" in core


def test_committed_example_is_field_only_and_aggregate():
    report = json.loads((ROOT / "labs" / "data" / "browser_bench_example.json").read_text(encoding="utf-8"))
    assert report["schema"] == "mycelium-browser-bench-example@1"
    assert report["label"] == "field"
    assert report["engine_path"] == "browser-codec-index"
    assert report["command"] == "node experiments/bench_example.mjs"
    assert len(report["runs"]) == 6
    for run in report["runs"]:
        assert run["label"] == "field"
        assert run["network"] is False
        assert run["verification"] is False
        assert "vectors" not in run
        assert "keys" not in run
        assert "payloads" not in run
        assert "user_agent" not in run
        assert "ip_address" not in run
        assert run["bytes_per_code"] > 0


def test_example_is_copied_to_the_site():
    assert (WEB / "data" / "browser_bench_example.json").is_file()
