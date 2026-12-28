"""An ``ORDER BY`` page on a payload column answered from the ordered index.

The payload index keeps every ordered column as a sorted ``(value, key)`` list,
so ``ORDER BY n LIMIT 10`` is the first ten matches in that list and only those
rows are read. Each case here is compared with the row sort, which is what the
shortcut replaced.
"""

from __future__ import annotations

import types

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import parse
from dataclasses import replace

from mycelium_ext.adapters.sql import executor as executor_module
from mycelium_ext.adapters.sql.planner import build_select_plan

ROWS = 60

STATEMENTS = (
    "SELECT id, n FROM t ORDER BY n LIMIT 5",
    "SELECT id, n FROM t ORDER BY n DESC LIMIT 5",
    "SELECT id, n FROM t ORDER BY n LIMIT 5 OFFSET 7",
    "SELECT id, n FROM t ORDER BY n DESC LIMIT 5 OFFSET 7",
    "SELECT id, s FROM t ORDER BY s LIMIT 6",
    "SELECT id, s FROM t ORDER BY s DESC LIMIT 6",
    "SELECT id, n FROM t WHERE s = 's1' ORDER BY n LIMIT 4",
    "SELECT id, n FROM t WHERE n > 40 ORDER BY n LIMIT 4",
    "SELECT id, n FROM t WHERE n > 40 ORDER BY n DESC LIMIT 4",
    "SELECT id, n FROM t WHERE n >= 2 AND n < 4 ORDER BY n LIMIT 3",
    "SELECT id, n FROM t WHERE n > 2 AND n <= 4 ORDER BY n DESC LIMIT 3",
    "SELECT id, n FROM t WHERE n = 3 ORDER BY n LIMIT 3",
    "SELECT id, n FROM t WHERE n > 100 ORDER BY n LIMIT 3",
    "SELECT id, n FROM t WHERE n > 4 AND n < 1 ORDER BY n LIMIT 3",
    "SELECT id, n FROM t WHERE n >= 2 AND n < 4 ORDER BY n, id DESC LIMIT 3",
    "SELECT id, s FROM t WHERE s > 's1' ORDER BY s LIMIT 2",
    "SELECT id, s FROM t WHERE s <= 's1' ORDER BY s DESC LIMIT 2",
    "SELECT id, n FROM t WHERE n > 2 AND s = 's1' ORDER BY n LIMIT 3",
    "SELECT id, n FROM t WHERE n > 2 OR s = 's1' ORDER BY n LIMIT 3",
    "SELECT id, n FROM t WHERE n != 3 ORDER BY n LIMIT 3",
    "SELECT id FROM t ORDER BY n LIMIT 3 OFFSET 2",
    "SELECT id, n FROM t ORDER BY n LIMIT 1000",
    "SELECT id, n FROM t ORDER BY n",
    "SELECT id, n FROM t ORDER BY n, s LIMIT 5",
    "SELECT id, n FROM t ORDER BY n, id LIMIT 5",
    "SELECT id, n FROM t ORDER BY n DESC, id DESC LIMIT 5",
    "SELECT id, n FROM t ORDER BY n, id DESC LIMIT 5",
    "SELECT id, n FROM t ORDER BY n DESC, id LIMIT 5",
    "SELECT id, n FROM t ORDER BY n, id LIMIT 4 OFFSET 3",
    "SELECT id, s FROM t ORDER BY s, id DESC LIMIT 4",
    "SELECT id, n FROM t ORDER BY n, id",
    "SELECT id, n FROM t ORDER BY n + 0 LIMIT 5",
    "SELECT id, n FROM t ORDER BY id DESC LIMIT 5",
    "SELECT id FROM t ORDER BY n LIMIT 0",
)


def build(path, rows=ROWS, index=True):
    db = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    keys = [f"k{number:03d}" for number in range(rows)]
    vectors = [[1, 0, 0, 0]] * rows
    payloads = []
    for number in range(rows):
        if number % 7 == 0:
            payloads.append({"s": None})
            continue
        payloads.append({"n": number % 5, "s": f"s{number % 3}"})
    db.put_many(keys, vectors, payloads)
    if index:
        db.build_payload_index()
    catalog = Catalog.from_store(db, table="t", key="id", vector="v")
    return db, catalog


