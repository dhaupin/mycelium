"""Tests for the D4 index and product quantizer."""

import numpy as np

from mycelium.lattice import d4
from mycelium.store import D4Index, D4PQIndex, D4ProductQuantizer


def test_cell_offset_counts():
    assert len(d4.cell_offsets(0.0)) == 1
    assert len(d4.cell_offsets(1.5)) == 25
    assert len(d4.cell_offsets(2.5)) == 145


def test_d4_index_exact_with_large_probes():
    rng = np.random.default_rng(0)
    data = rng.uniform(-1, 1, (200, 4))
    queries = rng.uniform(-1, 1, (20, 4))
    index = D4Index().add(data, list(range(len(data))))
    for query in queries:
        truth = int(np.argmin(np.sum((data - query) ** 2, axis=1)))
        found, _ = index.search(query, k=1, probes=3.5)
        assert found[0] == truth


def test_d4_index_payload():
    index = D4Index().add(np.zeros((1, 4)), ["hello"])
    found, _ = index.search(np.zeros(4), k=1, probes=0.0)
    assert index.payload(found[0]) == "hello"


def test_product_quantizer_roundtrip_shapes():
    rng = np.random.default_rng(1)
    pq = D4ProductQuantizer(16)
    vector = rng.uniform(-2, 2, 16)
    code = pq.encode(vector)
    assert len(code) == 4
    assert all(isinstance(key, int) for key in code)
    assert pq.decode(code).shape == (16,)


def test_pq_index_adc_exact_with_full_candidates():
    rng = np.random.default_rng(2)
    data = rng.uniform(-2, 2, (300, 16))
    queries = rng.uniform(-2, 2, (20, 16))
    index = D4PQIndex(16).add(data, list(range(len(data))))
    for query in queries:
        truth = int(np.argmin(np.sum((data - query) ** 2, axis=1)))
        found, _ = index.search(query, k=1, candidates=len(data), mode="adc")
        assert found[0] == truth


def test_pq_reconstruction_is_reasonable():
    rng = np.random.default_rng(3)
    data = rng.uniform(-1, 1, (200, 32))
    pq = D4ProductQuantizer(32)
    assert pq.reconstruction_mse(data) < np.mean(np.sum(data**2, axis=1))


def test_affine_pq_handles_offset_data():
    rng = np.random.default_rng(4)
    # All coordinates sit near the middle of one lattice cell, where raw D4
    # quantization is worst. Affine normalization should recover accuracy.
    data = rng.normal(10.5, 0.01, (300, 16))
    raw = D4ProductQuantizer(16)
    affine = D4ProductQuantizer(16, affine=True).fit(data)
    assert affine.reconstruction_mse(data[:100]) < raw.reconstruction_mse(data[:100])


def test_affine_pq_index_exact_with_full_candidates():
    rng = np.random.default_rng(5)
    data = rng.normal(10.5, 0.1, (200, 16))
    index = D4PQIndex(16, affine=True).add(data)
    for query in data[:10]:
        truth = int(np.argmin(np.sum((data - query) ** 2, axis=1)))
        found, _ = index.search(query, k=1, candidates=len(data), mode="adc")
        assert found[0] == truth


def test_pq_index_batch_add_matches_scalar():
    rng = np.random.default_rng(6)
    data = rng.normal(size=(120, 16))
    index = D4PQIndex(16).add(data)
    expected_codes = [index.pq.encode(vector) for vector in data]
    assert index._codes == expected_codes
    expected_decoded = np.asarray(
        [index.pq.decode(code) for code in expected_codes]
    )
    assert np.array_equal(np.asarray(index._decoded), expected_decoded)
