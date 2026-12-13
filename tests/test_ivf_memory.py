"""The IVF index keeps codes narrow and gathers candidates without full copies."""

import numpy as np

from mycelium.store import D4IVFPQIndex, E8IVFPQIndex


def _data(count=300, dim=8, seed=0):
    return np.random.default_rng(seed).normal(size=(count, dim))


def test_e8_codes_are_narrow_and_decoded_chunks_are_float32():
    data = _data()
    index = E8IVFPQIndex(8, nlist=4, nprobe=2, candidates=50, affine=True)
    index.fit(data).add(data)

    state = index.state_dict()
    assert state["codes"].dtype == np.int8
    assert index._code_chunks[0].dtype == np.int8
    assert index._decoded_chunks[0].dtype == np.float32


def test_search_does_not_materialize_full_matrices(monkeypatch):
    data = _data()
    index = D4IVFPQIndex(8, nlist=4, nprobe=4, candidates=50, affine=True)
    index.fit(data).add(data[:150])
    index.add(data[150:])

    def fail():
        raise AssertionError("search materialized a full matrix")

    monkeypatch.setattr(index, "_matrix_array", fail)
    monkeypatch.setattr(index, "_decoded_array", fail)
    found, _ = index.search(data[0], k=5)
    assert len(found) == 5


def test_gather_matches_a_full_concatenation():
    data = _data(count=120)
    chunks = [data[:50], data[50:]]
    ids = [0, 7, 49, 50, 99, 119]
    index = D4IVFPQIndex(8)
    assert np.array_equal(
        index._gather(chunks, ids), np.concatenate(chunks, axis=0)[ids]
    )


def test_state_round_trip_preserves_search_for_both_quantizers():
    data = _data()
    for cls in (D4IVFPQIndex, E8IVFPQIndex):
        index = cls(8, nlist=4, nprobe=4, candidates=len(data), affine=True)
        index.fit(data).add(data)
        state = index.state_dict()

        restored = cls(8)
        restored.load_state(state, state, data, [None] * len(data))

        for query in data[:5]:
            assert restored.search(query, k=3)[0] == index.search(query, k=3)[0]


def test_empty_add_is_a_noop_after_fit():
    data = _data()
    index = D4IVFPQIndex(8, nlist=4)
    index.fit(data)
    assert index.add(np.empty((0, 8))) is index
    assert len(index) == 0


def test_e8_codes_promote_when_coordinates_exceed_int8():
    data = np.random.default_rng(7).normal(size=(100, 8)) * 1000.0
    index = E8IVFPQIndex(
        8, nlist=2, nprobe=1, candidates=20, affine=True, cell_scale=1e-6
    )
    index.fit(data).add(data)
    assert index.code_dtype.itemsize > 1
    assert index._code_chunks[0].dtype == index.code_dtype


def test_e8_code_dtype_survives_state_round_trip():
    data = _data()
    index = E8IVFPQIndex(8, nlist=4, nprobe=2, candidates=50, affine=True)
    index.fit(data).add(data)
    state = index.state_dict()
    meta = {key: value for key, value in state.items() if not isinstance(value, np.ndarray)}
    arrays = {key: value for key, value in state.items() if isinstance(value, np.ndarray)}
    loaded = E8IVFPQIndex(8, nlist=4, nprobe=2, candidates=50, affine=True)
    loaded.load_state(meta, arrays, data, [None] * len(data))
    assert loaded.code_dtype == np.int8
    assert loaded._code_chunks[0].dtype == np.int8
