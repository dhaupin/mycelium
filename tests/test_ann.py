"""The IVF index: recall against exact search, and a full probe equals exact."""

import numpy as np

from mycelium import IvfIndex, MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog


def _db(tmp_path, rows=1200, dim=16, seed=3):
    rng = np.random.default_rng(seed)
    db = MyceliumDB.open(
        tmp_path / "ann.npz",
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    vectors = rng.normal(size=(rows, dim))
    for i in range(rows):
        db.put("v%04d" % i, vectors[i], {"i": i})
    db.flush()
    return db, vectors


def test_full_probe_matches_exact_search(tmp_path):
    db, vectors = _db(tmp_path)
    try:
        index = IvfIndex.from_db(db, nlist=16, nprobe=16)
        query = vectors[0] + 0.01
        exact = db.search(query, k=10)
        approximate = index.search_keys(query, k=10, nprobe=16)
        assert [key for key, _ in approximate] == [hit.key for hit in exact]
    finally:
        db.close()


def test_recall_at_ten_is_high(tmp_path):
    db, vectors = _db(tmp_path)
    try:
        index = IvfIndex.from_db(db, nlist=16, nprobe=8)
        recall = 0
        queries = 60
        for i in range(queries):
            query = vectors[i]
            exact = {hit.key for hit in db.search(query, k=10)}
            approximate = {key for key, _ in index.search_keys(query, k=10)}
            recall += len(exact & approximate) / 10
        assert recall / queries >= 0.9
    finally:
        db.close()


def test_index_records_keys_in_row_order(tmp_path):
    db, vectors = _db(tmp_path, rows=200)
    try:
        index = IvfIndex.from_db(db, nlist=8)
        assert index.keys[:3] == ["v0000", "v0001", "v0002"]
        assert len(index.lists) == 8
    finally:
        db.close()
