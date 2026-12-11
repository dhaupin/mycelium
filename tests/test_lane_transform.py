"""Tests for the seeded Hadamard lane transform."""

import numpy as np
import pytest

from experiments.lane_real import evaluate_spec
from experiments.lane_sweep import build_corpus
from mycelium.store.lane_spec import LaneSpec
from mycelium.store.transforms import HadamardTransform, hadamard_signs


def test_identity_lane_hash_is_unchanged():
    lane = LaneSpec("e8", 64, 6, 5)
    assert lane.lane_id() == "e8.v1.d64.b8.q6.r5"
    assert lane.spec_hash() == LaneSpec.from_dict(lane.to_dict()).spec_hash()
    assert "transform" not in lane.to_dict()


def test_hadamard_lane_is_canonical_and_roundtrips():
    lane = LaneSpec("d4", 64, 6, transform="hadamard", transform_seed=123)
    assert lane.lane_id() == "d4.v1.d64.b4.q6.t1-hadamard-s123"
    assert LaneSpec.from_lane_id(lane.lane_id()) == lane
    assert LaneSpec.from_dict(lane.to_dict()) == lane
    assert lane.spec_hash() != LaneSpec("d4", 64, 6).spec_hash()
    with pytest.raises(ValueError, match="non-canonical"):
        LaneSpec.from_lane_id("d4.v1.d64.b4.q6.t1-hadamard-s0123")


def test_hadamard_inverse_and_sign_parity_contract():
    values = np.random.default_rng(3).normal(size=(4, 16))
    transform = HadamardTransform(16, 123)
    assert np.allclose(transform.inverse(transform.forward(values)), values)
    assert list(hadamard_signs(16, 123)) == [
        1.0, 1.0, 1.0, 1.0, 1.0, 1.0, -1.0, 1.0,
        -1.0, -1.0, 1.0, -1.0, 1.0, -1.0, 1.0, 1.0,
    ]


def test_transform_requires_power_of_two_dimension():
    with pytest.raises(ValueError, match="power-of-two"):
        LaneSpec("d4", 60, 6, transform="hadamard", transform_seed=1)
    with pytest.raises(ValueError, match="seed"):
        LaneSpec("d4", 64, 6, transform="identity", transform_seed=1)


def test_hadamard_improves_outlier_recall_without_changing_bytes():
    corpus = build_corpus(
        64,
        600,
        clusters=8,
        seed=33,
        outlier_dims=8,
        outlier_scale=8.0,
    )
    train, queries = corpus[:450], corpus[450:]
    identity = evaluate_spec(LaneSpec("d4", 64, 5), train, queries)
    hadamard = evaluate_spec(
        LaneSpec("d4", 64, 5, transform="hadamard", transform_seed=123),
        train,
        queries,
    )
    assert hadamard["bytes_per_code"] == identity["bytes_per_code"]
    assert hadamard["recall_at_10"] > identity["recall_at_10"]
