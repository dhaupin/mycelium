"""Tests for the SQL executor and catalog."""

from __future__ import annotations

import time

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError, _coerce, _like
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


@pytest.fixture()
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "sql.npz",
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
        yield Engine(db, catalog)
    finally:
        db.close()


def test_catalog_infers_key_vector_and_payload_columns(engine):
    table = engine.catalog.table("documents")
    assert [column.name for column in table.columns] == [
        "id",
        "embedding",
        "tenant",
        "title",
        "price",
        "tag",
    ]
    assert table.dim == 4


def test_vector_order_and_limit(engine):
    result = engine.execute(
        "SELECT id, title FROM documents ORDER BY embedding <-> $1 LIMIT 2",
        [[0.1, 1.0, 0.0, 0.0]],
    )
    assert result.tag == "SELECT 2"
    assert [row[0] for row in result.rows] == ["b", "a"]


def test_vector_distance_alias_and_cosine(engine):
    result = engine.execute(
        "SELECT id, vector_distance(embedding, $1, 'cosine') AS distance "
        "FROM documents ORDER BY distance LIMIT 1",
        [[1, 0, 0, 0]],
    )
    assert result.rows[0][0] == "a"
    assert result.rows[0][1] == pytest.approx(0.0)


def test_payload_predicates_and_order(engine):
    result = engine.execute(
        "SELECT id FROM documents WHERE tenant = $1 AND price >= 10 ORDER BY price DESC",
        ["t1"],
    )
    assert [row[0] for row in result.rows] == ["b", "a"]


def test_in_like_between_and_null(engine):
    assert [row[0] for row in engine.execute("SELECT id FROM documents WHERE id IN ('a','c')").rows] == ["a", "c"]
    assert [row[0] for row in engine.execute("SELECT id FROM documents WHERE title LIKE 'b%'").rows] == ["b"]
    assert [row[0] for row in engine.execute("SELECT id FROM documents WHERE price BETWEEN 15 AND 25").rows] == ["b"]
    assert [row[0] for row in engine.execute("SELECT id FROM documents WHERE tag IS NULL").rows] == ["a"]
    assert [row[0] for row in engine.execute("SELECT id FROM documents WHERE tag IS NOT NULL").rows] == ["b", "c"]


def test_like_wildcards_are_literal_safe_and_bounded():
    assert _like("a%b", "a%b")
    assert _like("a%b", "a_b")
    assert _like("%a", "%")
    assert _like("a\nb", "a_b")
    assert not _like("a%b", "a__b")
    assert _like("a%b", r"a\%b", escape="\\")
    assert not _like("axb", r"a\%b", escape="\\")
    assert not _like("a\\", "a\\", escape="\\")
    started = time.perf_counter()
    assert _like("a" * 2000 + "b", "%a" * 30 + "%")
    assert time.perf_counter() - started < 2.0


def test_like_default_escape_by_dialect(engine):
    postgres = Engine(engine.db, engine.catalog, dialect="postgres")
    mysql = Engine(engine.db, engine.catalog, dialect="mysql")
    sqlite = Engine(engine.db, engine.catalog, dialect="sqlite")
    assert postgres.execute(r"SELECT 'a%b' LIKE 'a\%b'").rows == ((True,),)
    assert postgres.execute(r"SELECT 'a\b' LIKE 'a\b'").rows == ((False,),)
    assert mysql.execute(r"SELECT 'a%b' LIKE 'a\%b'").rows == ((True,),)
    assert sqlite.execute(r"SELECT 'a%b' LIKE 'a\%b'").rows == ((False,),)


def test_numeric_coercion_rejects_overflow():
    with pytest.raises(SQLError, match="invalid numeric"):
        _coerce(10**400, "double precision")
    with pytest.raises(SQLError, match="invalid integer"):
        _coerce("1e400", "bigint")


