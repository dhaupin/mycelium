"""T294-SQL-TSXRN: a LIMIT reaches the scan only when one row is one row.

``_scan_rows`` reads ``offset + limit`` rows when it is allowed to stop early.
That is only sound when the statement projects one output row per scanned row:
``DISTINCT``, grouping, and window frames decide the count *after* the scan, so
a limited scan can hand back fewer rows than asked for. The same flag decides
whether an ``ORDER BY`` needs a full read, which is why an ordered page over
50000 rows used to cost a full scan and a sort.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

DIALECTS = ("postgres", "mysql", "sqlite")

ROWS = [
    {
        "tenant": "t1" if index < 12 else "t2",
        "bucket": index % 4,
        "label": "z" if index < 5 else f"l{index % 3}",
    }
    for index in range(24)
]
KEYS = [f"k{index:03d}" for index in range(24)]


@pytest.fixture()
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "scan-limit.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(KEYS, [[1.0, 0.0]] * len(KEYS), ROWS)
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    try:
        yield db, catalog
    finally:
        db.close()


@pytest.mark.parametrize("dialect", DIALECTS)
def test_distinct_limit_returns_enough_rows(engine, dialect):
    db, catalog = engine
    engine_ = Engine(db, catalog, dialect=dialect)
    # The first twelve rows share one tenant, so a limited scan that dedups
    # afterwards would answer with a single row.
    assert engine_.execute("SELECT DISTINCT tenant FROM documents LIMIT 2").rows == (
        ("t1",),
        ("t2",),
    )
    assert engine_.execute(
        "SELECT DISTINCT tenant FROM documents WHERE bucket >= 0 LIMIT 2"
    ).rows == (("t1",), ("t2",))
    assert len(
        engine_.execute("SELECT DISTINCT tenant FROM documents LIMIT 1").rows
    ) == 1


@pytest.mark.parametrize("dialect", DIALECTS)
def test_distinct_order_limit_is_the_sorted_prefix(engine, dialect):
    db, catalog = engine
    engine_ = Engine(db, catalog, dialect=dialect)
    rows = engine_.execute(
        "SELECT DISTINCT label FROM documents ORDER BY label LIMIT 3"
    ).rows
    assert rows == (("l0",), ("l1",), ("l2",))
    rows = engine_.execute(
        "SELECT DISTINCT bucket FROM documents ORDER BY bucket DESC LIMIT 2"
    ).rows
    assert rows == ((3,), (2,))


@pytest.mark.parametrize("dialect", DIALECTS)
def test_group_by_limit_is_not_shortened(engine, dialect):
    db, catalog = engine
    engine_ = Engine(db, catalog, dialect=dialect)
    rows = engine_.execute(
        "SELECT bucket, count(*) AS n FROM documents GROUP BY bucket "
        "ORDER BY bucket LIMIT 2"
    ).rows
    assert rows == ((0, 6), (1, 6))


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("limit,offset", [(1, 0), (5, 0), (3, 5), (4, 20), (99, 0)])
def test_key_order_page_matches_the_full_read(engine, dialect, limit, offset):
    db, catalog = engine
    engine_ = Engine(db, catalog, dialect=dialect)
    full = [row[0] for row in engine_.execute(
        "SELECT id FROM documents ORDER BY id"
    ).rows]
    page = engine_.execute(
        f"SELECT id FROM documents ORDER BY id LIMIT {limit} OFFSET {offset}"
    ).rows
    assert [row[0] for row in page] == full[offset : offset + limit]
    descending = engine_.execute(
        f"SELECT id FROM documents ORDER BY id DESC LIMIT {limit} OFFSET {offset}"
    ).rows
    assert [row[0] for row in descending] == full[::-1][offset : offset + limit]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_key_order_page_with_a_residual_predicate(engine, dialect):
    db, catalog = engine
    engine_ = Engine(db, catalog, dialect=dialect)
    expected = [key for key, row in zip(KEYS, ROWS) if row["bucket"] == 2]
    page = engine_.execute(
        "SELECT id FROM documents WHERE bucket = 2 ORDER BY id LIMIT 3 OFFSET 1"
    ).rows
    assert [row[0] for row in page] == expected[1:4]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_key_order_page_with_an_unpushed_predicate(engine, dialect):
    db, catalog = engine
    engine_ = Engine(db, catalog, dialect=dialect)
    expected = [key for key, row in zip(KEYS, ROWS) if row["label"] == "z"]
    page = engine_.execute(
        "SELECT id FROM documents WHERE label LIKE 'z%' ORDER BY id LIMIT 2 OFFSET 1"
    ).rows
    assert [row[0] for row in page] == expected[1:3]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_second_order_key_keeps_the_full_read(engine, dialect):
    db, catalog = engine
    engine_ = Engine(db, catalog, dialect=dialect)
    rows = engine_.execute(
        "SELECT id FROM documents ORDER BY bucket, id LIMIT 3"
    ).rows
    expected = [
        key
        for key, _ in sorted(
            zip(KEYS, ROWS), key=lambda pair: (pair[1]["bucket"], pair[0])
        )
    ]
    assert [row[0] for row in rows] == expected[:3]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_plain_count_still_reads_every_row(engine, dialect):
    db, catalog = engine
    engine_ = Engine(db, catalog, dialect=dialect)
    assert engine_.execute("SELECT count(*) FROM documents").rows == ((len(KEYS),),)
    assert engine_.execute(
        "SELECT count(*) FROM documents WHERE tenant = 't2'"
    ).rows == ((12,),)


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_staged_row_is_visible_in_a_key_ordered_page(tmp_path, dialect):
    db = MyceliumDB.open(
        tmp_path / "staged.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:02d}" for index in range(6)]
    db.put_many(keys, [[1.0, 0.0]] * 6, [{"n": index} for index in range(6)])
    engine = Engine(
        db,
        Catalog.from_store(db, table="documents", key="id", vector="v"),
        dialect=dialect,
    )
    try:
        engine.execute("BEGIN")
        engine.execute(
            "INSERT INTO documents (id, v, n) VALUES ('k99', '[1.0, 0.0]', 99)"
        )
        assert [row[0] for row in engine.execute(
            "SELECT id FROM documents ORDER BY id LIMIT 3"
        ).rows] == keys[:3]
        assert [row[0] for row in engine.execute(
            "SELECT id FROM documents ORDER BY id DESC LIMIT 2"
        ).rows] == ["k99", keys[-1]]
        assert [row[0] for row in engine.execute(
            "SELECT id FROM documents WHERE n >= 4 ORDER BY id LIMIT 3"
        ).rows] == [keys[-2], keys[-1], "k99"]
        engine.execute("ROLLBACK")
        assert [row[0] for row in engine.execute(
            "SELECT id FROM documents ORDER BY id DESC LIMIT 2"
        ).rows] == [keys[-1], keys[-2]]
    finally:
        db.close()


def _counted_table(tmp_path, rows):
    """A table whose store counts the payloads it hands out."""
    db = MyceliumDB.open(
        tmp_path / f"counted{rows}.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:04d}" for index in range(rows)]
    db.put_many(
        keys,
        [[1.0, 0.0]] * rows,
        [{"n": index % 7, "m": index % 5} for index in range(rows)],
    )
    catalog = Catalog.from_store(db, table="documents", key="id", vector="v")
    reads = {"count": 0}
    store = db.store
    for name in ("_payload_ref", "payload_for_key"):
        original = getattr(store, name)

        def counting(key, _original=original):
            reads["count"] += 1
            return _original(key)

        setattr(store, name, counting)
    return db, catalog, reads, keys


@pytest.fixture()
def counted(tmp_path):
    db, catalog, reads, keys = _counted_table(tmp_path, 200)
    try:
        yield db, catalog, reads, keys
    finally:
        db.close()


@pytest.fixture()
def counted_big(tmp_path):
    db, catalog, reads, keys = _counted_table(tmp_path, 3000)
    try:
        yield db, catalog, reads, keys
    finally:
        db.close()


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("direction", ["", " DESC"])
@pytest.mark.parametrize("limit,offset", [(5, 0), (4, 3), (1, 199)])
def test_a_key_ordered_page_reads_only_the_page(
    counted, dialect, direction, limit, offset
):
    db, catalog, reads, keys = counted
    engine = Engine(db, catalog, dialect=dialect)
    reads["count"] = 0
    rows = engine.execute(
        f"SELECT id FROM documents ORDER BY id{direction} LIMIT {limit} OFFSET {offset}"
    ).rows
    expected = keys[::-1] if direction else keys
    assert [row[0] for row in rows] == expected[offset : offset + limit]
    # One payload read per row handed out, plus at most one look-ahead.
    assert reads["count"] <= offset + limit + 1


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_filtered_key_ordered_page_reads_only_matching_pages(counted, dialect):
    db, catalog, reads, keys = counted
    engine = Engine(db, catalog, dialect=dialect)
    reads["count"] = 0
    rows = engine.execute(
        "SELECT id FROM documents WHERE n = 3 ORDER BY id DESC LIMIT 4"
    ).rows
    expected = [key for key, index in zip(keys, range(200)) if index % 7 == 3][::-1]
    assert [row[0] for row in rows] == expected[:4]
    # The payload index narrows the walk, so the page stays far below 200 reads.
    assert reads["count"] <= 60


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("limit,offset", [(2, 0), (3, 4), (1, 6)])
def test_a_distinct_page_stops_when_the_set_is_full(
    counted_big, dialect, limit, offset
):
    db, catalog, reads, keys = counted_big
    engine = Engine(db, catalog, dialect=dialect)
    reads["count"] = 0
    rows = engine.execute(
        f"SELECT DISTINCT n FROM documents LIMIT {limit} OFFSET {offset}"
    ).rows
    assert [row[0] for row in rows] == list(range(7))[offset : offset + limit]
    # The scan stops once the page holds enough distinct values, so a 3,000-row
    # table is not read to answer a page of at most seven.
    assert reads["count"] <= offset + limit + 1


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_filtered_distinct_page_reads_one_chunk(counted_big, dialect):
    db, catalog, reads, keys = counted_big
    engine = Engine(db, catalog, dialect=dialect)
    reads["count"] = 0
    rows = engine.execute(
        "SELECT DISTINCT n FROM documents WHERE m = 3 LIMIT 2"
    ).rows
    assert [row[0] for row in rows] == [3, 1]
    # One chunk of matches, not the whole table.
    assert reads["count"] < 1500


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_sorted_distinct_page_still_reads_everything(counted_big, dialect):
    db, catalog, reads, keys = counted_big
    engine = Engine(db, catalog, dialect=dialect)
    reads["count"] = 0
    rows = engine.execute(
        "SELECT DISTINCT n FROM documents ORDER BY n DESC LIMIT 2"
    ).rows
    assert [row[0] for row in rows] == [6, 5]
    # A sort on a projected column needs the whole distinct set.
    assert reads["count"] >= 2000


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("order", ["ORDER BY id", "ORDER BY id DESC"])
def test_a_distinct_page_needs_the_whole_predicate(counted, dialect, order):
    """A predicate the scan cannot apply keeps it reading every match."""
    db, catalog, reads, keys = counted
    engine = Engine(db, catalog, dialect=dialect)
    sql = f"SELECT DISTINCT n FROM documents WHERE n + 1 > 2 {order} LIMIT 2"
    rows = [row[0] for row in engine.execute(sql).rows]
    full = [
        row[0]
        for row in engine.execute(sql.replace(" LIMIT 2", "")).rows
    ]
    assert rows == full[:2]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_broad_cross_field_or_page_does_not_build_a_candidate_set(
    engine, dialect, monkeypatch
):
    db, catalog = engine
    engine_ = Engine(db, catalog, dialect=dialect)

    def fail(where):
        raise AssertionError("payload_candidates materialized a key set")

    monkeypatch.setattr(db.store, "payload_candidate_count", fail)
    monkeypatch.setattr(db.store, "payload_candidates", fail)
    matched = [
        key
        for key, row in zip(KEYS, ROWS)
        if row["bucket"] > 0 or row["label"] == "z"
    ]
    rows = engine_.execute(
        "SELECT id FROM documents WHERE bucket > 0 OR label = 'z' "
        "ORDER BY id LIMIT 4"
    ).rows
    assert [row[0] for row in rows] == matched[:4]
    reverse = engine_.execute(
        "SELECT id FROM documents WHERE bucket > 0 OR label = 'z' "
        "ORDER BY id DESC LIMIT 4"
    ).rows
    assert [row[0] for row in reverse] == matched[::-1][:4]


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("suffix", ["", " ORDER BY id", " ORDER BY id DESC"])
def test_a_compound_filter_page_does_not_build_a_candidate_set(
    counted, dialect, suffix, monkeypatch
):
    db, catalog, reads, keys = counted
    engine = Engine(db, catalog, dialect=dialect)

    def fail(where):
        raise AssertionError("payload_candidates materialized a key set")

    monkeypatch.setattr(db.store, "payload_candidates", fail)
    reads["count"] = 0
    rows = engine.execute(
        f"SELECT id FROM documents WHERE n <> 3{suffix} LIMIT 4"
    ).rows
    matched = [key for index, key in enumerate(keys) if index % 7 != 3]
    expected = matched[::-1][:4] if "DESC" in suffix else matched[:4]
    assert [row[0] for row in rows] == expected
    assert reads["count"] <= 6


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("where", ["", "WHERE m = 3"])
def test_a_descending_distinct_page_takes_the_tail(counted, dialect, where):
    db, catalog, reads, keys = counted
    engine = Engine(db, catalog, dialect=dialect)
    sql = f"SELECT DISTINCT n FROM documents {where} ORDER BY id DESC LIMIT 1"
    rows = [row[0] for row in engine.execute(sql).rows]
    full = [
        row[0]
        for row in engine.execute(sql.replace(" LIMIT 1", "")).rows
    ]
    assert rows == full[:1]
    assert rows == [2 if where else 3]
