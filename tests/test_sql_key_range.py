"""SQL key ranges: a comparison on a one-column text key seeks the storage key."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def open_docs(path, dialect="sqlite", rows=None):
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    engine.execute(
        "CREATE TABLE docs (id TEXT PRIMARY KEY, body TEXT, embedding BLOB)"
    )
    for key, body in rows or (
        ("a", "one"),
        ("b", "two"),
        ("c", "three"),
        ("d", "four"),
    ):
        engine.execute(
            "INSERT INTO docs (id, body, embedding) VALUES (?, ?, '[1,0]')",
            [key, body],
        )
    return db, engine


@pytest.fixture()
def docs(tmp_path):
    db, engine = open_docs(tmp_path / "range.npz")
    try:
        yield db, engine
    finally:
        db.close()


def count_range_calls(engine, monkeypatch):
    """Count the statements that took the key-range path."""
    calls = []
    original = engine._key_range_rows

    def spy(*args, **kwargs):
        rows = original(*args, **kwargs)
        calls.append(rows)
        return rows

    monkeypatch.setattr(engine, "_key_range_rows", spy)
    return calls


@pytest.mark.parametrize(
    ("where", "expected"),
    [
        ("id > 'b'", ("c", "d")),
        ("id >= 'b'", ("b", "c", "d")),
        ("id < 'c'", ("a", "b")),
        ("id <= 'c'", ("a", "b", "c")),
        ("id > 'a'", ("b", "c", "d")),
        ("id < 'a'", ()),
        ("id > 'd'", ()),
        ("id BETWEEN 'b' AND 'c'", ("b", "c")),
        ("id BETWEEN 'a' AND 'a'", ("a",)),
        ("id BETWEEN 'd' AND 'a'", ()),
        ("id > 'b' AND id < 'd'", ("c",)),
        ("id >= 'b' AND id <= 'c'", ("b", "c")),
        ("id >= 'c' AND id > 'b'", ("c", "d")),
        ("id > 'b' AND id > 'c'", ("d",)),
        ("id < 'd' AND id < 'c'", ("a", "b")),
        ("id > 'a' AND id < 'b'", ()),
        ("'b' < id", ("c", "d")),
        ("'b' >= id", ("a", "b")),
        ("'c' > id", ("a", "b")),
        ("'c' <= id", ("c", "d")),
        ("id > NULL", ()),
        ("id >= NULL", ()),
        ("id < NULL", ()),
        ("id BETWEEN NULL AND 'c'", ()),
        ("id BETWEEN 'a' AND NULL", ()),
    ],
)
def test_text_key_range_matches_the_scan(docs, where, expected):
    _db, engine = docs
    assert engine.execute(
        f"SELECT id FROM docs WHERE {where} ORDER BY id"
    ).rows == tuple((key,) for key in expected)
    assert engine.execute(
        f"SELECT count(*) FROM docs WHERE {where}"
    ).rows == ((len(expected),),)


def test_range_keeps_a_tighter_equality(docs):
    _db, engine = docs
    assert engine.execute(
        "SELECT id FROM docs WHERE id = 'b' AND id > 'a'"
    ).rows == (("b",),)
    assert engine.execute(
        "SELECT id FROM docs WHERE id > 'a' AND id = 'b'"
    ).rows == (("b",),)


def test_range_keeps_a_tighter_pattern(docs):
    _db, engine = docs
    assert engine.execute(
        "SELECT id FROM docs WHERE id LIKE 'a%' AND id > 'a'"
    ).rows == ()


@pytest.fixture()
def many(tmp_path):
    db, engine = open_docs(
        tmp_path / "many.npz",
        rows=[(f"k{index:03d}", f"n{index}") for index in range(100)],
    )
    try:
        yield db, engine
    finally:
        db.close()


def test_range_reads_the_named_rows(many, monkeypatch):
    _db, engine = many
    calls = count_range_calls(engine, monkeypatch)
    assert engine.execute(
        "SELECT id FROM docs WHERE id > 'k096' ORDER BY id"
    ).rows == (("k097",), ("k098",), ("k099",))
    assert [
        (row["id"], row["body"]) for row in calls[0]
    ] == [("k097", "n97"), ("k098", "n98"), ("k099", "n99")]


def test_range_count_reads_no_rows(many, monkeypatch):
    _db, engine = many
    calls = count_range_calls(engine, monkeypatch)
    assert engine.execute(
        "SELECT count(*) FROM docs WHERE id >= ''"
    ).rows == ((100,),)
    assert engine.execute(
        "SELECT count(*) FROM docs WHERE id > 'k025'"
    ).rows == ((74,),)
    assert engine.execute(
        "SELECT count(*) FROM docs WHERE id > 'k090'"
    ).rows == ((9,),)
    assert engine.execute(
        "SELECT count(id) FROM docs WHERE id BETWEEN 'k010' AND 'k019'"
    ).rows == ((10,),)
    assert calls == []


def test_range_count_keeps_an_untranslatable_residual(many, monkeypatch):
    _db, engine = many
    calls = count_range_calls(engine, monkeypatch)
    assert engine.execute(
        "SELECT count(*) FROM docs WHERE id > 'k090' AND body LIKE 'n9%'"
    ).rows == ((9,),)
    assert calls[-1] is not None


def test_wide_range_keeps_the_scan_for_rows(many, monkeypatch):
    _db, engine = many
    calls = count_range_calls(engine, monkeypatch)
    assert engine.execute(
        "SELECT id FROM docs WHERE id >= '' ORDER BY id"
    ).rows[0] == ("k000",)
    assert calls == [None]
    assert len(
        engine.execute("SELECT id FROM docs WHERE id > 'k025'").rows
    ) == 74
    assert calls[-1] is None
    assert engine.execute(
        "SELECT id FROM docs WHERE id > 'k090' ORDER BY id"
    ).rows == (("k091",), ("k092",), ("k093",), ("k094",), ("k095",),
               ("k096",), ("k097",), ("k098",), ("k099",))
    assert calls[-1] is not None


def test_range_accepts_a_parameter(docs):
    _db, engine = docs
    assert engine.execute(
        "SELECT id FROM docs WHERE id > ? ORDER BY id", ["b"]
    ).rows == (("c",), ("d",))
    assert engine.execute(
        "SELECT id FROM docs WHERE id BETWEEN ? AND ? ORDER BY id", ["b", "c"]
    ).rows == (("b",), ("c",))


def test_range_answers_a_folded_bound(docs, monkeypatch):
    _db, engine = docs
    calls = count_range_calls(engine, monkeypatch)
    # upper('a') is the constant 'A', so every key sorts above it.
    assert engine.execute(
        "SELECT id FROM docs WHERE id > upper('a') ORDER BY id"
    ).rows == (("a",), ("b",), ("c",), ("d",))
    assert calls == [None]


def test_integer_key_keeps_numeric_order(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "nums.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    engine.execute(
        "CREATE TABLE nums (id INTEGER PRIMARY KEY, body TEXT, embedding BLOB)"
    )
    for key in (9, 10, 100):
        engine.execute(
            "INSERT INTO nums (id, body, embedding) VALUES (?, 'x', '[1,0]')",
            [key],
        )
    try:
        # The storage key is str(value), so a byte range would return 9 here.
        assert engine.execute(
            "SELECT id FROM nums WHERE id > 10 ORDER BY id"
        ).rows == ((100,),)
        assert engine.execute(
            "SELECT id FROM nums WHERE id < 100 ORDER BY id"
        ).rows == ((9,), (10,))
    finally:
        db.close()


def test_composite_key_keeps_the_scan(tmp_path, monkeypatch):
    db = MyceliumDB.open(
        tmp_path / "parts.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    engine.execute(
        "CREATE TABLE parts (sku TEXT, region TEXT, embedding BLOB, "
        "PRIMARY KEY (sku, region))"
    )
    for sku, region in (("s001", "r0"), ("s001", "r1"), ("s002", "r0")):
        engine.execute(
            "INSERT INTO parts (sku, region, embedding) VALUES (?, ?, '[1,0]')",
            [sku, region],
        )
    try:
        calls = count_range_calls(engine, monkeypatch)
        assert engine.execute(
            "SELECT sku FROM parts WHERE sku > 's001' ORDER BY sku"
        ).rows == (("s002",),)
        assert calls == [None]
    finally:
        db.close()


def test_folding_dialect_keeps_the_scan(tmp_path, monkeypatch):
    db, engine = open_docs(
        tmp_path / "mysql.npz",
        dialect="mysql",
        rows=[("a", "one"), ("b", "two"), ("B", "three")],
    )
    try:
        calls = count_range_calls(engine, monkeypatch)
        assert engine.execute(
            "SELECT count(*) FROM docs WHERE id > 'a'"
        ).rows == ((2,),)
        assert calls == [None]
    finally:
        db.close()


def test_range_ignores_a_non_key_column(docs, monkeypatch):
    _db, engine = docs
    calls = count_range_calls(engine, monkeypatch)
    assert engine.execute(
        "SELECT id FROM docs WHERE body > 'three' ORDER BY id"
    ).rows == (("b",),)
    assert calls == []


def test_range_keeps_the_vector_and_the_alias(docs):
    _db, engine = docs
    rows = engine.execute(
        "SELECT d.id, d.embedding FROM docs d WHERE d.id >= 'c' ORDER BY d.id"
    ).rows
    assert [row[0] for row in rows] == ["c", "d"]
    assert [list(row[1]) for row in rows] == [[1.0, 0.0], [1.0, 0.0]]


def test_range_is_scoped_to_its_table(tmp_path, monkeypatch):
    db = MyceliumDB.open(
        tmp_path / "two.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    for table in ("alpha", "beta"):
        engine.execute(
            f"CREATE TABLE {table} (id TEXT PRIMARY KEY, embedding BLOB)"
        )
        for key in ("m", "n", "o"):
            engine.execute(
                f"INSERT INTO {table} (id, embedding) VALUES (?, '[1,0]')",
                [key],
            )
    try:
        calls = count_range_calls(engine, monkeypatch)
        assert engine.execute(
            "SELECT count(*) FROM alpha WHERE id >= ''"
        ).rows == ((3,),)
        assert engine.execute(
            "SELECT count(*) FROM beta"
        ).rows == ((3,),)
        assert engine.execute(
            "SELECT id FROM alpha WHERE id > 'm' ORDER BY id"
        ).rows == (("n",), ("o",))
        assert calls[-1] is None  # 2 of 3 rows is too wide to seek
    finally:
        db.close()


def test_range_is_scoped_to_its_table_when_narrow(tmp_path, monkeypatch):
    db = MyceliumDB.open(
        tmp_path / "two-narrow.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    for table in ("alpha", "beta"):
        engine.execute(
            f"CREATE TABLE {table} (id TEXT PRIMARY KEY, embedding BLOB)"
        )
        for index in range(100):
            engine.execute(
                f"INSERT INTO {table} (id, embedding) VALUES (?, '[1,0]')",
                [f"k{index:03d}"],
            )
    try:
        calls = count_range_calls(engine, monkeypatch)
        assert engine.execute(
            "SELECT id FROM alpha WHERE id > 'k095' ORDER BY id"
        ).rows == (("k096",), ("k097",), ("k098",), ("k099",))
        assert calls[-1] is not None
        assert engine.execute(
            "SELECT count(*) FROM beta"
        ).rows == ((100,),)
    finally:
        db.close()


def test_range_serves_delete_and_update(docs):
    _db, engine = docs
    assert engine.execute("DELETE FROM docs WHERE id > 'c'").tag == (
        "DELETE 1"
    )
    assert engine.execute(
        "SELECT id FROM docs ORDER BY id"
    ).rows == (("a",), ("b",), ("c",))
    assert engine.execute(
        "UPDATE docs SET body = 'x' WHERE id < 'b'"
    ).tag == ("UPDATE 1")
    assert engine.execute(
        "SELECT body FROM docs WHERE id = 'a'"
    ).rows == (("x",),)


def test_range_returns_no_rows_from_an_empty_store(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "empty.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    engine.execute(
        "CREATE TABLE docs (id TEXT PRIMARY KEY, body TEXT, embedding BLOB)"
    )
    try:
        assert engine.execute(
            "SELECT id FROM docs WHERE id > 'a'"
        ).rows == ()
        assert engine.execute(
            "SELECT count(*) FROM docs WHERE id > 'a'"
        ).rows == ((0,),)
    finally:
        db.close()


def bounded_rows(engine, sql, monkeypatch):
    """Rows the key path returns for ``sql``, which is the page it reads."""
    calls = count_range_calls(engine, monkeypatch)
    result = engine.execute(sql)
    return result.rows, calls


def scan_rows(engine, sql, monkeypatch):
    """Rows the same statement returns with the key path forced off."""
    monkeypatch.setattr(engine, "_primary_key_rows", lambda *a, **k: None)
    try:
        return engine.execute(sql).rows
    finally:
        monkeypatch.undo()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id FROM docs WHERE id >= '' ORDER BY id LIMIT 5",
        "SELECT id FROM docs WHERE id >= '' ORDER BY id LIMIT 5 OFFSET 90",
        "SELECT id FROM docs WHERE id > 'k000' ORDER BY id LIMIT 3",
        "SELECT id FROM docs WHERE id >= '' ORDER BY id DESC LIMIT 4",
        "SELECT id FROM docs WHERE id BETWEEN 'k010' AND 'k090' LIMIT 6",
        "SELECT id FROM docs WHERE id >= '' ORDER BY id LIMIT 5 OFFSET 200",
        "SELECT id FROM docs WHERE id >= '' ORDER BY id LIMIT 0",
        "SELECT id FROM docs WHERE id >= '' LIMIT 4",
    ],
)
def test_bounded_read_matches_the_scan(many, monkeypatch, sql):
    _db, engine = many
    page, _calls = bounded_rows(engine, sql, monkeypatch)
    assert page == scan_rows(engine, sql, monkeypatch)


def test_bounded_read_reads_only_the_page(many, monkeypatch):
    _db, engine = many
    page, calls = bounded_rows(
        engine,
        "SELECT id FROM docs WHERE id >= '' ORDER BY id LIMIT 5 OFFSET 10",
        monkeypatch,
    )
    assert [row[0] for row in page] == ["k010", "k011", "k012", "k013", "k014"]
    assert len(calls[-1]) == 15


def test_bounded_read_takes_the_tail_descending(many, monkeypatch):
    _db, engine = many
    page, calls = bounded_rows(
        engine,
        "SELECT id FROM docs WHERE id > 'k000' ORDER BY id DESC LIMIT 3",
        monkeypatch,
    )
    assert [row[0] for row in page] == ["k099", "k098", "k097"]
    assert len(calls[-1]) == 3


def test_bounded_read_pushes_a_residual_predicate(many, monkeypatch):
    _db, engine = many
    sql = (
        "SELECT id FROM docs WHERE id > 'k090' AND body <> 'n91' "
        "ORDER BY id LIMIT 3"
    )
    page, calls = bounded_rows(engine, sql, monkeypatch)
    assert calls[-1] is not None
    assert len(calls[-1]) == 3
    assert [row[0] for row in page] == ["k092", "k093", "k094"]
    assert page == scan_rows(engine, sql, monkeypatch)


def test_bounded_read_keeps_an_untranslatable_residual(many, monkeypatch):
    _db, engine = many
    sql = (
        "SELECT id FROM docs WHERE id > 'k090' AND body LIKE 'n9%' "
        "ORDER BY id LIMIT 3"
    )
    page, calls = bounded_rows(engine, sql, monkeypatch)
    assert calls[-1] is not None
    assert len(calls[-1]) == 9
    assert page == scan_rows(engine, sql, monkeypatch)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id FROM docs WHERE id >= '' ORDER BY body LIMIT 3",
        "SELECT id FROM docs WHERE id >= '' ORDER BY id NULLS LAST LIMIT 3",
        "SELECT id FROM docs WHERE id >= '' ORDER BY id LIMIT 0",
        "SELECT body, count(*) FROM docs WHERE id >= '' "
        "GROUP BY body ORDER BY body LIMIT 2",
        "SELECT DISTINCT body FROM docs WHERE id >= '' ORDER BY body LIMIT 2",
        "SELECT id FROM docs WHERE id >= '' ORDER BY id DESC, body LIMIT 3",
    ],
)
def test_bounded_read_declines_without_a_key_page(many, monkeypatch, sql):
    _db, engine = many
    page, calls = bounded_rows(engine, sql, monkeypatch)
    assert calls[-1] is None
    assert page == scan_rows(engine, sql, monkeypatch)
