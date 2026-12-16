"""Tests for fixed-width packed D4 codes."""

import numpy as np

from mycelium.lattice import d4
from mycelium.store import PackedD4Codec, PackedD4PQIndex
from mycelium.store import packed


def test_packed_codec_fixed_width_and_ratio():
    codec = PackedD4Codec(64, bits=6)
    assert codec.nbytes == 48
    assert codec.bits_per_vector == 384
    assert abs(codec.compression_ratio - (64 * 32) / (48 * 8)) < 1e-9


def test_packed_codes_decode_to_d4_points_in_range():
    rng = np.random.default_rng(0)
    data = rng.normal(0, 2, (200, 32))
    codec = PackedD4Codec(32, bits=6).fit(data)
    for vector in data[:20]:
        decoded = codec.decode(codec.encode(vector))
        blocks = decoded.reshape(codec.n_blocks, 4)
        points = np.round(
            (blocks - codec.center) / codec.scale[:, None]
        ).astype(int)
        for point in points:
            assert d4.is_d4(point)
            assert np.all(point >= -codec.limit)
            assert np.all(point <= codec.limit)


def test_packed_clipping_is_safe():
    rng = np.random.default_rng(1)
    data = rng.normal(0, 1, (100, 16))
    codec = PackedD4Codec(16, bits=4).fit(data)
    code = codec.encode(np.full(16, 1e6))
    assert len(code) == codec.nbytes
    decoded = codec.decode(code)
    assert decoded.shape == (16,)
    assert np.all(np.isfinite(decoded))


def test_packed_index_exact_with_full_candidates():
    rng = np.random.default_rng(2)
    data = rng.normal(0, 0.5, (200, 16))
    index = PackedD4PQIndex(16, bits=6).fit(data).add(data)
    for query in data[:10]:
        truth = int(np.argmin(np.sum((data - query) ** 2, axis=1)))
        found, _ = index.search(query, k=1, candidates=len(data))
        assert found[0] == truth


def test_packed_index_reports_fixed_size():
    rng = np.random.default_rng(3)
    data = rng.normal(0, 1, (50, 64))
    index = PackedD4PQIndex(64, bits=6).fit(data).add(data)
    assert index.packed_bytes == 50 * 48


def test_batch_matches_scalar_across_chunks(monkeypatch):
    monkeypatch.setattr(packed, "_BATCH_CHUNK", 7)
    rng = np.random.default_rng(4)
    data = np.vstack([rng.normal(0, 2, (20, 32)), np.full((2, 32), 1e6)])
    codec = PackedD4Codec(32, bits=6).fit(data)
    expected = [codec.encode(vector) for vector in data]
    assert codec.encode_batch(data) == expected
    decoded = np.asarray([codec.decode(code) for code in expected])
    assert np.array_equal(codec.decode_batch(expected), decoded)


def test_batch_rejects_wrong_code_width():
    codec = PackedD4Codec(32, bits=6).fit(np.zeros((2, 32)))
    try:
        codec.decode_batch([b"\x00"])
    except ValueError as error:
        assert "packed codes" in str(error)
    else:
        raise AssertionError("short packed code was accepted")
