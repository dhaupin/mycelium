"""The crude lane rate floor must be reproducible and never below a real lane."""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _module():
    spec = importlib.util.spec_from_file_location(
        "lane_rate_floor", ROOT / "scripts/lane_rate_floor.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_floor_is_reproducible_and_a_lower_bound():
    module = _module()
    first = module.compute()
    second = module.compute()
    assert first == second
    assert "fixed-128" in first
    for profile, block in first.items():
        cell = math.log2(block["N"] / 10.0)
        for row in block["lanes"]:
            assert row["floor_bits"] >= cell
            assert row["bytes"] * 8 >= row["floor_bits"]
            assert row["ratio"] >= 1.0


def test_default_lane_ratio_on_fixed_128_is_in_the_measured_band():
    data = _module().compute(profiles=("fixed-128",))
    row = next(r for r in data["fixed-128"]["lanes"] if r["lane_id"] == "e8.v1.d128.b8.q6.r5")
    assert 1.5 <= row["ratio"] <= 2.2


@pytest.mark.parametrize("dim,count,variance,mse", [(64, 128, 1.0, 1.0)])
def test_floor_uses_the_rate_distortion_term(dim, count, variance, mse):
    module = _module()
    bits = module.floor_bits(dim, count, variance, mse)
    expected = (dim / 2.0) * math.log2(variance / mse)
    assert bits == pytest.approx(max(math.log2(count / 10.0), expected))
