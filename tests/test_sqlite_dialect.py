"""SQLite dialect behavior beyond the committed corpus."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


@pytest.fixture()
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "sqlite.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10, "tag": None})
    db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta", "price": 20, "tag": "x"})
    db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma", "price": 30, "tag": "y"})
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    try:
        yield Engine(db, catalog, dialect="sqlite")
    finally:
        db.close()


def test_limit_comma_and_question_params(engine):
    result = engine.execute(
        "SELECT id FROM documents ORDER BY id LIMIT ?, ?", [1, 2]
    )
    assert result.rows == (("b",), ("c",))
    result = engine.execute(
        "SELECT id FROM documents WHERE tenant = ? ORDER BY id", ["t1"]
    )
    assert result.rows == (("a",), ("b",))


def test_nulls_sort_first_ascending(engine):
    assert engine.execute(
        "SELECT id FROM documents ORDER BY tag, id"
    ).rows == (("a",), ("b",), ("c",))


def test_block_comments(engine):
    result = engine.execute(
        "SELECT id /* projection */ FROM documents -- trailing\n"
        "WHERE tenant = ? ORDER BY id",
        ["t1"],
    )
    assert result.rows == (("a",), ("b",))


def test_numbered_question_params(engine):
    result = engine.execute(
        "SELECT id FROM documents WHERE tenant = ?2 AND price >= ?1 ORDER BY id",
        [20, "t1"],
    )
    assert result.rows == (("b",),)


def test_named_question_params(engine):
    result = engine.execute(
        "SELECT id FROM documents WHERE tenant = :tenant ORDER BY id",
        {"tenant": "t2"},
    )
    assert result.rows == (("c",),)
    result = engine.execute(
        "SELECT id FROM documents WHERE tenant = @tenant ORDER BY id",
        {"tenant": "t2"},
    )
    assert result.rows == (("c",),)
    result = engine.execute(
        "SELECT id FROM documents WHERE tenant = $tenant ORDER BY id",
        {"tenant": "t2"},
    )
    assert result.rows == (("c",),)


def test_limit_negative_means_unlimited(engine):
    result = engine.execute("SELECT id FROM documents ORDER BY id LIMIT -1")
    assert result.rows == (("a",), ("b",), ("c",))


def test_case_and_typeof(engine):
    result = engine.execute(
        "SELECT id, CASE WHEN price >= 20 THEN 'high' ELSE 'low' END AS band, "
        "typeof(price) AS kind FROM documents ORDER BY id"
    )
    assert result.rows == (
        ("a", "low", "integer"),
        ("b", "high", "integer"),
        ("c", "high", "integer"),
    )
    result = engine.execute(
        "SELECT CASE tenant WHEN 't1' THEN 'one' ELSE 'other' END AS name "
        "FROM documents ORDER BY id"
    )
    assert result.rows == (("one",), ("one",), ("other",))


def test_case_inside_aggregate(engine):
    assert engine.execute(
        "SELECT SUM(CASE WHEN price >= 20 THEN 1 ELSE 0 END) FROM documents"
    ).rows == ((2,),)


def test_like_is_ascii_case_insensitive(engine):
    result = engine.execute("SELECT id FROM documents WHERE title LIKE 'B%' ORDER BY id")
    assert result.rows == (("b",),)


def test_ifnull_and_sqlite_version(engine):
    result = engine.execute(
        "SELECT ifnull(tag, 'none') AS tag, sqlite_version() AS version "
        "FROM documents ORDER BY id LIMIT 1"
    )
    assert result.rows[0][0] == "none"
    assert result.rows[0][1] == "3.45.0-mycelium"


def test_insert_or_replace(engine):
    result = engine.execute(
        "INSERT OR REPLACE INTO documents (id, embedding, tenant, title, price) "
        "VALUES ('b', '[0,1,0,0]', 't1', 'beta2', 21)"
    )
    assert result.tag == "INSERT 0 1"
    assert engine.execute(
        "SELECT title, price FROM documents WHERE id = 'b'"
    ).rows == (("beta2", 21),)


def test_on_conflict_update_with_excluded(engine):
    result = engine.execute(
        "INSERT INTO documents (id, embedding, tenant, title, price) "
        "VALUES ('a', '[1,0,0,0]', 't1', 'alpha2', 11) "
        "ON CONFLICT(id) DO UPDATE SET title = excluded.title, "
        "price = excluded.price RETURNING title, price"
    )
    assert result.tag == "INSERT 0 1"
    assert result.rows == (("alpha2", 11),)
    assert engine.execute(
        "SELECT title, price FROM documents WHERE id = 'a'"
    ).rows == (("alpha2", 11),)


def test_on_conflict_update_can_read_the_existing_row(engine):
    result = engine.execute(
        "INSERT INTO documents (id, embedding, tenant, title, price) "
        "VALUES ('a', '[1,0,0,0]', 't1', 'alpha', 10) "
        "ON CONFLICT(id) DO UPDATE SET price = price + 1"
    )
    assert result.tag == "INSERT 0 1"
    assert engine.execute(
        "SELECT price FROM documents WHERE id = 'a'"
    ).rows == ((11,),)


def test_on_conflict_nothing_and_returning(engine):
    result = engine.execute(
        "INSERT INTO documents (id, embedding, tenant, title, price) "
        "VALUES ('b', '[0,1,0,0]', 't1', 'beta2', 21) "
        "ON CONFLICT(id) DO NOTHING RETURNING id"
    )
    assert result.tag == "INSERT 0 0"
    assert result.rows == ()
    assert engine.execute(
        "SELECT title FROM documents WHERE id = 'b'"
    ).rows == (("beta",),)


def test_insert_or_ignore(engine):
    result = engine.execute(
        "INSERT OR IGNORE INTO documents (id, embedding, tenant, title, price) "
        "VALUES ('b', '[0,1,0,0]', 't1', 'beta2', 21)"
    )
    assert result.tag == "INSERT 0 0"
    assert engine.execute(
        "SELECT title FROM documents WHERE id = 'b'"
    ).rows == (("beta",),)


def test_conflict_target_must_be_the_primary_key(engine):
    with pytest.raises(SQLError, match="primary key") as error:
        engine.execute(
            "INSERT INTO documents (id, embedding, title) "
            "VALUES ('d', '[0,0,0,1]', 'delta') "
            "ON CONFLICT(title) DO NOTHING"
        )
    assert error.value.code == "0A000"


def test_plain_insert_duplicate_still_fails(engine):
    with pytest.raises(SQLError, match="duplicate key") as error:
        engine.execute(
            "INSERT INTO documents (id, embedding, title) "
            "VALUES ('b', '[0,1,0,0]', 'beta2')"
        )
    assert error.value.code == "23505"


def test_sqlite_upsert_syntax_is_not_accepted_by_other_dialects(engine):
    postgres = Engine(engine.db, engine.catalog, dialect="postgres")
    with pytest.raises(SQLSyntaxError, match="only supported by the sqlite dialect"):
        postgres.execute(
            "INSERT OR REPLACE INTO documents (id, embedding, title) "
            "VALUES ('b', '[0,1,0,0]', 'beta2')"
        )
    mysql = Engine(engine.db, engine.catalog, dialect="mysql")
    with pytest.raises(SQLSyntaxError, match="only supported by the sqlite dialect"):
        mysql.execute(
            "INSERT INTO documents (id, embedding, title) "
            "VALUES ('b', '[0,1,0,0]', 'beta2') ON CONFLICT(id) DO NOTHING"
        )
