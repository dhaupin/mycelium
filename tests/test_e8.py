"""Tests for the E8 lattice decoder and product quantizer."""

from itertools import product

import numpy as np

from mycelium.lattice import d4, e8
from mycelium.store import E8PQIndex, E8ProductQuantizer, code_bits


def _is_e8(point) -> bool:
    twice = np.round(2 * np.asarray(point, dtype=float)).astype(int)
    if not np.allclose(2 * np.asarray(point, dtype=float), twice):
        return False
    if np.all(twice % 2 == 0):
        return (twice.sum() // 2) % 2 == 0
    if np.all(twice % 2 != 0):
        return ((twice.sum() - 8) // 2) % 2 == 0
    return False


def test_nearest_e8_returns_lattice_points():
    rng = np.random.default_rng(0)
    points = e8.quantize_batch(rng.normal(0, 1.5, (50, 8)))
    assert all(_is_e8(point) for point in points)


def test_nearest_e8_matches_brute_force():
    rng = np.random.default_rng(1)
    for _ in range(3):
        query = rng.normal(0, 1.5, 8)
        found = e8.nearest_e8(query)
        best = float(np.sum((query - found) ** 2))
        base = np.rint(found).astype(int)
        for delta in product((-1, 0, 1), repeat=8):
            candidate = base + np.array(delta, dtype=float)
            if _is_e8(candidate):
                distance = float(np.sum((query - candidate) ** 2))
                assert distance >= best - 1e-9


def test_e8_key_roundtrip():
    rng = np.random.default_rng(2)
    for point in e8.quantize_batch(rng.normal(0, 2, (30, 8))):
        assert np.allclose(e8.decode(e8.encode(point)), point)


def test_e8_is_denser_than_d4_at_equal_density():
    rng = np.random.default_rng(3)
    g_d4 = d4.normalized_second_moment(rng.uniform(-6, 6, (20000, 4)), "d4")
    g_e8 = e8.normalized_second_moment(rng.uniform(-6, 6, (20000, 8)))
    assert g_e8 < g_d4
    assert 0.90 < g_e8 / g_d4 < 0.97


def test_e8_pq_roundtrip_and_bits():
    rng = np.random.default_rng(4)
    data = rng.normal(0, 1, (300, 16))
    pq = E8ProductQuantizer(16, affine=True).fit(data)
    vector = data[0]
    code = pq.encode(vector)
    assert len(code) == 2
    assert code_bits(code) > 0
    assert pq.decode(code).shape == (16,)
    assert pq.reconstruction_mse(data) < 1.5


def test_e8_pq_exact_with_full_candidates():
    rng = np.random.default_rng(5)
    data = rng.normal(0, 1, (300, 8))
    index = E8PQIndex(8, candidates=300, affine=True).add(data)
    for query in data[:10]:
        truth = int(np.argmin(np.sum((data - query) ** 2, axis=1)))
        found, _ = index.search(query, k=1, candidates=len(data))
        assert found[0] == truth


def test_encode_batch_matches_single_vector_encoding():
    rng = np.random.default_rng(12)
    data = rng.normal(size=(17, 16))
    quantizer = E8ProductQuantizer(16, affine=True)
    quantizer.fit(data)
    batch = quantizer.encode_batch(data)
    for row, vector in enumerate(data):
        expected = [list(block) for block in quantizer.encode(vector)]
        assert batch[row].tolist() == expected


def test_pq_index_batch_add_matches_scalar():
    rng = np.random.default_rng(13)
    data = rng.normal(size=(120, 16))
    index = E8PQIndex(16).add(data)
    expected_codes = [index.pq.encode(vector) for vector in data]
    assert index._codes == expected_codes
    expected_decoded = np.asarray(
        [index.pq.decode(code) for code in expected_codes]
    )
    assert np.array_equal(np.asarray(index._decoded), expected_decoded)