def answer(db, catalog, dialect, sql):
    engine = Engine(db, catalog, dialect=dialect)
    return [tuple(row) for row in engine.execute(sql).rows]


def sorted_answer(db, catalog, dialect, sql):
    engine = Engine(db, catalog, dialect=dialect)
    engine._order_index_rows = lambda *args, **kwargs: None
    return [tuple(row) for row in engine.execute(sql).rows]


def superset_answer(db, catalog, dialect, sql):
    """The same statement with the partial AND filter switched off."""
    original = executor_module.build_select_plan

    def without_partial(*args, **kwargs):
        return replace(original(*args, **kwargs), where_partial=None)

    executor_module.build_select_plan = without_partial
    try:
        return answer(db, catalog, dialect, sql)
    finally:
        executor_module.build_select_plan = original


# A pushable conjunct plus one that cannot translate, so the scan narrows to a
# superset and the compiled predicate still guards every row.
PARTIAL_STATEMENTS = (
    "SELECT id, n FROM t WHERE n = 2 AND n + 0 > 0 ORDER BY n LIMIT 4",
    "SELECT id, n FROM t WHERE s = 's1' AND n + 0 >= 0 ORDER BY n DESC LIMIT 4 OFFSET 2",
    "SELECT DISTINCT s FROM t WHERE n = 4 AND n + 0 > 0 ORDER BY s LIMIT 2",
    "SELECT count(*) FROM t WHERE s = 's2' AND n + 0 > 0",
    "SELECT id FROM t WHERE s = 's1' AND n + 0 > 0 ORDER BY id DESC LIMIT 3",
    "SELECT id, n FROM t WHERE n + 0 > 1 AND s = 's0' ORDER BY n, id LIMIT 5",
)


NULL_ORDER_STATEMENTS = (
    "SELECT id, n FROM t ORDER BY n NULLS FIRST LIMIT 4",
    "SELECT id, n FROM t ORDER BY n NULLS LAST LIMIT 4",
)


@pytest.mark.parametrize("dialect", ["postgres", "mysql", "sqlite"])
@pytest.mark.parametrize("sql", STATEMENTS)
def test_the_page_matches_the_row_sort(tmp_path, dialect, sql):
    db, catalog = build(tmp_path / f"{dialect}.npz")
    try:
        assert answer(db, catalog, dialect, sql) == sorted_answer(
            db, catalog, dialect, sql
        )
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["postgres", "mysql", "sqlite"])
@pytest.mark.parametrize("sql", PARTIAL_STATEMENTS)
def test_a_partial_filter_scan_matches_both_full_answers(tmp_path, dialect, sql):
    db, catalog = build(tmp_path / f"partial-{dialect}.npz")
    try:
        expected = sorted_answer(db, catalog, dialect, sql)
        assert answer(db, catalog, dialect, sql) == expected
        assert superset_answer(db, catalog, dialect, sql) == expected
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["postgres", "mysql", "sqlite"])
@pytest.mark.parametrize("sql", NULL_ORDER_STATEMENTS)
def test_explicit_null_order_matches_the_row_sort(tmp_path, dialect, sql):
    if dialect == "mysql":
        # MySQL has no NULLS FIRST/LAST; add it to the MySQL dialect to run this.
        pytest.skip("mysql has no NULLS FIRST/LAST syntax")
    db, catalog = build(tmp_path / f"nulls-{dialect}.npz")
    try:
        assert answer(db, catalog, dialect, sql) == sorted_answer(
            db, catalog, dialect, sql
        )
    finally:
        db.close()


