"""The count fast paths: key ranges and exact payload plans (T288-SQL)."""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def open_docs(path, rows, dim=2, dialect="postgres"):
    db = MyceliumDB.open(path, dim=dim, compact=False, auto_flush=False)
    db.put_many(
        [key for key, _body in rows],
        [[1.0, 0.0] for _ in rows],
        [{"body": body} for _key, body in rows],
    )
    engine = Engine(
        db,
        Catalog.from_store(db, table="docs", key="id", vector="embedding"),
        dialect=dialect,
    )
    return db, engine


@pytest.fixture()
def many(tmp_path):
    db, engine = open_docs(
        tmp_path / "many.npz",
        [
            (f"k{index:03d}", "odd" if index % 2 else "even")
            for index in range(100)
        ],
    )
    try:
        yield db, engine
    finally:
        db.close()


def count(sql, engine):
    return engine.execute(sql).rows[0][0]


@pytest.mark.parametrize(
    ("where", "expected"),
    [
        ("id > 'k050'", 49),
        ("id >= 'k050'", 50),
        ("id < 'k050'", 50),
        ("id <= 'k050'", 51),
        ("id BETWEEN 'k010' AND 'k019'", 10),
        ("id > 'k010' AND id < 'k020'", 9),
        ("id >= ''", 100),
        ("id > 'zzz'", 0),
        ("id > 'k050' AND id > 'k060'", 39),
        ("id BETWEEN 'k090' AND 'k010'", 0),
    ],
)
def test_key_range_count_matches_the_rows(many, where, expected):
    _db, engine = many
    assert count(f"SELECT count(*) FROM docs WHERE {where}", engine) == expected
    rows = engine.execute(
        f"SELECT id FROM docs WHERE {where} ORDER BY id"
    ).rows
    assert len(rows) == expected


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) FROM docs WHERE id > 'k050'",
        "SELECT count(1) FROM docs WHERE id BETWEEN 'k010' AND 'k019'",
        "SELECT count(id) FROM docs WHERE id < 'k050'",
    ],
)
def test_key_range_count_reads_no_rows(many, monkeypatch, sql):
    _db, engine = many
    calls = []
    original = engine._key_range_rows

    def spy(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(engine, "_key_range_rows", spy)
    engine.execute(sql)
    assert calls == []


def test_key_range_count_intersects_a_residual(many, monkeypatch):
    _db, engine = many
    calls = []
    original = engine._key_range_rows

    def spy(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(engine, "_key_range_rows", spy)
    for where, expected in (
        ("id > 'k050' AND body = 'odd'", 25),
        ("id BETWEEN 'k010' AND 'k019' AND body = 'even'", 5),
        ("id > 'k010' AND id < 'k020' AND body <> 'odd'", 4),
        ("id > 'k090' AND body IN ('odd', 'even')", 9),
        ("id > 'k090' AND body = 'missing'", 0),
    ):
        calls.clear()
        assert count(f"SELECT count(*) FROM docs WHERE {where}", engine) == (
            expected
        )
        assert calls == []
        assert len(engine.execute(f"SELECT id FROM docs WHERE {where}").rows) == (
            expected
        )


def test_key_range_count_keeps_an_untranslatable_residual(many, monkeypatch):
    _db, engine = many
    calls = []
    original = engine._key_range_rows

    def spy(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(engine, "_key_range_rows", spy)
    where = "id > 'k090' AND body LIKE 'e%'"
    rows = engine.execute(f"SELECT id FROM docs WHERE {where}").rows
    calls.clear()
    assert count(f"SELECT count(*) FROM docs WHERE {where}", engine) == len(
        rows
    )
    assert len(calls) == 1


def test_bounded_payload_count_uses_exact_range_without_key_sets(
    many, monkeypatch
):
    _db, engine = many
    engine.db.build_payload_index()
    store = engine.db.store

    def fail_plan(where):
        raise AssertionError("payload_plan materialized keys")

    monkeypatch.setattr(store, "payload_plan", fail_plan)
    range_calls = []
    original_range = store.payload_exact_count_in_range

    def spy_range(where, low, high):
        result = original_range(where, low, high)
        range_calls.append((dict(where), low, high, result))
        return result

    monkeypatch.setattr(store, "payload_exact_count_in_range", spy_range)
    for where, expected in (
        ("id > 'k050' AND body = 'odd'", 25),
        ("id BETWEEN 'k010' AND 'k019' AND body = 'even'", 5),
        ("id > 'k040' AND body = 'odd'", 30),
        ("id > 'k010' AND id < 'k020' AND body <> 'odd'", 4),
        ("id > 'k090' AND body IN ('odd', 'even')", 9),
        ("id > 'k090' AND body = 'missing'", 0),
        ("id >= '' AND body = 'odd'", 50),
    ):
        assert count(f"SELECT count(*) FROM docs WHERE {where}", engine) == (
            expected
        ), where
        rows = engine.execute(f"SELECT id FROM docs WHERE {where}").rows
        assert len(rows) == expected, where
    assert any(
        where == {"body": "odd"} and result == 30
        for where, _low, _high, result in range_calls
    )


def test_exact_payload_count_matches_the_rows(many):
    _db, engine = many
    db = engine.db
    db.build_payload_index()
    for where, expected in (
        ("body = 'odd'", 50),
        ("body <> 'odd'", 50),
        ("body <> 'missing'", 100),
        ("body <> 'odd' AND body <> 'even'", 0),
        ("body IN ('odd', 'even')", 100),
        ("body = 'odd' AND id > 'k050'", 25),
        ("body = 'missing'", 0),
    ):
        assert count(f"SELECT count(*) FROM docs WHERE {where}", engine) == (
            expected
        )
        rows = engine.execute(f"SELECT id FROM docs WHERE {where}").rows
        assert len(rows) == expected


def test_exact_payload_count_uses_the_index(many, monkeypatch):
    _db, engine = many
    engine.db.build_payload_index()
    store = engine.db.store
    calls = []
    original = store.payload_exact_count
    plans = []
    original_plan = store.payload_plan
    original_candidates = store.payload_candidates

    def spy(where):
        result = original(where)
        calls.append((dict(where), result))
        return result

    def spy_plan(where):
        plans.append(dict(where))
        return original_plan(where)

    candidate_calls = []

    def spy_candidates(where):
        candidate_calls.append(dict(where))
        return original_candidates(where)

    monkeypatch.setattr(store, "payload_exact_count", spy)
    monkeypatch.setattr(store, "payload_plan", spy_plan)
    monkeypatch.setattr(store, "payload_candidates", spy_candidates)
    assert count("SELECT count(*) FROM docs WHERE body = 'odd'", engine) == 50
    assert calls == [
        ({"body": "odd"}, 50),
        ({"body": "odd"}, 50),
    ]
    assert plans == []
    assert candidate_calls == []
    assert count("SELECT count(*) FROM docs WHERE body <> 'odd'", engine) == 50
    assert count(
        "SELECT count(*) FROM docs WHERE body IN ('odd', 'even')", engine
    ) == 100
    assert all(result is not None for _, result in calls)
    assert plans == []
    assert candidate_calls == []
    calls.clear()
    plans.clear()
    assert count(
        "SELECT count(*) FROM docs WHERE body = 'odd' AND body = 'even'",
        engine,
    ) == 0
    assert any(result is None for _, result in calls)
    assert len(plans) >= 1


def test_exact_payload_count_declines_a_conservative_plan(many, monkeypatch):
    _db, engine = many
    engine.db.build_payload_index()
    table = engine._table("docs")
    assert engine._exact_payload_count(
        table, engine.db, {"body": {"$regex": "^o"}}
    ) is None
    assert engine._exact_payload_count(
        table, engine.db, {"body": {"$in": [{"a": 1}]}}
    ) is None


def test_count_keeps_a_group_by(many):
    _db, engine = many
    rows = engine.execute(
        "SELECT body, count(*) FROM docs GROUP BY body ORDER BY body"
    ).rows
    assert rows == (("even", 50), ("odd", 50))


def test_count_keeps_a_distinct(many):
    _db, engine = many
    assert count("SELECT count(DISTINCT body) FROM docs", engine) == 2


def test_count_keeps_a_payload_column(many):
    _db, engine = many
    assert count("SELECT count(body) FROM docs", engine) == 100


def test_count_respects_the_table_prefix(tmp_path):
    db = MyceliumDB.open(tmp_path / "tables.npz", dim=2, compact=False,
                         auto_flush=False)
    engine = Engine(db, Catalog.from_store(db, table="docs", key="id",
                                          vector="embedding"))
    try:
        engine.execute(
            "CREATE TABLE alpha (id TEXT PRIMARY KEY, n INTEGER, "
            "embedding BLOB)"
        )
        engine.execute(
            "CREATE TABLE beta (id TEXT PRIMARY KEY, n INTEGER, "
            "embedding BLOB)"
        )
        for name, size in (("alpha", 5), ("beta", 3)):
            for index in range(size):
                engine.execute(
                    f"INSERT INTO {name} (id, n, embedding) "
                    f"VALUES ('{name}{index}', {index}, '[1, 0]')"
                )
        assert count("SELECT count(*) FROM alpha", engine) == 5
        assert count("SELECT count(*) FROM beta", engine) == 3
        assert count(
            "SELECT count(*) FROM alpha WHERE id > 'alpha1'", engine
        ) == 3
        assert count(
            "SELECT count(*) FROM alpha WHERE n > 1", engine
        ) == 3
        assert count(
            "SELECT count(*) FROM alpha WHERE n <> 1", engine
        ) == 4
        assert count(
            "SELECT count(*) FROM beta WHERE n <> 1", engine
        ) == 2
        assert count(
            "SELECT count(*) FROM alpha WHERE id > 'alpha1' AND n > 1",
            engine,
        ) == 3
        assert count(
            "SELECT count(*) FROM alpha WHERE id BETWEEN 'alpha1' "
            "AND 'alpha3' AND n > 1",
            engine,
        ) == 2
        assert count(
            "SELECT count(*) FROM beta WHERE id > 'beta0' AND n > 1",
            engine,
        ) == 1
    finally:
        db.close()


def test_documents_count_ignores_prefixed_keys(tmp_path):
    db = MyceliumDB.open(tmp_path / "mixed.npz", dim=2, compact=False,
                         auto_flush=False)
    db.put_many(
        ["plain1", "plain2", "alpha\x1fone"],
        [[1.0, 0.0]] * 3,
        [{"body": "x"}, {"body": "y"}, {"body": "z"}],
    )
    engine = Engine(db, Catalog.from_store(db, table="docs", key="id",
                                           vector="embedding"))
    try:
        assert count("SELECT count(*) FROM docs", engine) == 2
        assert count("SELECT count(*) FROM docs WHERE id >= ''", engine) == 2
        assert count("SELECT count(*) FROM docs WHERE id > 'plain1'", engine) == 1
        assert count("SELECT count(*) FROM docs WHERE body <> 'x'", engine) == 1
        assert count("SELECT count(*) FROM docs WHERE body <> 'missing'", engine) == 2
        assert count(
            "SELECT count(*) FROM docs WHERE id > 'plain1' AND body = 'y'",
            engine,
        ) == 1
    finally:
        db.close()


def test_count_sees_staged_transaction_rows(tmp_path):
    db = MyceliumDB.open(tmp_path / "staged.npz", dim=2, compact=False,
                         auto_flush=False)
    db.put_many(["a", "b"], [[1.0, 0.0]] * 2, [{"body": "x"}, {"body": "y"}])
    catalog = Catalog.from_store(db, table="docs", key="id",
                                 vector="embedding")
    try:
        db.build_payload_index()
        transaction = db.transaction()
        transaction.put("c", [0.0, 1.0], {"body": "x"})
        engine = Engine(transaction, catalog)
        assert count("SELECT count(*) FROM docs", engine) == 3
        assert count("SELECT count(*) FROM docs WHERE body = 'x'", engine) == 2
        assert count("SELECT count(*) FROM docs WHERE id > 'a'", engine) == 2
        transaction.rollback()
    finally:
        db.close()


def test_sql_range_routes_use_one_shared_ordered_slice(tmp_path, monkeypatch):
    db = MyceliumDB.open(
        tmp_path / "range-slice.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:03d}" for index in range(60)]
    payloads = [{"n": index, "m": index % 20} for index in range(60)]
    db.put_many(keys, [[0.0, 0.0]] * 60, payloads)
    db.build_payload_index()
    engine = Engine(
        db,
        Catalog.from_store(db, table="docs", key="id", vector=None),
        dialect="postgres",
    )

    def fail(*args, **kwargs):
        raise AssertionError("SQL range built one key set per bound")

    monkeypatch.setattr(db.store._payload_index, "ordered", fail)
    try:
        assert count(
            "SELECT count(*) FROM docs WHERE n >= 20 AND n < 40", engine
        ) == 20
        assert count(
            "SELECT count(*) FROM docs WHERE m >= 5 AND m < 10", engine
        ) == 15
        rows = engine.execute(
            "SELECT id, n, m FROM docs WHERE m >= 5 AND m < 10 "
            "ORDER BY n LIMIT 4"
        ).rows
        assert [tuple(row) for row in rows] == [
            ("k005", 5, 5),
            ("k006", 6, 6),
            ("k007", 7, 7),
            ("k008", 8, 8),
        ]
    finally:
        db.close()


def test_sql_same_field_range_count_uses_bounds_without_candidates(
    tmp_path, monkeypatch
):
    db = MyceliumDB.open(
        tmp_path / "range-count.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:03d}" for index in range(60)]
    payloads = [{"n": index, "m": index % 20} for index in range(60)]
    db.put_many(keys, [[0.0, 0.0]] * 60, payloads)
    db.build_payload_index()
    engine = Engine(
        db,
        Catalog.from_store(db, table="docs", key="id", vector=None),
        dialect="postgres",
    )
    store = db.store
    exact_calls = []
    original_count = store.payload_exact_count

    def spy_count(where):
        result = original_count(where)
        exact_calls.append((where, result))
        return result

    monkeypatch.setattr(store, "payload_exact_count", spy_count)

    def fail_keys(*args, **kwargs):
        raise AssertionError("SQL same-field range count built a candidate set")

    monkeypatch.setattr(store, "payload_plan", fail_keys)
    monkeypatch.setattr(store._payload_index, "ordered", fail_keys)
    range_calls = []
    original_range = store.payload_exact_count_in_range

    def spy_range(where, low, high):
        result = original_range(where, low, high)
        range_calls.append((where, low, high, result))
        return result

    monkeypatch.setattr(store, "payload_exact_count_in_range", spy_range)
    try:
        assert count(
            "SELECT count(*) FROM docs WHERE n >= 20 AND n < 40", engine
        ) == 20
        assert count(
            "SELECT count(*) FROM docs "
            "WHERE n >= 20 AND n < 40 AND n <> 30",
            engine,
        ) == 19
        assert count(
            "SELECT count(*) FROM docs "
            "WHERE n >= 0 AND n < 60 AND n >= 10 AND n < 50",
            engine,
        ) == 40
        assert count(
            "SELECT count(*) FROM docs WHERE m >= 5 AND m < 10", engine
        ) == 15
        assert count(
            "SELECT count(*) FROM docs WHERE id >= 'k020' AND id < 'k050' "
            "AND n >= 30 AND n < 60",
            engine,
        ) == 20
        assert any(
            where == {"$and": [{"n": {"$gte": 20}}, {"n": {"$lt": 40}}]}
            and result == 20
            for where, result in exact_calls
        )
        assert any(
            where == {"$and": [{"n": {"$gte": 30}}, {"n": {"$lt": 60}}]}
            and result == 20
            for where, _low, _high, result in range_calls
        )
    finally:
        db.close()


def test_prefixed_sql_range_count_uses_bounded_index_count(
    tmp_path, monkeypatch
):
    db = MyceliumDB.open(
        tmp_path / "prefixed-count.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(
        db,
        Catalog.from_store(db, table="docs", key="id", vector="embedding"),
        dialect="postgres",
    )
    for table in ("items", "other"):
        engine.execute(
            f"CREATE TABLE {table} (id TEXT PRIMARY KEY, price REAL, "
            "bucket TEXT, embedding BLOB)"
        )
        for index in range(30):
            engine.execute(
                f"INSERT INTO {table} (id, price, bucket, embedding) "
                f"VALUES ('r{index}', {index}, 'b{index % 3}', '[0, 0]')"
            )
    db.build_payload_index()
    store = db.store
    range_calls = []
    original_range = store.payload_exact_count_in_range

    def spy_range(where, low, high):
        result = original_range(where, low, high)
        range_calls.append((where, low, high, result))
        return result

    monkeypatch.setattr(store, "payload_exact_count_in_range", spy_range)

    def fail(*args, **kwargs):
        raise AssertionError("prefixed SQL count built a candidate set")

    monkeypatch.setattr(store, "payload_plan", fail)
    monkeypatch.setattr(store._payload_index, "ordered", fail)
    try:
        assert count(
            "SELECT count(*) FROM items WHERE price BETWEEN 10 AND 20",
            engine,
        ) == 11
        assert count(
            "SELECT count(*) FROM items WHERE price >= 10 AND price < 20",
            engine,
        ) == 10
        assert count(
            "SELECT count(*) FROM items "
            "WHERE price BETWEEN 10 AND 20 AND price <> 15",
            engine,
        ) == 10
        assert count(
            "SELECT count(*) FROM items WHERE bucket = 'b1'", engine
        ) == 10
        assert count(
            "SELECT count(*) FROM other WHERE price BETWEEN 10 AND 20",
            engine,
        ) == 11
        assert any(
            low == "items\x1f" and high == "items\x20" and result == 11
            for where, low, high, result in range_calls
        )
        assert any(
            low == "other\x1f" and high == "other\x20" and result == 11
            for where, low, high, result in range_calls
        )
    finally:
        db.close()