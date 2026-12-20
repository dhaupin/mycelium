"""Parity and batch-speed regression checks for packed codecs."""

from __future__ import annotations

import numpy as np
import pytest

from mycelium.lattice import d4, e8
from mycelium.store.packed import (
    PackedD4Codec,
    PackedE8Codec,
    PackedResidualE8Codec,
    _pack_groups,
    _unpack_groups,
)


def _fixture(dim: int = 32) -> np.ndarray:
    rng = np.random.default_rng(20261219)
    data = rng.normal(size=(37, dim))
    data[0] = 0.5
    data[1] = -0.5
    data[2] = 0.0
    data[3] = rng.uniform(-12.0, 12.0, dim)
    return data


@pytest.mark.parametrize("bits", range(2, 9))
def test_packed_d4_batch_matches_scalar_bytes_and_decode(bits):
    data = _fixture()
    codec = PackedD4Codec(32, bits=bits).fit(data)
    codes = codec.encode_batch(data)
    assert codes == [codec.encode(vector) for vector in data]
    batch_decoded = codec.decode_batch(codes)
    scalar_decoded = np.asarray([codec.decode(code) for code in codes])
    assert np.array_equal(batch_decoded, scalar_decoded)


@pytest.mark.parametrize("bits", range(2, 9))
def test_packed_e8_batch_matches_scalar_bytes_and_decode(bits):
    data = _fixture()
    codec = PackedE8Codec(32, bits=bits).fit(data)
    codes = codec.encode_batch(data)
    assert codes == [codec.encode(vector) for vector in data]
    batch_decoded = codec.decode_batch(codes)
    scalar_decoded = np.asarray([codec.decode(code) for code in codes])
    assert np.array_equal(batch_decoded, scalar_decoded)


@pytest.mark.parametrize("base_bits", range(2, 9))
@pytest.mark.parametrize("residual_bits", range(2, 9))
def test_packed_residual_e8_batch_matches_scalar_bytes_and_decode(
    base_bits, residual_bits
):
    data = _fixture()
    codec = PackedResidualE8Codec(
        32, base_bits=base_bits, residual_bits=residual_bits
    ).fit(data)
    codes = codec.encode_batch(data)
    assert codes == [codec.encode(vector) for vector in data]
    batch_decoded = codec.decode_batch(codes)
    scalar_decoded = np.asarray([codec.decode(code) for code in codes])
    assert np.array_equal(batch_decoded, scalar_decoded)


def test_batch_decode_validation_and_empty_shapes():
    data = _fixture()
    for codec in (
        PackedD4Codec(32, 6).fit(data),
        PackedE8Codec(32, 6).fit(data),
        PackedResidualE8Codec(32, 6, 5).fit(data),
    ):
        assert codec.encode_batch(np.empty((0, 32))) == []
        assert codec.decode_batch([]).shape == (0, 32)
        with pytest.raises(ValueError, match="packed codes must be"):
            codec.decode_batch([b"\x00"])
        with pytest.raises(ValueError, match="packed codes must be"):
            codec.decode(b"\x00")


def test_group_pack_unpack_roundtrip_all_widths():
    rng = np.random.default_rng(9)
    for width in range(2, 9):
        values = rng.integers(0, 1 << width, size=(11, 4, 8), dtype=np.int64)
        packed = _pack_groups(values, width)
        assert packed.shape == (11, 4 * width)
        assert np.array_equal(_unpack_groups(packed, width), values)


def test_lattice_batch_quantizers_match_scalar_ties_and_negatives():
    points = np.array(
        [
            [0.5, 0.5, 0.5, 0.5],
            [-0.5, -0.5, -0.5, -0.5],
            [1.5, -1.5, 2.5, -2.5],
            [-3.5, -2.5, -1.5, -0.5],
        ]
    )
    assert np.array_equal(
        d4.quantize_batch(points),
        np.asarray([d4._nearest_single(row) for row in points]),
    )
    rng = np.random.default_rng(11)
    ties = np.array(
        [
            [0.5] * 8,
            [-0.5] * 8,
            [1.5, -1.5, 2.5, -2.5, 0.5, -0.5, 3.5, -3.5],
            [-3.5, -2.5, -1.5, -0.5, 2.5, 1.5, 0.5, -0.5],
        ]
    )
    e8_points = np.vstack([rng.normal(size=(200, 8)), ties])
    assert np.array_equal(
        e8.quantize_batch(e8_points),
        np.asarray([e8.nearest_e8(row) for row in e8_points]),
    )


def test_codec_speed_bench_reports_parity():
    from experiments.codec_speed_bench import benchmark

    report = benchmark(count=128, dim=32, trials=1, seed=3, scalar_samples=8)
    assert report["schema"] == "mycelium-codec-speed@1"
    assert report["corpus"]["count"] == 128
    for row in report["results"]:
        assert row["encode_batch_ms"] >= 0
        assert row["decode_batch_ms"] >= 0
        assert row["batch_scalar_parity"] is True
        assert row["batch_decode_parity"] is True
        assert row["nbytes"] > 0