def test_ties_keep_key_order_in_both_directions(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "ties.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{number:03d}" for number in range(ROWS)]
    db.put_many(
        keys, [[1, 0, 0, 0]] * ROWS, [{"n": number % 5} for number in range(ROWS)]
    )
    db.build_payload_index()
    catalog = Catalog.from_store(db, table="t", key="id", vector="v")
    try:
        ascending = answer(
            db, catalog, "postgres", "SELECT id, n FROM t ORDER BY n LIMIT 6"
        )
        descending = answer(
            db, catalog, "postgres", "SELECT id, n FROM t ORDER BY n DESC LIMIT 6"
        )
    finally:
        db.close()
    assert [row[1] for row in ascending] == [0, 0, 0, 0, 0, 0]
    assert [row[0] for row in ascending] == sorted(row[0] for row in ascending)
    assert [row[1] for row in descending] == [4, 4, 4, 4, 4, 4]
    assert [row[0] for row in descending] == sorted(row[0] for row in descending)


def test_nulls_follow_the_dialect(tmp_path):
    db, catalog = build(tmp_path / "nulls.npz")
    try:
        postgres = answer(
            db, catalog, "postgres", "SELECT id, n FROM t ORDER BY n LIMIT 3"
        )
        mysql = answer(db, catalog, "mysql", "SELECT id, n FROM t ORDER BY n LIMIT 3")
    finally:
        db.close()
    assert postgres[0][1] == 0
    assert mysql[0][1] is None


def test_an_unindexed_store_keeps_the_sort(tmp_path):
    db, catalog = build(tmp_path / "noindex.npz", index=False)
    try:
        sql = "SELECT id, n FROM t ORDER BY n LIMIT 5"
        assert answer(db, catalog, "postgres", sql) == sorted_answer(
            db, catalog, "postgres", sql
        )
    finally:
        db.close()


def test_an_unknown_column_keeps_the_sort(tmp_path):
    db, catalog = build(tmp_path / "unknown.npz")
    try:
        engine = Engine(db, catalog, dialect="postgres")
        calls = []
        original = engine._order_index_rows

        def traced(*args, **kwargs):
            calls.append(1)
            return original(*args, **kwargs)

        engine._order_index_rows = traced
        rows = engine.execute("SELECT id, n FROM t ORDER BY id LIMIT 3").rows
    finally:
        db.close()
    assert len(rows) == 3
    assert not calls


def test_the_page_reads_only_the_rows_it_returns(tmp_path):
    db, catalog = build(tmp_path / "reads.npz")
    try:
        engine = Engine(db, catalog, dialect="postgres")
        reads = []
        original = db._get_many_refs
        original_payloads = db._payload_refs

        def traced(keys):
            reads.append(len(list(keys)))
            return original(list(keys))

        def traced_payloads(keys):
            reads.append(len(list(keys)))
            return original_payloads(list(keys))

        db._get_many_refs = traced
        db._payload_refs = traced_payloads
        rows = engine.execute(
            "SELECT id, n FROM t ORDER BY n LIMIT 4"
        ).rows
    finally:
        db.close()
    assert len(rows) == 4
    assert reads and reads[0] <= 4


def test_a_staged_overlay_keeps_the_sort(tmp_path):
    """A transaction overlay stages rows the store index cannot see."""
    db, catalog = build(tmp_path / "overlay.npz")
    try:
        engine = Engine(db, catalog, dialect="postgres")
        table = engine._table("t")
        statement = parse(
            "SELECT id, n FROM t ORDER BY n LIMIT 3", engine.adapter
        )
        plan = build_select_plan(
            db, statement, {}, table, 3, 0, engine.budget, engine.adapter
        )
        overlay = types.SimpleNamespace(store=db.store)
        assert (
            engine._order_index_rows(
                statement,
                table,
                overlay,
                plan,
                {},
                alias=None,
                include_vectors=False,
                fill_columns=True,
                limit=3,
                offset=0,
            )
            is None
        )
    finally:
        db.close()