def test_select_distinct(engine):
    assert engine.execute(
        "SELECT DISTINCT tenant FROM documents ORDER BY tenant"
    ).rows == (("t1",), ("t2",))
    assert engine.execute(
        "SELECT DISTINCT tenant FROM documents ORDER BY tenant LIMIT 1"
    ).rows == (("t1",),)
    assert engine.execute("SELECT DISTINCT tag FROM documents ORDER BY tag").rows == (
        ("x",),
        ("y",),
        (None,),
    )
    assert len(engine.execute("SELECT DISTINCT * FROM documents").rows) == 3
    with pytest.raises(SQLError, match="DISTINCT"):
        engine.execute(
            "SELECT DISTINCT id FROM documents ORDER BY embedding <-> $1 LIMIT 1",
            [[1, 0, 0, 0]],
        )


def test_offset_and_constant_select(engine):
    result = engine.execute("SELECT id FROM documents ORDER BY id LIMIT 2 OFFSET 1")
    assert [row[0] for row in result.rows] == ["b", "c"]
    assert engine.execute("SELECT 1").rows == ((1,),)


def test_information_schema(engine):
    tables = engine.execute("SELECT table_name FROM information_schema.tables")
    assert tables.rows == (("documents",),)
    columns = engine.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'documents'"
    )
    assert ("embedding",) in columns.rows


def test_show_and_version(engine):
    from mycelium import __version__

    assert engine.execute("SHOW server_version").rows == (("16.0",),)
    assert f"MyceliumDB {__version__}" in engine.execute("SELECT version()").rows[0][0]


def test_aggregates_and_grouping(engine):
    assert engine.execute("SELECT count(*) FROM documents").rows == ((3,),)
    assert engine.execute(
        "SELECT count(tag), sum(price), avg(price), min(price), max(price) "
        "FROM documents"
    ).rows == ((2, 60, 20.0, 10, 30),)
    assert engine.execute(
        "SELECT tenant, count(*) AS n, sum(price) AS total "
        "FROM documents GROUP BY tenant ORDER BY tenant"
    ).rows == (("t1", 2, 30), ("t2", 1, 30))
    assert engine.execute(
        "SELECT tenant, count(*) AS n FROM documents "
        "GROUP BY tenant HAVING count(*) > 1"
    ).rows == (("t1", 2),)
    assert engine.execute(
        "SELECT tenant, count(*) AS n FROM documents "
        "GROUP BY tenant HAVING n > 1"
    ).rows == (("t1", 2),)
    assert engine.execute(
        "SELECT count(DISTINCT tag) FROM documents"
    ).rows == ((2,),)
    assert engine.execute(
        "SELECT sum(DISTINCT price), avg(DISTINCT price) FROM documents"
    ).rows == ((60, 20.0),)
    assert engine.execute(
        "SELECT tenant, count(*) AS n FROM documents GROUP BY tenant ORDER BY n DESC"
    ).rows == (("t1", 2), ("t2", 1))
    assert engine.execute(
        "SELECT price + 1, count(*) FROM documents GROUP BY price ORDER BY price"
    ).rows == ((11, 1), (21, 1), (31, 1))
    with pytest.raises(SQLError, match="GROUP BY"):
        engine.execute("SELECT tenant, count(*) FROM documents")
    with pytest.raises(SQLError, match="aggregate"):
        engine.execute("SELECT * FROM documents GROUP BY tenant")
    with pytest.raises(SQLError, match=r"count\(\*\)"):
        engine.execute("SELECT count(DISTINCT *) FROM documents")
    with pytest.raises(SQLError, match="DISTINCT"):
        engine.execute("SELECT lower(DISTINCT tenant) FROM documents")
    assert engine.execute(
        "SELECT count(*), sum(price), avg(price), min(price), max(price) "
        "FROM documents WHERE tenant = 'missing'"
    ).rows == ((0, None, None, None, None),)


