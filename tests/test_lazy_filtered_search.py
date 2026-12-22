"""Filtered search must decode only candidate rows on lazy graph snapshots."""

from __future__ import annotations

import numpy as np
import pytest

import mycelium.store.kv as kv_module
from mycelium.store import MyceliumKV
from mycelium.store.codecs import make_codec


class _FakePersistedGraph:
    persist_q8 = False

    def __init__(self, dim, **kwargs):
        self.dim = dim
        self._payloads = []
        self._length = 0

    def fit(self, vectors):
        return self

    def add(self, vectors, payloads=None):
        self._length += len(vectors)
        return self

    def add_matrix(self, matrix, payloads=None, keep_vectors=True):
        return self.add(matrix, payloads)

    def set_vector_rows(self, rows):
        return None

    def warm(self):
        return None

    def state_dict(self):
        return {
            "type": "graph",
            "index_blob": np.array([1], dtype=np.uint8),
        }

    def load_state(self, meta, arrays, vectors, payloads):
        assert arrays["index_blob"].size == 1
        self._payloads = list(payloads)
        self._length = len(payloads)
        return self

    def search(self, query, k=1, **kwargs):
        return ([0], [0.0])

    def search_batch(self, queries, k=1, **kwargs):
        return [([0], [0.0]) for _ in queries]


@pytest.fixture
def build_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(kv_module, "GraphIndex", _FakePersistedGraph)

    def build(vectors, name="lazy-graph.npz", payloads=None):
        vectors = np.asarray(vectors)
        path = tmp_path / name
        store = MyceliumKV(
            vectors.shape[1],
            index="graph",
            compact=True,
            path=path,
            auto_flush=False,
            log=False,
            fsync=False,
        )
        keys = [f"k{index:03d}" for index in range(len(vectors))]
        if payloads is None:
            payloads = [
                {"index": index, "nested": {"values": [index]}}
                for index in range(len(vectors))
            ]
        store.put_many(keys, vectors, payloads)
        store._ensure_index()
        store.flush()
        return path, keys

    return build


def _pairs(matches):
    return [
        (match.key, repr(float(match.distance)), match.payload)
        for match in matches
    ]


def _batch_pairs(batch):
    return [_pairs(matches) for matches in batch]


def _load(path, *, eager=False):
    store = MyceliumKV.load(
        path, log=False, auto_flush=False, fsync=False
    )
    if eager:
        store._materialize_vectors()
        assert isinstance(store._vectors, list)
    else:
        assert isinstance(store._vectors, kv_module._LazyDecodedVectors)
    return store


def _is_lazy(store):
    return isinstance(store._vectors, kv_module._LazyDecodedVectors)


@pytest.mark.parametrize("dtype", [np.float32, np.float64])
def test_lazy_filtered_nearest_matches_eager_and_stays_lazy(
    build_snapshot, dtype
):
    rng = np.random.default_rng(31)
    vectors = rng.normal(size=(12, 8)).astype(dtype)
    vectors[1] = vectors[0]
    vectors[5] = vectors[0]
    vectors[9] = vectors[3]
    path, keys = build_snapshot(vectors, name=f"lazy-{dtype.__name__}.npz")
    lazy = _load(path)
    eager = _load(path, eager=True)
    query = vectors[0].astype(dtype)

    cases = [
        keys,
        [keys[0], keys[2], keys[3], keys[4], keys[5], keys[9], keys[11]],
        [keys[4], keys[1], keys[4], keys[0]],
        ["missing", keys[2], "also-missing"],
        [],
        ["missing"],
    ]
    for selected in cases:
        got = lazy.nearest(query, k=4, keys=selected)
        want = eager.nearest(query, k=4, keys=selected)
        assert _pairs(got) == _pairs(want)
        assert _is_lazy(lazy)

    # k larger than the candidate set must return the same full candidate list.
    small = [keys[0], keys[3], keys[5], keys[8]]
    got = lazy.nearest(query, k=20, keys=small)
    want = eager.nearest(query, k=20, keys=small)
    assert _pairs(got) == _pairs(want)
    assert _is_lazy(lazy)