@pytest.mark.parametrize(
    "sql",
    (
        "SELECT id, n FROM t ORDER BY n, id LIMIT 6",
        "SELECT id, n FROM t ORDER BY n DESC, id DESC LIMIT 6",
        "SELECT id, n FROM t ORDER BY n, id DESC LIMIT 6",
        "SELECT id, n FROM t ORDER BY n DESC, id LIMIT 6",
    ),
)
def test_the_key_tiebreak_follows_its_direction(tmp_path, sql):
    db = MyceliumDB.open(
        tmp_path / "tiebreak.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{number:03d}" for number in range(ROWS)]
    db.put_many(
        keys, [[1, 0, 0, 0]] * ROWS, [{"n": number % 5} for number in range(ROWS)]
    )
    db.build_payload_index()
    catalog = Catalog.from_store(db, table="t", key="id", vector="v")
    try:
        rows = answer(db, catalog, "postgres", sql)
        expected = sorted_answer(db, catalog, "postgres", sql)
    finally:
        db.close()
    assert rows == expected
    value_direction = -1 if "n DESC" in sql else 1
    key_direction = -1 if "id DESC" in sql else 1
    pairs = [(value_direction * row[1], key_direction * int(row[0][1:])) for row in rows]
    assert pairs == sorted(pairs)


def test_a_declared_integer_key_keeps_the_sort(tmp_path):
    """A storage key is text, so an integer key order is not the store order."""
    db = MyceliumDB.open(
        tmp_path / "intkey.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db)
    engine = Engine(db, catalog, dialect="sqlite")
    try:
        engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, n INTEGER)")
        for key in (2, 10, 1, 9):
            engine.execute(f"INSERT INTO t (id, n) VALUES ({key}, {key % 3})")
        rows = []
        for sql in (
            "SELECT id, n FROM t ORDER BY n, id LIMIT 2",
            "SELECT id, n FROM t ORDER BY n DESC, id LIMIT 3",
        ):
            fast = engine.execute(sql)
            original = engine._order_index_rows
            engine._order_index_rows = lambda *args, **kwargs: None
            try:
                expected = engine.execute(sql)
            finally:
                engine._order_index_rows = original
            assert fast.rows == expected.rows
            rows.append([tuple(row) for row in fast.rows])
    finally:
        db.close()
    assert rows[0] == [(9, 0), (1, 1)]
    assert rows[1] == [(2, 2), (1, 1), (10, 1)]


def test_a_range_starts_the_walk_at_its_first_value(tmp_path):
    """A range on the ordering column skips the values before it."""
    db, catalog = build(tmp_path / "bounds.npz")
    try:
        engine = Engine(db, catalog, dialect="postgres")
        table = engine._table("t")
        statement = engine._parse_cached(
            "SELECT id, n FROM t WHERE n >= 2 ORDER BY n LIMIT 2"
        )
        plan = build_select_plan(
            db, statement, {}, table, 2, 0, engine.budget, engine.adapter
        )
        reads = []
        original = db._get_many_refs

        def traced(keys):
            reads.append(list(keys))
            return original(keys)

        db._get_many_refs = traced
        rows = engine._order_index_rows(
            statement,
            table,
            db,
            plan,
            {},
            alias=None,
            include_vectors=False,
            fill_columns=True,
            limit=2,
            offset=0,
        )
    finally:
        db.close()
    assert [row["n"] for row in rows] == [2, 2]
    assert reads == [["k002", "k012"]]


@pytest.mark.parametrize(
    "where, expected",
    (
        ({"n": {"$gt": 3}}, (3, False, None, True)),
        ({"n": {"$gte": 3}}, (3, True, None, True)),
        ({"n": {"$lt": 3}}, (None, True, 3, False)),
        ({"n": {"$lte": 3}}, (None, True, 3, True)),
        ({"n": {"$eq": 3}}, (3, True, 3, True)),
        ({"n": {"$gte": 1, "$lte": 3}}, (1, True, 3, True)),
        ({"$and": [{"n": {"$gte": 1}}, {"n": {"$lt": 3}}]}, (1, True, 3, False)),
    ),
)
def test_the_range_bounds_are_read_from_the_filter(tmp_path, where, expected):
    db, catalog = build(tmp_path / "bounds-unit.npz")
    try:
        engine = Engine(db, catalog, dialect="postgres")
        assert engine._ordered_range_bounds(where, "n", "number") == expected
    finally:
        db.close()


