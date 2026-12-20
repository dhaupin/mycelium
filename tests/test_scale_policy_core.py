"""Tests for the T279 experiment-only scale-policy prototype codecs."""

from __future__ import annotations

import numpy as np
import pytest

from experiments.scale_policy_core import (
    KERNELS,
    SCALE_POLICIES,
    ScaledResidualCodec,
    policy_clip_count,
)
from mycelium.store.codec_registry import make_codec

PRODUCT_CODECS = {
    "e8-hp": "packed-residual-e8-hp",
    "e8-e8": "packed-residual-e8-e8",
}


def _fitted(kernel: str, dim: int, bits: int, policy: str, seed: int = 7):
    rng = np.random.default_rng(seed)
    train = rng.normal(size=(20, dim))
    vectors = rng.normal(size=(8, dim))
    codec = ScaledResidualCodec(
        kernel=kernel,
        dim=dim,
        base_bits=6,
        residual_bits=bits,
        scale_policy=policy,
    ).fit(train)
    return codec, vectors


def test_policy_clip_count_and_constants():
    assert SCALE_POLICIES == ("max", "clip1", "clip3", "clip7")
    assert KERNELS == ("e8-hp", "e8-e8")
    assert [policy_clip_count(policy) for policy in SCALE_POLICIES] == [
        0,
        1,
        3,
        7,
    ]
    for bad in ("clip2", "MAX", "", None, 1, True):
        with pytest.raises(ValueError):
            policy_clip_count(bad)


@pytest.mark.parametrize("kernel", KERNELS)
@pytest.mark.parametrize("dim", (64, 128))
@pytest.mark.parametrize("bits", (10, 14, 16))
def test_max_policy_is_byte_and_decode_identical_to_product(kernel, dim, bits):
    rng = np.random.default_rng(7 + dim + bits)
    train = rng.normal(size=(16, dim))
    vectors = rng.normal(size=(8, dim))
    product = make_codec(PRODUCT_CODECS[kernel], dim, 6, bits).fit(train)
    proto = ScaledResidualCodec(
        kernel=kernel,
        dim=dim,
        base_bits=6,
        residual_bits=bits,
        scale_policy="max",
    ).fit(train)
    assert proto.codec_id == product.codec_id
    assert proto.nbytes == product.nbytes
    assert proto.kernel == kernel
    assert proto.scale_policy == "max"

    product_codes = product.encode_batch(vectors)
    proto_codes = proto.encode_batch(vectors)
    assert proto_codes == product_codes
    assert all(len(code) == proto.nbytes for code in proto_codes)
    assert proto.encode(vectors[0]) == product_codes[0]

    product_decoded = product.decode_batch(product_codes)
    proto_decoded = proto.decode_batch(proto_codes)
    assert np.array_equal(proto_decoded, product_decoded)
    assert np.array_equal(proto.decode(proto_codes[0]), product_decoded[0])


@pytest.mark.parametrize("kernel", KERNELS)
@pytest.mark.parametrize("dim", (64, 128))
@pytest.mark.parametrize("policy", SCALE_POLICIES)
@pytest.mark.parametrize("bits", (14, 16))
def test_clip_policies_keep_fixed_width_and_finite_decode(
    kernel, dim, policy, bits
):
    rng = np.random.default_rng(19 + dim + bits)
    train = rng.normal(size=(20, dim))
    vectors = rng.normal(size=(5, dim))
    codec = ScaledResidualCodec(
        kernel=kernel,
        dim=dim,
        base_bits=6,
        residual_bits=bits,
        scale_policy=policy,
    ).fit(train)
    codes = codec.encode_batch(vectors)
    assert len(codes) == len(vectors)
    assert all(len(code) == codec.nbytes for code in codes)
    assert all(
        code[: codec.base_nbytes] == product_base
        for code, product_base in zip(
            codes,
            make_codec(PRODUCT_CODECS[kernel], dim, 6, bits)
            .fit(train)
            .base.encode_batch(vectors),
        )
    )
    decoded = codec.decode_batch(codes)
    assert decoded.shape == vectors.shape
    assert np.all(np.isfinite(decoded))
    assert codec.decode(codes[0]).shape == (dim,)
    assert np.isfinite(codec.reconstruction_mse(vectors))
    assert codec.decode_batch([]).shape == (0, dim)
    assert codec.encode_batch(np.empty((0, dim))) == []