@pytest.mark.parametrize("dtype", [np.float32, np.float64])
def test_lazy_filtered_batch_matches_eager_and_keeps_ownership(
    build_snapshot, dtype
):
    rng = np.random.default_rng(32)
    vectors = rng.normal(size=(10, 8)).astype(dtype)
    vectors[2] = vectors[0]
    vectors[7] = vectors[4]
    path, keys = build_snapshot(vectors, name=f"batch-{dtype.__name__}.npz")
    lazy = _load(path)
    eager = _load(path, eager=True)
    queries = [vectors[0].astype(dtype), vectors[4].astype(dtype)]
    selected = [keys[0], keys[2], keys[3], keys[4], keys[7], "missing"]
    duplicates = selected + [keys[2], keys[0]]

    for key_list in (selected, duplicates, [], ["missing"]):
        got = lazy.nearest_batch_keys(queries, k=3, keys=key_list)
        want = eager.nearest_batch_keys(queries, k=3, keys=key_list)
        assert _batch_pairs(got) == _batch_pairs(want)
        assert _is_lazy(lazy)

    got = lazy.nearest(queries[0], k=2, keys=selected)
    internal = lazy._nearest_refs(queries[0], k=2, keys=selected)
    assert _pairs(internal) == _pairs(got)
    assert _is_lazy(lazy)
    internal_batch = lazy._nearest_batch_keys_refs(
        queries, k=3, keys=selected, unique_keys=True
    )
    assert _batch_pairs(internal_batch) == _batch_pairs(
        eager.nearest_batch_keys(queries, k=3, keys=selected)
    )
    assert _is_lazy(lazy)

    public = lazy.nearest(queries[0], k=2, keys=[keys[0]])
    assert public[0].payload == eager._payload_ref(keys[0])
    public[0].payload["nested"]["values"].append(999)
    assert lazy._payload_ref(keys[0])["nested"]["values"] == [0]
    assert eager._payload_ref(keys[0])["nested"]["values"] == [0]
    assert _is_lazy(lazy)


def test_lazy_filtered_search_decodes_only_selected_rows(build_snapshot):
    rng = np.random.default_rng(33)
    vectors = rng.normal(size=(8, 8)).astype(np.float32)
    path, keys = build_snapshot(vectors, name="selected-only.npz")
    lazy = _load(path)
    eager = _load(path, eager=True)

    # A missing code outside the selected candidate set must not be touched.
    lazy._vectors._codes[6] = None
    got = lazy.nearest(vectors[1], k=3, keys=[keys[0], keys[1], keys[2]])
    want = eager.nearest(vectors[1], k=3, keys=[keys[0], keys[1], keys[2]])
    assert _pairs(got) == _pairs(want)
    assert _is_lazy(lazy)

    lazy._vectors._codes[1] = None
    with pytest.raises(ValueError, match="missing compact code for record 1"):
        lazy.nearest(vectors[0], k=2, keys=[keys[0], keys[1]])
    assert _is_lazy(lazy)
    with pytest.raises(ValueError, match="missing compact code for record 1"):
        lazy.nearest_batch_keys([vectors[0]], k=2, keys=[keys[0], keys[1]])
    assert _is_lazy(lazy)


def test_lazy_rows_at_uses_bounded_chunks(monkeypatch):
    rng = np.random.default_rng(34)
    vectors = rng.normal(size=(7, 8))
    codec = make_codec("packed-residual-e8", 8, 6, 5)
    codec.fit(vectors)
    codes = codec.encode_batch(vectors)
    expected = codec.decode_batch(codes)
    lazy = kv_module._LazyDecodedVectors(codes, codec)
    monkeypatch.setattr(lazy, "_CHUNK", 2)
    selected = [6, 1, 4, 1, 0]
    rows = lazy.rows_at(selected)
    for offset, position in enumerate(selected):
        np.testing.assert_array_equal(rows[offset], expected[position])


def test_lazy_keys_none_keeps_existing_materialization(build_snapshot):
    rng = np.random.default_rng(35)
    vectors = rng.normal(size=(5, 8)).astype(np.float32)
    path, _keys = build_snapshot(vectors, name="all-keys.npz")
    lazy = _load(path)
    batches = lazy.nearest_batch_keys([vectors[0], vectors[2]], k=2)
    assert batches[0][0].key == "k000"
    assert isinstance(lazy._vectors, list)
