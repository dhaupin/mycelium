"""Property test: Python and Node agree bit-for-bit across the valid LaneSpec grid.

The committed golden fixtures pin a few lanes. This test instead draws every lane
``mycelium.lane_lab.generate_specs`` produces (d4 base 2..8 and e8 base/residual 2..8) at dims
64, 128, 384, and 768, encodes each vector in Python, and runs the repository's parity gate so
Node encodes and decodes the same bytes. It asserts byte identity, deterministic encode, and a
finite decode the right shape, so conformance is a property of the grid, not one fixture.

The gate is skipped when Node is absent; CI installs it.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
GRID_DIMS = (64, 128, 384, 768)
VECTORS = 2


def _gate_module():
    spec = importlib.util.spec_from_file_location(
        "codec_parity_gate", ROOT / "scripts/check_codec_parity.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _grid_fixture() -> dict:
    from mycelium.lane_lab import generate_specs

    rng = np.random.default_rng(20261215)
    cases = []
    for dim in GRID_DIMS:
        data = rng.normal(0.0, 1.0, (VECTORS + 14, dim)).astype(np.float32)
        for lane in generate_specs(dim):
            codec = lane.make_codec()
            codec.fit(data.astype(float))
            vectors = data[:VECTORS]
            codes = [
                codec.encode(np.asarray(vector, dtype=np.float32).astype(float))
                for vector in vectors
            ]
            manifest = codec.describe()
            manifest.update(
                {
                    "dim": dim,
                    "count": VECTORS,
                    "keys": [f"v{index}" for index in range(VECTORS)],
                    "payloads": [{} for _ in range(VECTORS)],
                }
            )
            cases.append(
                {
                    "name": lane.lane_id(),
                    "manifest": manifest,
                    "vectors": [[float(value) for value in vector] for vector in vectors],
                    "codes_hex": [code.hex() for code in codes],
                    "decoded_hex": [
                        codec.decode(code).astype("<f4").tobytes().hex() for code in codes
                    ],
                }
            )
    return {
        "schema": "mycelium-codec-golden@1",
        "generator": "tests/test_lane_conformance_grid.py",
        "cases": cases,
    }


@pytest.mark.skipif(NODE is None, reason="node is required for the parity gate")
def test_lanespec_grid_is_byte_identical_in_python_and_node(tmp_path):
    from mycelium.lane_lab import generate_specs

    expected = sum(len(generate_specs(dim)) for dim in GRID_DIMS)
    fixture = tmp_path / "lane_grid.json"
    payload = _grid_fixture()
    assert len(payload["cases"]) == expected
    fixture.write_text(json.dumps(payload), encoding="utf-8")

    summary = _gate_module().run_gate([fixture], node=NODE)
    assert summary["failed"] == 0, json.dumps(summary.get("errors", []))[:1200]
    assert summary["cases"] == expected
    assert summary["python"]["failed"] == 0
    assert summary["node"]["failed"] == 0
