import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.filters import compile_where


@pytest.mark.parametrize(
    "where",
    [
        {"bucket": 1},
        {"score": {"$gte": 50}},
        {"$or": [{"bucket": 0}, {"label": "x1"}]},
        {"$and": [{"bucket": 1}, {"score": {"$gte": 100}}]},
        {"bucket": {"$ne": 1}},
        {"bucket": {"$in": [0, 2]}},
        {"bucket": {"$nin": [1]}},
        {"score": {"$gte": 50, "$lt": 150}},
        {"$and": [{"bucket": 1}, {"score": {"$exists": True}}]},
        {"$or": [{"bucket": 0}, {"bucket": 2}]},
        {"$or": [{"bucket": 1}, {"score": {"$gt": True}}]},
    ],
)
def test_filtered_search_matches_brute_force(tmp_path, where):
    rng = np.random.default_rng(17)
    count, dim = 240, 8
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    keys = [f"k{index:03d}" for index in range(count)]
    payloads = [
        {
            "bucket": index % 3,
            "score": index,
            "label": f"x{index % 4}",
        }
        for index in range(count)
    ]
    queries = rng.normal(size=(6, dim)).astype(np.float32)
    predicate = compile_where(where)
    k = 7
    with MyceliumDB.open(
        tmp_path / "db.npz", dim=dim, index="flat", auto_flush=False
    ) as db:
        db.put_many(keys, vectors, payloads)
        matches = [
            index for index, payload in enumerate(payloads) if predicate(payload)
        ]
        expected = []
        for query in queries:
            query64 = query.astype(np.float64)
            ranked = sorted(
                (
                    float(np.sum((vectors[index].astype(np.float64) - query64) ** 2)),
                    index,
                )
                for index in matches
            )
            expected.append([(keys[index], distance) for distance, index in ranked[:k]])
        single = [db.search(query, k=k, where=where) for query in queries]
        batch = db.search_batch(queries, k=k, where=where)
        for rows in (single, batch):
            for matches_row, expected_row in zip(rows, expected):
                assert [match.key for match in matches_row] == [
                    key for key, _ in expected_row
                ]
                assert all(
                    np.isclose(match.distance, distance, rtol=1e-5, atol=1e-5)
                    for match, (_, distance) in zip(matches_row, expected_row)
                )
                assert all(
                    predicate(match.payload) for match in matches_row
                )
        assert db.search(queries[0], k=k, where={"bucket": 99}) == []
        assert db.search_batch(queries, k=k, where={"bucket": 99}) == [
            [] for _ in queries
        ]