def test_insert_update_delete(engine):
    inserted = engine.execute(
        "INSERT INTO documents (id, embedding, tenant, title, price, tag) "
        "VALUES ('d', $1, 't2', 'delta', 40, 'z'), ('e', $2, 't2', 'epsilon', 50, NULL)",
        [[0, 0, 0, 1], [0, 0, 1, 0]],
    )
    assert inserted.tag == "INSERT 0 2"
    assert [row[0] for row in engine.execute("SELECT id FROM documents ORDER BY id").rows] == [
        "a",
        "b",
        "c",
        "d",
        "e",
    ]

    updated = engine.execute(
        "UPDATE documents SET price = price + 5, title = 'delta2' WHERE id = $1",
        ["d"],
    )
    assert updated.tag == "UPDATE 1"
    assert engine.execute(
        "SELECT title, price FROM documents WHERE id = 'd'"
    ).rows == (("delta2", 45),)

    deleted = engine.execute("DELETE FROM documents WHERE tenant = 't2'")
    assert deleted.tag == "DELETE 3"
    assert [row[0] for row in engine.execute("SELECT id FROM documents").rows] == [
        "a",
        "b",
    ]
    with pytest.raises(SQLError, match="relation does not exist"):
        engine.execute("SELECT * FROM documents JOIN other ON documents.id = other.id")


def test_insert_update_delete_returning(engine):
    inserted = engine.execute(
        "INSERT INTO documents (id, embedding, tenant, title, price, tag) "
        "VALUES ('d', $1, 't2', 'delta', 40, 'z') RETURNING id, title, price",
        [[0, 0, 0, 1]],
    )
    assert inserted.tag == "INSERT 0 1"
    assert [column.name for column in inserted.columns] == ["id", "title", "price"]
    assert inserted.rows == (("d", "delta", 40),)

    updated = engine.execute(
        "UPDATE documents SET price = price + 5 WHERE id = 'd' "
        "RETURNING id, price, price * 2 AS doubled"
    )
    assert updated.tag == "UPDATE 1"
    assert updated.rows == (("d", 45, 90),)

    deleted = engine.execute(
        "DELETE FROM documents WHERE id = 'd' RETURNING documents.*"
    )
    assert deleted.tag == "DELETE 1"
    assert [column.name for column in deleted.columns] == [
        "id",
        "embedding",
        "tenant",
        "title",
        "price",
        "tag",
    ]
    assert deleted.rows[0][0] == "d"
    assert deleted.rows[0][3] == "delta"
    assert deleted.rows[0][4] == 45


def test_returning_empty_result_keeps_columns(engine):
    result = engine.execute(
        "UPDATE documents SET price = 0 WHERE id = 'missing' RETURNING id, price"
    )
    assert result.tag == "UPDATE 0"
    assert result.rows == ()
    assert [column.name for column in result.columns] == ["id", "price"]

    result = engine.execute(
        "DELETE FROM documents WHERE id = 'missing' RETURNING id"
    )
    assert result.tag == "DELETE 0"
    assert result.rows == ()
    assert [column.name for column in result.columns] == ["id"]


def test_returning_validation_has_no_side_effect(engine):
    with pytest.raises(SQLError, match="column does not exist"):
        engine.execute(
            "INSERT INTO documents (id, embedding) VALUES ('f', $1) RETURNING missing",
            [[0, 0, 0, 1]],
        )
    assert engine.execute("SELECT count(*) FROM documents").rows == ((3,),)

    with pytest.raises(SQLError, match="duplicate key"):
        engine.execute(
            "INSERT INTO documents (id, embedding) VALUES ('f', $1), ('f', $1) "
            "RETURNING id",
            [[0, 0, 0, 1]],
        )
    assert engine.execute("SELECT count(*) FROM documents").rows == ((3,),)