@pytest.mark.parametrize(
    "where",
    (
        {"s": {"$gt": "a"}},
        {"n": {"$gt": 1}, "s": {"$eq": "a"}},
        {"$and": [{"n": {"$gt": 1}}, {"s": {"$eq": "a"}}]},
        {"$or": [{"n": {"$gt": 1}}]},
        {"n": {"$ne": 1}},
        {"n": {"$in": [1, 2]}},
        {"n": {"$gt": "a"}},
        {"n": {"$gt": True}},
        {"n": {"$exists": True}},
    ),
)
def test_a_filter_the_bounds_cannot_cover_keeps_the_candidates(tmp_path, where):
    db, catalog = build(tmp_path / "bounds-refuse.npz")
    try:
        engine = Engine(db, catalog, dialect="postgres")
        assert engine._ordered_range_bounds(where, "n", "number") is None
    finally:
        db.close()


def test_two_declared_tables_do_not_share_an_ordered_page(tmp_path):
    """A table prefix keeps another table's index entries out of the walk."""
    db = MyceliumDB.open(
        tmp_path / "two-tables.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db)
    engine = Engine(db, catalog, dialect="sqlite")
    try:
        engine.execute("CREATE TABLE a (id INTEGER PRIMARY KEY, n INTEGER)")
        engine.execute("CREATE TABLE b (id INTEGER PRIMARY KEY, n INTEGER)")
        for key in (1, 2, 3, 4):
            engine.execute(f"INSERT INTO a (id, n) VALUES ({key}, {key})")
            engine.execute(f"INSERT INTO b (id, n) VALUES ({key}, {key * 100})")
        assert engine.execute(
            "SELECT id, n FROM a ORDER BY n LIMIT 2"
        ).rows == ((1, 1), (2, 2))
        assert engine.execute(
            "SELECT id, n FROM b ORDER BY n DESC LIMIT 2"
        ).rows == ((4, 400), (3, 300))
    finally:
        db.close()


OFFSET_READ_STATEMENTS = (
    "SELECT id, n FROM t ORDER BY n LIMIT 4 OFFSET 5",
    "SELECT id, n FROM t ORDER BY n DESC LIMIT 4 OFFSET 5",
    "SELECT id, n FROM t WHERE s = 's1' ORDER BY n LIMIT 3 OFFSET 2",
    "SELECT id, n FROM t WHERE n > 1 ORDER BY n LIMIT 3 OFFSET 2",
    "SELECT id, n FROM t ORDER BY n, id LIMIT 3 OFFSET 4",
    "SELECT id, n FROM t ORDER BY n DESC, id DESC LIMIT 3 OFFSET 4",
    "SELECT id, n FROM t ORDER BY n, id DESC LIMIT 3 OFFSET 4",
    "SELECT id, n FROM t ORDER BY n DESC, id LIMIT 3 OFFSET 4",
)


def _answer_with_reads(db, catalog, dialect, sql):
    expected = sorted_answer(db, catalog, dialect, sql)
    engine = Engine(db, catalog, dialect=dialect)
    reads = []
    original = db._get_many_refs
    original_payloads = db._payload_refs

    def traced(keys):
        batch = list(keys)
        reads.append(batch)
        return original(batch)

    def traced_payloads(keys):
        batch = list(keys)
        reads.append(batch)
        return original_payloads(batch)

    db._get_many_refs = traced
    db._payload_refs = traced_payloads
    try:
        rows = [tuple(row) for row in engine.execute(sql).rows]
    finally:
        db._get_many_refs = original
        db._payload_refs = original_payloads
    return rows, expected, reads


@pytest.mark.parametrize("dialect", ["postgres", "mysql", "sqlite"])
@pytest.mark.parametrize("sql", OFFSET_READ_STATEMENTS)
def test_an_offset_page_reads_only_the_rows_it_returns(
    tmp_path, dialect, sql
):
    db, catalog = build(tmp_path / f"offset-reads-{dialect}.npz")
    try:
        rows, expected, reads = _answer_with_reads(
            db, catalog, dialect, sql
        )
    finally:
        db.close()
    assert rows == expected
    assert len(reads) <= 1
    if reads:
        assert reads[0] == [row[0] for row in rows]


@pytest.mark.parametrize("dialect", ["postgres", "sqlite"])
@pytest.mark.parametrize(
    "sql",
    (
        "SELECT id, n FROM t ORDER BY n NULLS FIRST LIMIT 3 OFFSET 2",
        "SELECT id, n FROM t ORDER BY n NULLS LAST LIMIT 3 OFFSET 2",
    ),
)
def test_an_explicit_null_offset_page_reads_only_the_page(
    tmp_path, dialect, sql
):
    db, catalog = build(tmp_path / f"offset-nulls-{dialect}.npz")
    try:
        rows, expected, reads = _answer_with_reads(
            db, catalog, dialect, sql
        )
    finally:
        db.close()
    assert rows == expected
    assert len(reads) == 1
    assert reads[0] == [row[0] for row in rows]


def test_a_zero_limit_offset_page_reads_no_rows(tmp_path):
    db, catalog = build(tmp_path / "offset-zero.npz")
    try:
        engine = Engine(db, catalog, dialect="postgres")
        reads = []
        original = db._get_many_refs

        def traced(keys):
            reads.append(list(keys))
            return original(keys)

        db._get_many_refs = traced
        rows = engine.execute(
            "SELECT id, n FROM t ORDER BY n LIMIT 0 OFFSET 5"
        ).rows
    finally:
        db.close()
    assert rows == ()
    assert reads == []


def _prefixed_items(path, rows=120, qty_values=4):
    """An integer-keyed, prefixed table, which is where the tie bug lived.

    The index stores ``items\x1f<id>``; a tiebreak that parses the whole key as
    an integer fails silently and leaves the run in index order.
    """
    from mycelium_ext.connectors import get_connector

    session = get_connector("embedded").connect(path, dim=4)
    session.execute(
        "CREATE TABLE items (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "qty INTEGER NOT NULL, price REAL NOT NULL)"
    )
    params = []
    for number in range(rows):
        params.extend([number, number % qty_values, float(number % 10)])
    group = "(?, ?, ?)"
    session.execute(
        "INSERT INTO items (id, qty, price) VALUES " + ", ".join([group] * rows),
        params=params,
    )
    session.execute("CREATE INDEX items_qty_idx ON items (qty)")
    session.execute("CREATE INDEX items_price_idx ON items (price)")
    return session


