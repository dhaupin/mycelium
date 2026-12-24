"""Browser-path conformance across the full LaneSpec grid.

``tests/test_lane_conformance_grid.py`` checks Python against Node through
``scripts/codec_parity_node.mjs`` (shared/codec-core.js). This test covers the
path the /lab page actually runs: ``web/public/js/lane-codec.mjs`` and its
browser copy of the shared codec core. It generates deterministic Python
vectors and expected bytes for every lane ``generate_specs`` produces at dims
64, 128, 384, and 768, then runs ``experiments/lane_browser_conformance.mjs`` in
Node to fit, encode, re-encode, and decode every case with the browser module.

The fixture is generated in the test rather than committed, so the expectations
cannot go stale. The test is skipped when Node is absent; CI installs it.
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "experiments" / "lane_browser_conformance.mjs"
NODE = shutil.which("node")
GRID_DIMS = (64, 128, 384, 768)
FIT_COUNT = 16
PROBE_COUNT = 2
SEED = 20261215
SCHEMA = "mycelium-browser-grid@1"
RESULT_SCHEMA = "mycelium-browser-grid-conformance@1"


def build_grid_fixture() -> dict:
    """Build Python expectations for every LaneSpec at the fixed grid dims."""
    from mycelium.lane_lab import generate_specs

    rng = np.random.default_rng(SEED)
    corpora: dict[str, dict] = {}
    cases: list[dict] = []
    for dim in GRID_DIMS:
        data = rng.normal(0.0, 1.0, (FIT_COUNT + PROBE_COUNT, dim)).astype(np.float32)
        fit = data[:FIT_COUNT]
        probes = data[FIT_COUNT:]
        corpora[str(dim)] = {
            "fit": fit.tolist(),
            "probes": probes.tolist(),
        }
        for lane in generate_specs(dim):
            codec = lane.make_codec()
            codec.fit(fit.astype(float))
            codes = [
                codec.encode(np.asarray(vector, dtype=np.float32).astype(float))
                for vector in probes
            ]
            cases.append(
                {
                    "name": lane.lane_id(),
                    "lane_id": lane.lane_id(),
                    "dim": dim,
                    "kernel": lane.kernel,
                    "base_bits": lane.base_bits,
                    "residual_bits": lane.residual_bits,
                    "codes_hex": [code.hex() for code in codes],
                    "decoded_hex": [
                        codec.decode(code).astype("<f4").tobytes().hex()
                        for code in codes
                    ],
                }
            )
    return {
        "schema": SCHEMA,
        "dims": list(GRID_DIMS),
        "fit_count": FIT_COUNT,
        "probe_count": PROBE_COUNT,
        "corpora": corpora,
        "cases": cases,
    }


def _run_browser(fixture_path: Path) -> tuple[subprocess.CompletedProcess, dict]:
    completed = subprocess.run(
        [NODE, str(SCRIPT), "--fixture", str(fixture_path), "--json"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=180,
    )
    summary = json.loads(completed.stdout) if completed.stdout.strip() else {}
    return completed, summary


def test_fixture_covers_full_lane_grid_and_is_deterministic():
    from mycelium.lane_lab import generate_specs

    fixture = build_grid_fixture()
    assert fixture["schema"] == SCHEMA
    assert fixture["dims"] == list(GRID_DIMS)
    assert fixture["fit_count"] == FIT_COUNT
    assert fixture["probe_count"] == PROBE_COUNT
    expected = sum(len(generate_specs(dim)) for dim in GRID_DIMS)
    assert expected == 224
    assert len(fixture["cases"]) == expected
    by_kernel = {"d4": 0, "e8": 0}
    by_dim = {dim: 0 for dim in GRID_DIMS}
    seen = set()
    for case in fixture["cases"]:
        by_kernel[case["kernel"]] += 1
        by_dim[case["dim"]] += 1
        assert (case["dim"], case["lane_id"]) not in seen
        seen.add((case["dim"], case["lane_id"]))
        assert len(case["codes_hex"]) == PROBE_COUNT
        assert len(case["decoded_hex"]) == PROBE_COUNT
        assert len(case["codes_hex"][0]) % 2 == 0
        assert len(case["decoded_hex"][0]) == case["dim"] * 8
        if case["kernel"] == "d4":
            assert case["residual_bits"] == 0
        else:
            assert 2 <= case["residual_bits"] <= 8
    assert by_kernel == {"d4": 28, "e8": 196}
    assert all(count == 56 for count in by_dim.values())
    assert build_grid_fixture() == fixture


def test_browser_conformance_script_uses_browser_module_and_is_data_only():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "../web/public/js/lane-codec.mjs" in source
    assert "fitD4" in source and "fitE8" in source
    assert "encodeD4" in source and "encodeE8" in source
    assert "decodeD4" in source and "decodeE8" in source
    for forbidden in ("eval(", "exec(", "child_process", "fetch(", "http://", "https://"):
        assert forbidden not in source, forbidden


@pytest.mark.skipif(NODE is None, reason="node is required for the browser lane path")
def test_browser_lane_codec_matches_python_across_full_grid(tmp_path):
    fixture_path = tmp_path / "lane_browser_grid.json"
    fixture_path.write_text(json.dumps(build_grid_fixture()), encoding="utf-8")
    completed, summary = _run_browser(fixture_path)
    assert completed.returncode == 0, completed.stderr + completed.stdout[:2000]
    assert summary["schema"] == RESULT_SCHEMA
    assert summary["runtime"] == "browser-lane-codec"
    assert summary["cases"] == 224
    assert summary["probes"] == 224 * PROBE_COUNT
    expected_checks = 224 * (1 + 3 * PROBE_COUNT)
    assert summary["checks"] == expected_checks
    assert summary["passed"] == expected_checks
    assert summary["failed"] == 0
    assert summary["errors"] == []
    assert summary["by_kernel"] == {"d4": 28, "e8": 196}
    assert summary["dims"] == list(GRID_DIMS)


@pytest.mark.skipif(NODE is None, reason="node is required for the browser lane path")
def test_browser_conformance_fails_closed_on_tampered_bytes(tmp_path):
    fixture = build_grid_fixture()

    tampered_code = copy.deepcopy(fixture)
    original = tampered_code["cases"][0]["codes_hex"][0]
    replacement = "0" if original[0] != "0" else "1"
    tampered_code["cases"][0]["codes_hex"][0] = replacement + original[1:]
    code_path = tmp_path / "tampered_code.json"
    code_path.write_text(json.dumps(tampered_code), encoding="utf-8")
    completed, summary = _run_browser(code_path)
    assert completed.returncode == 1
    assert summary["failed"] >= 1
    assert summary["passed"] + summary["failed"] == summary["checks"]
    assert any("encode" in error for error in summary["errors"])

    tampered_decode = copy.deepcopy(fixture)
    decoded_hex = tampered_decode["cases"][0]["decoded_hex"][0]
    raw = bytearray.fromhex(decoded_hex)
    first = int.from_bytes(raw[:4], "little", signed=True)
    raw[:4] = (first + 0x10000000).to_bytes(4, "little", signed=True)
    tampered_decode["cases"][0]["decoded_hex"][0] = raw.hex()
    decode_path = tmp_path / "tampered_decode.json"
    decode_path.write_text(json.dumps(tampered_decode), encoding="utf-8")
    decoded_run, decoded_summary = _run_browser(decode_path)
    assert decoded_run.returncode == 1
    assert decoded_summary["failed"] >= 1
    assert any("decode" in error for error in decoded_summary["errors"])


@pytest.mark.skipif(NODE is None, reason="node is required for the browser lane path")
def test_browser_conformance_rejects_malformed_fixture(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(
        json.dumps({"schema": "wrong", "dims": [64], "corpora": {}, "cases": []}),
        encoding="utf-8",
    )
    completed, summary = _run_browser(path)
    assert completed.returncode == 2
    assert summary["failed"] >= 1
    assert any("schema" in error for error in summary["errors"])
