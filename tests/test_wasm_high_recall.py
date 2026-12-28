"""WASM export execution coverage and golden fixture wiring."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "experiments/rust_wasm_check.mjs"
WORKFLOW = ROOT / ".github/workflows/test.yml"
GOLDEN = ROOT / "experiments/conformance/golden"
CODEC_GOLDEN = ROOT / "labs/data/codec_golden"


def test_wasm_execution_script_calls_every_export():
    source = SCRIPT.read_text(encoding="utf-8")
    for symbol in (
        "encode_d4",
        "decode_d4",
        "encode_e8",
        "decode_e8",
        "encode_e8_base",
        "decode_e8_base",
        "encode_e8_hp",
        "decode_e8_hp",
        "encode_e8_e8",
        "decode_e8_e8",
        "WasmD4",
        "WasmE8",
        "WasmE8Base",
        "WasmE8HP",
        "WasmE8E8",
        "snapshot_code_nbytes",
        "delta_record_count",
        "crc32",
    ):
        assert symbol in source, f"{symbol} is not called by the WASM execution check"
    for fixture in (
        "packed_residual_e8_hp.json",
        "packed_residual_e8_e8.json",
        "packed_e8_base.json",
        "corpus.json",
    ):
        assert fixture in source


def test_rust_ci_job_builds_and_executes_wasm_exports():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "cargo check --target wasm32-unknown-unknown --no-default-features --features wasm" in workflow
    assert "cargo build --target wasm32-unknown-unknown --no-default-features --features wasm,format" in workflow
    assert "wasm-bindgen/releases/download/0.2.130/wasm-bindgen-0.2.130-x86_64-unknown-linux-musl.tar.gz" in workflow
    assert "node experiments/rust_wasm_check.mjs /tmp/mycelium_wasm" in workflow
    assert "MYCELIUM_WASM_DIR=/tmp/mycelium_wasm node --test tests/wasm_high_recall.test.mjs" in workflow


def test_wasm_golden_inputs_pin_both_high_recall_codecs():
    for filename, codec in (
        ("packed_residual_e8_hp.json", "packed-residual-e8-hp"),
        ("packed_residual_e8_e8.json", "packed-residual-e8-e8"),
    ):
        data = json.loads((CODEC_GOLDEN / filename).read_text(encoding="utf-8"))
        assert data["cases"]
        assert {case["manifest"]["codec"] for case in data["cases"]} == {codec}

    corpus = json.loads((GOLDEN / "corpus.json").read_text(encoding="utf-8"))
    assert corpus["lanes"]["e8_hp_6_10"]["lane_id"] == "e8-hp.v1.d64.b8.q6.r10"
    assert corpus["lanes"]["e8_e8_6_10"]["lane_id"] == "e8-e8.v1.d64.b8.q6.r10"


# Set MYCELIUM_WASM_DIR to the wasm-bindgen output from the rust CI job to run this.
@pytest.mark.skipif(
    not os.environ.get("MYCELIUM_WASM_DIR"),
    reason="MYCELIUM_WASM_DIR is set by the rust CI job after wasm-bindgen",
)
def test_wasm_execution_matches_golden_fixtures():
    result = subprocess.run(
        ["node", str(SCRIPT), os.environ["MYCELIUM_WASM_DIR"]],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "e8-hp.v1.d64.b8.q6.r10" in result.stdout
    assert "e8-e8.v1.d64.b8.q6.r10" in result.stdout
    assert "packed-residual-e8-hp: 9 cases/18 vectors ok" in result.stdout
    assert "packed-residual-e8-e8: 9 cases/18 vectors ok" in result.stdout
