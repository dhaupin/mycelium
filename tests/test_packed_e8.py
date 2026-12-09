"""Tests for the fixed-width packed E8 codec."""

import numpy as np
import pytest

from mycelium.store.codecs import codec_from_metadata
from mycelium.store.packed import (
    PackedD4Codec,
    PackedE8Codec,
    PackedE8PQIndex,
    PackedResidualE8Codec,
)


def _data(n=500, dim=64, seed=0):
    rng = np.random.default_rng(seed)
    return rng.normal(0, 1, (n, dim))


def test_layout():
    codec = PackedE8Codec(64, 6)
    assert codec.n_blocks == 8
    assert codec.bits_per_block == 49
    assert codec.bits_per_vector == 392
    assert codec.nbytes == 49
    assert codec.compression_ratio == pytest.approx(64 * 32 / 392)


def test_roundtrip():
    data = _data()
    codec = PackedE8Codec(64, 6).fit(data)
    codes = codec.encode_batch(data)
    assert all(len(code) == 49 for code in codes)
    decoded = codec.decode_batch(codes)
    assert decoded.shape == data.shape
    mse = codec.reconstruction_mse(data)
    assert 0 < mse < 1


def test_beats_d4_at_equal_bytes():
    data = _data(2000, 64, seed=3)
    d4 = PackedD4Codec(64, 6).fit(data)
    e8 = PackedE8Codec(64, 6).fit(data)
    assert e8.nbytes <= d4.nbytes + 1
    assert e8.reconstruction_mse(data) < 0.9 * d4.reconstruction_mse(data)


def test_search_full_candidates_is_exact():
    data = _data(300, 64, seed=5)
    index = PackedE8PQIndex(64, bits=6, candidates=len(data)).add(data)
    ids, distances = index.search(data[0], k=3)
    assert ids[0] == 0
    assert distances[0] < 1e-6


def test_validation():
    with pytest.raises(ValueError):
        PackedE8Codec(60)
    with pytest.raises(ValueError):
        PackedE8Codec(64, 1)


def test_codec_from_metadata_roundtrips_packed_d4():
    data = _data(64, 64, seed=8)
    codec = PackedD4Codec(64, 6).fit(data)
    rebuilt = codec_from_metadata(
        {"codec": "packed-d4", "dim": 64, **codec.describe()}
    )
    assert rebuilt.center.shape == (codec.n_blocks, 4)
    assert rebuilt.scale.shape == (codec.n_blocks,)
    code = codec.encode(data[0])
    assert np.allclose(rebuilt.decode(code), codec.decode(code))


def test_codec_from_metadata_roundtrips_e8_residual():
    data = _data(64, 64, seed=7)
    codec = PackedResidualE8Codec(64, 7, 5).fit(data)
    rebuilt = codec_from_metadata(
        {"codec": "packed-residual-e8", "dim": 64, **codec.describe()}
    )
    assert rebuilt.base.center.shape == (codec.base.n_blocks, 8)
    code = codec.encode(data[0])
    assert np.allclose(rebuilt.decode(code), codec.decode(code))
    assert float(np.sum((rebuilt.decode(code) - data[0]) ** 2)) < 0.01