TIE_STATEMENTS = (
    "SELECT id, qty FROM items ORDER BY qty DESC, id DESC LIMIT 10",
    "SELECT id, qty FROM items ORDER BY qty DESC, id ASC LIMIT 10",
    "SELECT id, qty FROM items ORDER BY qty ASC, id DESC LIMIT 10",
    "SELECT id, qty FROM items ORDER BY qty ASC, id ASC LIMIT 10",
    "SELECT id, qty FROM items ORDER BY qty DESC, id DESC LIMIT 10 OFFSET 25",
    "SELECT id, price FROM items ORDER BY price DESC, id DESC LIMIT 10",
    "SELECT id, price FROM items ORDER BY price ASC, id ASC LIMIT 10",
)


@pytest.mark.parametrize("sql", TIE_STATEMENTS)
def test_integer_tiebreak_orders_numerically_behind_a_table_prefix(tmp_path, sql):
    session = _prefixed_items(tmp_path / "prefixed.npz")
    try:
        engine = session.engine
        rows = [tuple(row) for row in engine.execute(sql).rows]
        engine._order_index_rows = lambda *args, **kwargs: None
        sorted_rows = [tuple(row) for row in engine.execute(sql).rows]
    finally:
        session.close()
    assert rows == sorted_rows
    assert len(rows) == 10


def test_integer_tiebreak_picks_the_highest_ids(tmp_path):
    session = _prefixed_items(tmp_path / "highest.npz")
    try:
        rows = session.execute(
            "SELECT id, qty FROM items ORDER BY qty DESC, id DESC LIMIT 10"
        ).rows
    finally:
        session.close()
    # qty = 3 holds ids 3, 7, 11, ...; the ten largest are the answer.
    assert [row[0] for row in rows] == [119, 115, 111, 107, 103, 99, 95, 91, 87, 83]
    assert {row[1] for row in rows} == {3}