def test_write_validation_and_read_only(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "readonly.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0], {"title": "alpha"})
    db.close()
    readonly = MyceliumDB.open(tmp_path / "readonly.npz", readonly=True)
    engine = Engine(readonly, Catalog.from_store(readonly))
    try:
        with pytest.raises(SQLError, match="read-only"):
            engine.execute(
                "INSERT INTO documents (id, embedding, title) VALUES ('b', $1, 'beta')",
                [[0, 1]],
            )
    finally:
        readonly.close()

    db = MyceliumDB.open(
        tmp_path / "validate.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0], {"title": "alpha"})
    engine = Engine(db, Catalog.from_store(db))
    try:
        with pytest.raises(SQLError, match="does not exist"):
            engine.execute("INSERT INTO documents (id, missing) VALUES ('b', 1)")
        with pytest.raises(SQLError, match="duplicate"):
            engine.execute(
                "INSERT INTO documents (id, embedding, id) VALUES ('b', $1, 'c')",
                [[0, 1]],
            )
        with pytest.raises(SQLError, match="embedding"):
            engine.execute("INSERT INTO documents (id, title) VALUES ('b', 'beta')")
        with pytest.raises(SQLError, match="duplicate key"):
            engine.execute(
                "INSERT INTO documents (id, embedding, title) VALUES ('a', $1, 'again')",
                [[0, 1]],
            )
        engine.execute(
            "INSERT INTO documents (id, embedding) VALUES ('b', $1)", [[0, 1]]
        )
        with pytest.raises(SQLError, match="duplicate key"):
            engine.execute("UPDATE documents SET id = 'b' WHERE id = 'a'")
        assert engine.execute("UPDATE documents SET id = 'z' WHERE id = 'a'").tag == (
            "UPDATE 1"
        )
    finally:
        db.close()


def test_unknown_relation_and_column(engine):
    with pytest.raises(SQLError, match="relation does not exist"):
        engine.execute("SELECT * FROM missing")
    with pytest.raises(SQLError, match="column does not exist"):
        engine.execute("SELECT missing FROM documents")


def test_bad_vector_parameter_is_rejected(engine):
    with pytest.raises(SQLError, match="4 dimensions"):
        engine.execute("SELECT id FROM documents ORDER BY embedding <-> $1", [[1, 2]])
    with pytest.raises(SQLError, match="finite"):
        engine.execute("SELECT id FROM documents ORDER BY embedding <-> $1", [[np.nan, 0, 0, 0]])


def test_not_binds_after_comparison(engine):
    result = engine.execute("SELECT id FROM documents WHERE NOT tenant = 't1'")
    assert [row[0] for row in result.rows] == ["c"]


def test_common_client_functions(engine):
    assert engine.execute("SELECT current_user").rows == (("test",),)
    assert engine.execute("SELECT current_setting('server_version')").rows == (("16.0",),)
    assert engine.execute("SELECT pg_catalog.set_config('search_path', '', false)").rows == (("",),)
    assert engine.execute("SELECT pg_backend_pid()").rows == ((1,),)


def test_catalog_merges_numeric_types_and_keeps_the_store_key(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "catalog.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("real-key", [1, 0], {"id": "payload-id", "price": 1})
    db.put("other", [0, 1], {"price": 2.5})
    try:
        catalog = Catalog.from_store(db)
        table = catalog.table("documents")
        assert table.column("price").data_type == "double precision"
        assert table.column("id").data_type == "text"
        result = Engine(db, catalog).execute("SELECT id, price FROM documents ORDER BY price")
        assert result.rows[0] == ("real-key", 1)
        assert result.rows[1] == ("other", 2.5)
    finally:
        db.close()


def test_transaction_rollback_hides_writes(engine):
    assert engine.execute("BEGIN").tag == "BEGIN"
    assert engine.execute(
        "INSERT INTO documents (id, embedding, tenant, title, price) "
        "VALUES ('d', '{0,0,0,1}', 't2', 'delta', 40)"
    ).tag == "INSERT 0 1"
    assert engine.execute("SELECT id FROM documents ORDER BY id").rows == (
        ("a",),
        ("b",),
        ("c",),
        ("d",),
    )
    assert engine.execute("ROLLBACK").tag == "ROLLBACK"
    assert engine.execute("SELECT id FROM documents ORDER BY id").rows == (
        ("a",),
        ("b",),
        ("c",),
    )


def test_transaction_commit_and_savepoint(engine):
    engine.execute("BEGIN")
    engine.execute(
        "INSERT INTO documents (id, embedding, tenant, title, price) "
        "VALUES ('d', '{0,0,0,1}', 't2', 'delta', 40)"
    )
    engine.execute("SAVEPOINT before_update")
    engine.execute("UPDATE documents SET price = 99 WHERE id = 'd'")
    engine.execute("DELETE FROM documents WHERE id = 'b'")
    assert engine.execute("SELECT id, price FROM documents ORDER BY id").rows == (
        ("a", 10),
        ("c", 30),
        ("d", 99),
    )
    assert engine.execute("ROLLBACK TO SAVEPOINT before_update").tag == "ROLLBACK"
    assert engine.execute("SELECT id, price FROM documents ORDER BY id").rows == (
        ("a", 10),
        ("b", 20),
        ("c", 30),
        ("d", 40),
    )
    assert engine.execute("RELEASE SAVEPOINT before_update").tag == "RELEASE"
    assert engine.execute("COMMIT").tag == "COMMIT"
    assert engine.execute("SELECT id, price FROM documents ORDER BY id").rows == (
        ("a", 10),
        ("b", 20),
        ("c", 30),
        ("d", 40),
    )


def test_transaction_vector_search_sees_staged_rows(engine):
    engine.execute("BEGIN")
    engine.execute(
        "INSERT INTO documents (id, embedding, tenant, title, price) "
        "VALUES ('d', '{0,0,0,1}', 't2', 'delta', 40)"
    )
    assert engine.execute(
        "SELECT id FROM documents ORDER BY embedding <-> '{0,0,0,1}' LIMIT 1"
    ).rows == (("d",),)
    engine.execute("ROLLBACK")
    assert engine.execute(
        "SELECT id FROM documents ORDER BY embedding <-> '{0,0,0,1}' LIMIT 1"
    ).rows == (("a",),)


def test_transaction_abort_and_savepoint_errors(engine):
    with pytest.raises(SQLError) as error:
        engine.execute("SAVEPOINT outside")
    assert error.value.code == "25P01"
    engine.execute("BEGIN")
    with pytest.raises(SQLError) as error:
        engine.execute("BEGIN")
    assert error.value.code == "25001"
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT missing FROM documents")
    assert error.value.code == "42703"
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT id FROM documents")
    assert error.value.code == "25P02"
    assert engine.execute("COMMIT").tag == "ROLLBACK"
    assert engine.execute("SELECT id FROM documents ORDER BY id LIMIT 1").rows == (("a",),)

    engine.execute("BEGIN")
    engine.execute("SAVEPOINT recover")
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT missing FROM documents")
    assert error.value.code == "42703"
    assert engine.execute("ROLLBACK TO SAVEPOINT recover").tag == "ROLLBACK"
    assert engine.execute("SELECT id FROM documents ORDER BY id LIMIT 1").rows == (("a",),)
    engine.execute("ROLLBACK")


def test_three_valued_logic_null_arithmetic_and_cast(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "nulls.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0], {"price": 10, "tag": None, "title": "alpha"})
    db.put("b", [0, 1], {"price": None, "tag": "x", "title": "beta"})
    db.put("c", [0, 0], {"price": 30, "tag": "y", "title": "gamma"})
    try:
        catalog = Catalog.from_store(db)
        engine = Engine(db, catalog)
        assert engine.execute(
            "SELECT id FROM documents WHERE NOT (price > 15) ORDER BY id"
        ).rows == (("a",),)
        assert engine.execute(
            "SELECT id FROM documents WHERE price NOT IN (10) ORDER BY id"
        ).rows == (("c",),)
        assert engine.execute(
            "SELECT id FROM documents WHERE price NOT IN (10, NULL) ORDER BY id"
        ).rows == ()
        assert engine.execute(
            "SELECT id, price + 5 FROM documents ORDER BY id"
        ).rows == (("a", 15), ("b", None), ("c", 35))
        assert engine.execute("SELECT 5 % 2").rows == ((1,),)
        assert engine.execute(
            "SELECT CAST(price AS text) FROM documents ORDER BY id"
        ).rows == (("10",), (None,), ("30",))
        with pytest.raises(SQLError, match="division by zero"):
            engine.execute("SELECT 1 / 0")

        sqlite = Engine(db, catalog, dialect="sqlite")
        assert sqlite.execute("SELECT 1 / 0").rows == ((None,),)
        assert sqlite.execute(
            "SELECT id FROM documents WHERE tag NOT LIKE 'x%' ORDER BY id"
        ).rows == (("c",),)
        assert sqlite.execute(
            "SELECT id FROM documents WHERE price NOT BETWEEN 5 AND 15 ORDER BY id"
        ).rows == (("c",),)
        assert sqlite.execute(
            "SELECT id FROM documents WHERE tag LIKE 'x%' ESCAPE '\\' ORDER BY id"
        ).rows == (("b",),)
    finally:
        db.close()


def test_order_by_ordinal_group_by_ordinal_and_nulls(engine):
    assert engine.execute(
        "SELECT id, price FROM documents ORDER BY 2 DESC"
    ).rows == (("c", 30), ("b", 20), ("a", 10))
    assert engine.execute(
        "SELECT tenant, count(*) FROM documents GROUP BY 1 ORDER BY 1"
    ).rows == (("t1", 2), ("t2", 1))
    assert engine.execute(
        "SELECT id FROM documents ORDER BY tag NULLS FIRST"
    ).rows == (("a",), ("b",), ("c",))
    assert engine.execute(
        "SELECT id FROM documents ORDER BY tag DESC"
    ).rows == (("a",), ("c",), ("b",))
    assert engine.execute(
        "SELECT id FROM documents ORDER BY tag DESC NULLS LAST"
    ).rows == (("c",), ("b",), ("a",))


def test_aggregate_text_coercion_matches_sqlite(engine):
    sqlite = Engine(engine.db, engine.catalog, dialect="sqlite")
    assert sqlite.execute(
        "SELECT sum(title), avg(title) FROM documents"
    ).rows == ((0, 0.0),)
    assert sqlite.execute(
        "SELECT id, sum(title) OVER () FROM documents ORDER BY id LIMIT 1"
    ).rows == (("a", 0),)


def test_group_by_positional_expression_and_alias(engine):
    sqlite = Engine(engine.db, engine.catalog, dialect="sqlite")
    assert sqlite.execute(
        "SELECT price + 1, count(*) FROM documents GROUP BY 1 ORDER BY 1"
    ).rows == ((11, 1), (21, 1), (31, 1))
    assert sqlite.execute(
        "SELECT price + 1 AS p, count(*) FROM documents GROUP BY p ORDER BY p"
    ).rows == ((11, 1), (21, 1), (31, 1))


def test_cast_matches_sqlite(engine):
    sqlite = Engine(engine.db, engine.catalog, dialect="sqlite")
    assert sqlite.execute("SELECT CAST(12.9 AS INTEGER)").rows == ((12,),)
    assert sqlite.execute("SELECT CAST('abc' AS INTEGER)").rows == ((0,),)
    assert sqlite.execute("SELECT CAST('12abc' AS INTEGER)").rows == ((12,),)
    assert sqlite.execute("SELECT CAST('2020-01-02' AS DATE)").rows == ((2020,),)
    assert sqlite.execute("SELECT CAST('true' AS BOOLEAN)").rows == ((0,),)
    assert sqlite.execute(
        "SELECT CAST(count(*) AS TEXT) FROM documents"
    ).rows == (("3",),)


def test_cast_blob_returns_bytes(engine):
    sqlite = Engine(engine.db, engine.catalog, dialect="sqlite")
    assert sqlite.execute("SELECT CAST('abc' AS BLOB)").rows == ((b"abc",),)
    assert sqlite.execute("SELECT CAST(12 AS BLOB)").rows == ((b"12",),)
    postgres = Engine(engine.db, engine.catalog, dialect="postgres")
    assert postgres.execute("SELECT CAST('abc' AS BYTEA)").rows == ((b"abc",),)
    mysql = Engine(engine.db, engine.catalog, dialect="mysql")
    assert mysql.execute("SELECT CAST('abc' AS BLOB)").rows == ((b"abc",),)


def test_sqlite_allows_bare_columns_in_aggregate_select(engine):
    sqlite = Engine(engine.db, engine.catalog, dialect="sqlite")
    assert sqlite.execute(
        "SELECT tenant, title, count(*) FROM documents "
        "GROUP BY tenant ORDER BY tenant"
    ).rows == (("t1", "alpha", 2), ("t2", "gamma", 1))
    assert sqlite.execute(
        "SELECT tenant, count(*) FROM documents"
    ).rows == (("t1", 3),)
    postgres = Engine(engine.db, engine.catalog, dialect="postgres")
    with pytest.raises(SQLError, match="GROUP BY"):
        postgres.execute("SELECT tenant, count(*) FROM documents")


def test_postgres_rejects_trailing_like_escape(engine):
    postgres = Engine(engine.db, engine.catalog, dialect="postgres")
    with pytest.raises(SQLError) as excinfo:
        postgres.execute("SELECT 'abc' LIKE $1", ["abc\\"])
    assert excinfo.value.code == "22025"
    mysql = Engine(engine.db, engine.catalog, dialect="mysql")
    assert mysql.execute("SELECT 'abc' LIKE $1", ["abc\\"]).rows == ((False,),)


def test_aggregate_min_max_mixed_types_match_sqlite(engine):
    engine.db.put("d", [0, 0, 0, 1], {"tag": 5})
    sqlite = Engine(engine.db, engine.catalog, dialect="sqlite")
    assert sqlite.execute(
        "SELECT min(tag), max(tag) FROM documents"
    ).rows == ((5, "y"),)


def test_distinct_numeric_types_collapse(engine):
    engine.db.put("d", [0, 0, 0, 1], {"tag": 5})
    engine.db.put("e", [1, 1, 1, 1], {"tag": 5.0})
    sqlite = Engine(engine.db, engine.catalog, dialect="sqlite")
    assert sqlite.execute(
        "SELECT DISTINCT tag FROM documents ORDER BY tag"
    ).rows == ((None,), (5,), ("x",), ("y",))
    assert sqlite.execute(
        "SELECT count(DISTINCT tag) FROM documents"
    ).rows == ((3,),)


def test_arithmetic_and_in_follow_dialect_coercion(engine):
    postgres = Engine(engine.db, engine.catalog, dialect="postgres")
    assert postgres.execute("SELECT 5.5 % 2").rows == ((1.5,),)
    assert postgres.execute("SELECT 5 + '5'").rows == ((10,),)
    assert postgres.execute("SELECT 5 IN ('5')").rows == ((True,),)
    mysql = Engine(engine.db, engine.catalog, dialect="mysql")
    assert mysql.execute("SELECT 5 / 2").rows == ((2.5,),)
    assert mysql.execute("SELECT 0 IN ('abc')").rows == ((True,),)
    sqlite = Engine(engine.db, engine.catalog, dialect="sqlite")
    assert sqlite.execute("SELECT 5.5 % 2").rows == ((1,),)
    assert sqlite.execute("SELECT 5 IN ('5')").rows == ((False,),)
    assert postgres.execute("SELECT CAST(12.9 AS INTEGER)").rows == ((13,),)
    assert postgres.execute("SELECT CAST(-12.9 AS INTEGER)").rows == ((-13,),)
    with pytest.raises(SQLError, match="invalid input syntax"):
        postgres.execute("SELECT CAST('abc' AS INTEGER)")
    assert mysql.execute("SELECT CAST(12.9 AS INTEGER)").rows == ((13,),)
    assert mysql.execute("SELECT CAST('abc' AS INTEGER)").rows == ((0,),)


def test_order_by_ordinal_with_star_expands_select_list(engine):
    assert [row[0] for row in engine.execute(
        "SELECT * FROM documents ORDER BY 5 DESC"
    ).rows] == ["c", "b", "a"]
    assert [row[0] for row in engine.execute(
        "SELECT id, embedding <-> $1 AS distance FROM documents ORDER BY 2 LIMIT 2",
        [[0, 1, 0, 0]],
    ).rows] == ["b", "a"]


def test_expression_nesting_is_bounded(engine):
    with pytest.raises(SQLSyntaxError, match="nesting is too deep"):
        engine.execute("SELECT " + "(" * 500 + "1" + ")" * 500)


def test_syntax_errors_carry_a_sqlstate(engine):
    with pytest.raises(SQLSyntaxError) as caught:
        engine.execute("SELEC 1")
    assert caught.value.code == "42601"
    assert isinstance(caught.value, SQLError)
    assert isinstance(caught.value, ValueError)
    with pytest.raises(SQLError) as caught:
        engine.execute("SELECT * FROM missing")
    assert caught.value.code == "42P01"
    with pytest.raises(SQLError) as caught:
        engine.execute("SELECT 1/0")
    assert caught.value.code == "22012"
