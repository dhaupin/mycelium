"""Tests for the read-only SQL executor and catalog."""

from __future__ import annotations

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.sql.catalog import Catalog
from mycelium.sql.executor import Engine, SQLError
from mycelium.sql.parser import SQLSyntaxError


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
    assert engine.execute("SHOW server_version").rows == (("16.0",),)
    assert "MyceliumDB" in engine.execute("SELECT version()").rows[0][0]


def test_writes_and_aggregates_fail_closed(engine):
    with pytest.raises(SQLError, match="aggregate"):
        engine.execute("SELECT count(*) FROM documents")
    with pytest.raises(SQLSyntaxError):
        engine.execute("INSERT INTO documents VALUES (1)")
    with pytest.raises(SQLSyntaxError):
        engine.execute("SELECT * FROM documents JOIN other ON documents.id = other.id")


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