def test_an_ordered_page_without_a_range_predicate_skips_the_null_group(tmp_path):
    session = _prefixed_items(tmp_path / "norange.npz")
    try:
        engine = session.engine
        store = engine.db.store
        index = store._payload_index
        # Every key carries a non-null price, so there is no null group to
        # order and the walk must not build the missing-key set.
        assert len(index._exists["price"]) == len(index._keys)
        rows = engine.execute(
            "SELECT id, price FROM items ORDER BY price DESC LIMIT 3"
        ).rows
    finally:
        session.close()
    assert [row[1] for row in rows] == [9.0, 9.0, 9.0]


@pytest.mark.parametrize("dialect", ["postgres", "mysql", "sqlite"])
@pytest.mark.parametrize("sql", TIE_STATEMENTS)
def test_the_compiled_page_matches_the_general_path(tmp_path, dialect, sql):
    """The compile-once page must answer exactly what the generic path does."""
    session = _prefixed_items(tmp_path / f"compiled-{dialect}.npz")
    try:
        engine = session.engine
        engine.adapter = engine.adapter
        fast = [tuple(row) for row in engine.execute(sql).rows]
        saved = engine._order_limit_select
        engine._order_limit_select = lambda *args, **kwargs: None
        general = [tuple(row) for row in engine.execute(sql).rows]
        engine._order_limit_select = saved
    finally:
        session.close()
    assert fast == general


def test_the_compiled_page_narrows_the_row_to_the_projection(tmp_path):
    session = _prefixed_items(tmp_path / "narrow.npz")
    try:
        engine = session.engine
        plan = engine._order_limit_select(
            parse("SELECT id FROM items ORDER BY qty LIMIT 3"), ()
        )
        wide = engine._order_limit_select(
            parse("SELECT id, qty + 0 FROM items ORDER BY qty LIMIT 3"), ()
        )
    finally:
        session.close()
    assert plan is not None and plan.needed == frozenset({"id"})
    # A computed column keeps the general path: the engine cannot see what the
    # expression reads, so it does not compile the projection.
    assert wide is None


@pytest.mark.parametrize(
    "sql",
    (
        "SELECT id FROM items ORDER BY qty DESC, id DESC LIMIT 4",
        "SELECT * FROM items ORDER BY qty ASC, id ASC LIMIT 4",
        "SELECT price, id FROM items ORDER BY qty DESC, id DESC LIMIT 4",
        "SELECT id, qty + 0 FROM items ORDER BY qty DESC, id DESC LIMIT 4",
    ),
)
def test_a_narrowed_projection_still_matches_the_row_sort(tmp_path, sql):
    session = _prefixed_items(tmp_path / "narrow2.npz")
    try:
        engine = session.engine
        rows = [tuple(row) for row in engine.execute(sql).rows]
        saved = engine._order_limit_select
        engine._order_limit_select = lambda *args, **kwargs: None
        engine._order_index_rows = lambda *args, **kwargs: None
        expected = [tuple(row) for row in engine.execute(sql).rows]
        engine._order_limit_select = saved
    finally:
        session.close()
    assert rows == expected


def test_a_large_tie_group_answers_a_small_page(tmp_path):
    """A low-cardinality column must not sort its whole tie group to page."""
    session = _prefixed_items(tmp_path / "ties-group.npz", rows=400, qty_values=2)
    try:
        engine = session.engine
        rows = [tuple(row) for row in engine.execute(
            "SELECT id, qty FROM items ORDER BY qty DESC, id DESC LIMIT 5"
        ).rows]
        saved = engine._order_limit_select
        engine._order_limit_select = lambda *args, **kwargs: None
        expected = [tuple(row) for row in engine.execute(
            "SELECT id, qty FROM items ORDER BY qty DESC, id DESC LIMIT 5"
        ).rows]
        engine._order_limit_select = saved
    finally:
        session.close()
    assert rows == expected
    # qty = 1 holds every odd id; the five largest are the answer.
    assert [row[0] for row in rows] == [399, 397, 395, 393, 391]
