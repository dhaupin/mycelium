"""Tests for D4 quantization and keys."""

import numpy as np

from mycelium.lattice import d4
from mycelium.store import D4ProductQuantizer


def _brute_nearest_distance(v):
    base = np.floor(v).astype(int)
    best = np.inf
    for offset in np.ndindex(5, 5, 5, 5):
        x = base + np.array(offset) - 2
        if int(x.sum()) % 2:
            continue
        best = min(best, float(np.sum((v - x) ** 2)))
    return best


def test_nearest_matches_brute_force():
    rng = np.random.default_rng(0)
    for _ in range(100):
        v = rng.uniform(-2, 2, 4)
        point = d4.nearest_d4(v)
        assert d4.is_d4(point)
        assert np.sum((v - point) ** 2) <= _brute_nearest_distance(v) + 1e-9


def test_is_d4():
    assert d4.is_d4([0, 0, 0, 0])
    assert d4.is_d4([1, 1, 0, 0])
    assert not d4.is_d4([1, 0, 0, 0])
    assert not d4.is_d4([0.5, 0, 0, 0])


def test_kissing_configuration():
    vectors = d4.kissing_vectors()
    assert len(vectors) == 24
    assert np.allclose(np.sum(vectors**2, axis=1), 2.0)
    assert len(d4.neighbours([0, 0, 0, 0])) == 24


def test_voronoi_cell_has_24_vertices():
    assert len(d4.voronoi_vertices()) == 24


def test_encode_decode_roundtrip():
    rng = np.random.default_rng(1)
    for _ in range(100):
        point = d4.nearest_d4(rng.uniform(-100, 100, 4))
        assert np.array_equal(d4.decode(d4.encode(point)), point)


def test_encode_batch_matches_scalar_and_falls_back_for_large_points():
    rng = np.random.default_rng(7)
    points = rng.integers(-20, 21, size=(200, 4))
    points[:, 1] = np.where(points[:, 0] % 2, points[:, 1], points[:, 1] + 1)
    assert np.array_equal(
        d4.encode_batch(points), np.array([d4.encode(row) for row in points])
    )
    large = np.array([[101, 0, 0, 0], [-101, 0, 0, 0], [130, 0, 0, 0]])
    assert np.array_equal(
        d4.encode_batch(large), np.array([d4.encode(row) for row in large])
    )


def test_d4_beats_z4_at_equal_density():
    rng = np.random.default_rng(2)
    vectors = rng.uniform(-1, 1, (20000, 4))
    assert d4.normalized_second_moment(vectors, "d4") < d4.normalized_second_moment(
        vectors, "z4"
    )


def test_quantize_batch_shape_and_membership():
    rng = np.random.default_rng(3)
    vectors = rng.uniform(-1, 1, (50, 4))
    quantized = d4.quantize_batch(vectors)
    assert quantized.shape == (50, 4)
    assert all(d4.is_d4(point) for point in quantized)


def test_quantize_batch_matches_single_on_ties_and_negatives():
    vectors = np.array(
        [
            [0.5, 0.5, 0.5, 0.5],
            [1.5, -1.5, 2.5, -2.5],
            [-0.5, -0.5, -0.5, -0.5],
            [0.5, 0.5, 0.5, -0.5],
            [1.5, 1.5, -1.5, -1.5],
            [-3.5, -2.5, -1.5, -0.5],
        ]
    )
    expected = np.array([d4._nearest_single(row) for row in vectors])
    assert np.array_equal(d4.quantize_batch(vectors), expected)


def test_quantize_batch_empty():
    assert d4.quantize_batch(np.empty((0, 4))).shape == (0, 4)


def test_encode_batch_matches_single_vector_encoding():
    rng = np.random.default_rng(13)
    data = rng.normal(size=(17, 8))
    quantizer = D4ProductQuantizer(8, affine=True)
    quantizer.fit(data)
    batch = quantizer.encode_batch(data)
    for row, vector in enumerate(data):
        assert batch[row].tolist() == list(quantizer.encode(vector))


def test_decode_batch_matches_single_vector_decoding():
    rng = np.random.default_rng(14)
    data = rng.normal(size=(40, 8))
    quantizer = D4ProductQuantizer(8, affine=True)
    quantizer.fit(data)
    codes = quantizer.encode_batch(data)
    repeated = np.concatenate([codes, codes[:5]])
    for batch in (codes, repeated):
        decoded = quantizer.decode_batch(batch)
        expected = np.array([quantizer.decode(code) for code in batch])
        assert np.allclose(decoded, expected, rtol=0, atol=1e-6)
