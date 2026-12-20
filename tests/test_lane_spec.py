"""Tests for the versioned lane specification and Pareto helper."""

import pytest

from experiments.lane_sweep import generate_specs, pareto_frontier
from mycelium.store.lane_spec import LaneSpec, SearchSpec


def test_lane_spec_canonical_and_codec_size():
    d4 = LaneSpec("d4", 64, 6)
    e8 = LaneSpec("e8", 64, 6, 5)
    assert d4.lane_id() == "d4.v1.d64.b4.q6"
    assert e8.lane_id() == "e8.v1.d64.b8.q6.r5"
    assert LaneSpec.from_dict(d4.to_dict()) == d4
    assert d4.spec_hash() == LaneSpec.from_dict(d4.to_dict()).spec_hash()
    assert d4.spec_hash() != e8.spec_hash()
    assert d4.make_codec().nbytes == 48
    assert e8.make_codec().nbytes == 93
    assert e8.to_manifest()["lane_id"] == e8.lane_id()


@pytest.mark.parametrize(
    "kernel,codec,nbytes,spec_hash",
    [
        (
            "e8-hp",
            "packed-residual-e8-hp",
            133,
            "f4aae438088d6d769534014198323a403a013c17d4c119bdef2e1d7b3b7a3b41",
        ),
        (
            "e8-e8",
            "packed-residual-e8-e8",
            134,
            "0c3274770584f6bbca506f2c6b072d08d23387fd7ae85787e585f2bf3ba93a5f",
        ),
    ],
)
def test_high_precision_kernel_lane_specs(kernel, codec, nbytes, spec_hash):
    spec = LaneSpec(kernel, 64, 6, 10)
    assert spec.lane_id() == f"{kernel}.v1.d64.b8.q6.r10"
    assert spec.spec_hash() == spec_hash
    assert spec.codec_name == codec
    assert spec.make_codec().codec_id == codec
    assert spec.make_codec().nbytes == nbytes
    assert LaneSpec.from_dict(spec.to_dict()) == spec
    assert LaneSpec.from_lane_id(spec.lane_id()) == spec
    assert spec.to_manifest()["lane_id"] == spec.lane_id()
    assert spec.to_manifest()["spec_hash"] == spec_hash
    search = LaneSpec(kernel, 64, 6, 10, search=SearchSpec(policy="ivf", candidate_budget=32, nprobe=4))
    assert LaneSpec.from_lane_id(search.lane_id()) == search
    private = spec.privatize()
    assert private.lane_id() == f"{spec.lane_id()}.private"
    assert LaneSpec.from_lane_id(private.lane_id()) == private


def test_lane_spec_carries_search_and_visibility_at_lane_level():
    search = SearchSpec(policy="ivf", candidate_budget=128, nprobe=8, rerank="exact")
    lane = LaneSpec("e8", 64, 6, 5, search=search)
    assert lane.lane_id() == (
        "e8.v1.d64.b8.q6.r5.search-v1-ivf-c128-n8-rexact"
    )
    assert lane.spec_hash() == (
        "25e8823cbebace976cbd053548f4f80311dc92ef31156809153d73932d6a0c5d"
    )
    assert LaneSpec.from_dict(lane.to_dict()) == lane
    assert LaneSpec.from_lane_id(lane.lane_id()) == lane

    private = lane.privatize()
    assert private.lane_id().endswith(".private")
    assert private.spec_hash() == (
        "9d22e8fac10eaa8d7c401884b20e0f65aec01effb3eba5d154b3eefcf25797dc"
    )
    assert LaneSpec.from_dict(private.to_dict()) == private
    assert LaneSpec.from_lane_id(private.lane_id()) == private
    assert private.release() == lane

    assert LaneSpec("d4", 64, 6).lane_id() == "d4.v1.d64.b4.q6"
    assert LaneSpec("d4", 64, 6).spec_hash() == LaneSpec(
        "d4", 64, 6, search=SearchSpec()
    ).spec_hash()


def test_search_spec_rejects_unknown_policy_and_budget():
    with pytest.raises(ValueError, match="search policy"):
        SearchSpec(policy="hnsw")
    with pytest.raises(ValueError, match="candidate_budget"):
        SearchSpec(candidate_budget=-1)
    with pytest.raises(ValueError, match="rerank"):
        SearchSpec(rerank="magic")


def test_lane_spec_rejects_invalid_parameters():
    with pytest.raises(ValueError, match="multiple of 8"):
        LaneSpec("e8", 60, 6, 5)
    with pytest.raises(ValueError, match="residual"):
        LaneSpec("d4", 64, 6, 5)
    with pytest.raises(ValueError, match="residual_bits"):
        LaneSpec("e8", 64, 6, 0)
    with pytest.raises(ValueError, match="residual_bits"):
        LaneSpec("e8-hp", 64, 6, 1)
    with pytest.raises(ValueError, match="residual_bits"):
        LaneSpec("e8-hp", 64, 6, 17)
    with pytest.raises(ValueError, match="residual_bits"):
        LaneSpec("e8-e8", 64, 6, 1)
    with pytest.raises(ValueError, match="residual_bits"):
        LaneSpec("e8-e8", 64, 6, 17)
    with pytest.raises(ValueError, match="multiple of 8"):
        LaneSpec("e8-e8", 12, 6, 10)
    with pytest.raises(ValueError, match="packing"):
        LaneSpec("d4", 64, 6, packing="variable-length")


def test_generated_specs_are_unique_and_pareto_is_narrow():
    specs = generate_specs(64)
    assert len(specs) == 56
    assert len({spec.spec_hash() for spec in specs}) == 56
    rows = [
        {"lane_id": "a", "status": "ok", "metrics": {"bytes_per_code": 10, "mse": 1.0, "self_hit": 1.0}},
        {"lane_id": "b", "status": "ok", "metrics": {"bytes_per_code": 20, "mse": 2.0, "self_hit": 1.0}},
        {"lane_id": "c", "status": "ok", "metrics": {"bytes_per_code": 30, "mse": 0.5, "self_hit": 1.0}},
        {"lane_id": "d", "status": "ok", "metrics": {"bytes_per_code": 5, "mse": 5.0, "self_hit": 1.0}},
        {"lane_id": "e", "status": "failed"},
    ]
    assert [row["lane_id"] for row in pareto_frontier(rows)] == ["d", "a", "c"]