@pytest.mark.parametrize("kernel", KERNELS)
def test_clip_stats_report_clipping_and_monotonic_policies(kernel):
    rng = np.random.default_rng(11)
    train = rng.normal(size=(32, 64))
    gaussian = rng.normal(size=(8, 64))
    outliers = gaussian.copy()
    outliers[:, 0] += 40.0
    gaussian_counts = []
    outlier_counts = []
    for policy in SCALE_POLICIES:
        codec = ScaledResidualCodec(
            kernel=kernel,
            dim=64,
            base_bits=6,
            residual_bits=14,
            scale_policy=policy,
        ).fit(train)
        gaussian_stats = codec.clip_stats(gaussian)
        outlier_stats = codec.clip_stats(outliers)
        for stats, vectors in (
            (gaussian_stats, gaussian),
            (outlier_stats, outliers),
        ):
            assert stats["total_coordinates"] == vectors.size
            assert 0 <= stats["clipped_coordinates"] <= stats["total_coordinates"]
            assert stats["clipped_fraction"] == pytest.approx(
                stats["clipped_coordinates"] / stats["total_coordinates"]
            )
            assert stats["max_abs_scaled"] >= 0.0
        if policy == "max":
            assert gaussian_stats["clipped_coordinates"] == 0
            assert gaussian_stats["clipped_fraction"] == 0.0
            assert outlier_stats["clipped_coordinates"] == 0
            assert gaussian_stats["max_abs_scaled"] == pytest.approx(
                codec.limit, rel=1e-3
            )
            assert outlier_stats["max_abs_scaled"] == pytest.approx(
                codec.limit, rel=1e-3
            )
        else:
            assert gaussian_stats["clipped_coordinates"] > 0
            assert outlier_stats["clipped_coordinates"] > 0
        gaussian_counts.append(gaussian_stats["clipped_coordinates"])
        outlier_counts.append(outlier_stats["clipped_coordinates"])
    assert gaussian_counts == sorted(gaussian_counts)
    assert outlier_counts == sorted(outlier_counts)
    assert outlier_counts[0] == 0
    assert outlier_counts[-1] > outlier_counts[0]

    empty = codec.clip_stats(np.empty((0, 64)))
    assert empty == {
        "clipped_coordinates": 0,
        "total_coordinates": 0,
        "clipped_fraction": 0.0,
        "max_abs_scaled": 0.0,
    }


def test_validation_and_fail_closed_errors():
    for kwargs in (
        {"kernel": "e8"},
        {"kernel": "e8-hp", "scale_policy": "clip2"},
        {"dim": 63},
        {"dim": 0},
        {"dim": -8},
        {"dim": True},
        {"dim": 64.0},
        {"base_bits": 1},
        {"base_bits": 9},
        {"base_bits": True},
        {"residual_bits": 1},
        {"residual_bits": 17},
        {"residual_bits": True},
    ):
        with pytest.raises(ValueError):
            ScaledResidualCodec(**kwargs)

    codec = ScaledResidualCodec(
        kernel="e8-hp",
        dim=64,
        base_bits=6,
        residual_bits=14,
        scale_policy="clip1",
    )
    with pytest.raises(RuntimeError):
        codec.encode(np.zeros(64))
    with pytest.raises(RuntimeError):
        codec.encode_batch(np.zeros((1, 64)))
    with pytest.raises(RuntimeError):
        codec.decode(b"\x00" * codec.nbytes)
    with pytest.raises(RuntimeError):
        codec.decode_batch([b"\x00" * codec.nbytes])
    with pytest.raises(RuntimeError):
        codec.clip_stats(np.zeros((1, 64)))
    with pytest.raises(RuntimeError):
        codec.describe()

    rng = np.random.default_rng(3)
    codec.fit(rng.normal(size=(8, 64)))
    with pytest.raises(ValueError):
        codec.encode(np.zeros(63))
    with pytest.raises(ValueError):
        codec.encode_batch(np.zeros((2, 63)))
    with pytest.raises(ValueError):
        codec.decode(b"\x00" * (codec.nbytes - 1))
    with pytest.raises(ValueError):
        codec.decode_batch([b"\x00" * (codec.nbytes - 1)])
    with pytest.raises(ValueError):
        codec.clip_stats(np.zeros((2, 63)))
    with pytest.raises(ValueError):
        codec.clip_stats(np.full((1, 64), np.nan))
    with pytest.raises(ValueError):
        _fitted("e8-hp", 64, 14, "max")[0]._scales(np.zeros((2, 63)))


@pytest.mark.parametrize("kernel", KERNELS)
def test_fit_metadata_and_state_roundtrip(kernel):
    codec, vectors = _fitted(kernel, 64, 14, "clip1", seed=23)
    codes = codec.encode_batch(vectors)
    decoded = codec.decode_batch(codes)
    meta = codec.describe()
    assert meta["codec"] == PRODUCT_CODECS[kernel]
    assert meta["residual_bits"] == 14
    assert meta["code_nbytes"] == codec.nbytes
    clone = ScaledResidualCodec(
        kernel=kernel,
        dim=64,
        base_bits=6,
        residual_bits=14,
        scale_policy="clip1",
    ).load_fit(meta)
    assert clone.encode_batch(vectors) == codes
    assert np.array_equal(clone.decode_batch(codes), decoded)
    other = ScaledResidualCodec(
        kernel=kernel,
        dim=64,
        base_bits=6,
        residual_bits=14,
        scale_policy="clip1",
    ).load_state(codec.state_dict())
    assert other.encode_batch(vectors) == codes
    center, scale = codec.fit_arrays()
    assert center.size == 64
    assert scale.size == 8
