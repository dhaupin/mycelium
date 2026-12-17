"""PostgreSQL JSONB path and containment operators."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


@pytest.fixture
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "json-operators.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="postgres")
    engine.execute(
        "CREATE TABLE documents (id TEXT PRIMARY KEY, doc JSONB)"
    )
    engine.execute(
        """INSERT INTO documents VALUES
        ('a', '{"a": 1, "b": [2, 3], "tags": ["x", "y"]}'),
        ('b', '{"a": 2, "b": [4], "tags": ["y"]}')"""
    )
    try:
        yield engine
    finally:
        db.close()


def test_json_path_operators(engine):
    assert engine.execute(
        "SELECT doc #> '{a}' FROM documents WHERE id = 'a'"
    ).rows == ((1,),)
    assert engine.execute(
        "SELECT doc #> '{b,1}' FROM documents WHERE id = 'a'"
    ).rows == ((3,),)
    assert engine.execute(
        "SELECT doc #>> '{b,0}' FROM documents WHERE id = 'a'"
    ).rows == (("2",),)
    assert engine.execute(
        "SELECT doc #>> '{tags,1}' FROM documents WHERE id = 'a'"
    ).rows == (("y",),)
    assert engine.execute(
        "SELECT doc #> '{missing}' FROM documents WHERE id = 'a'"
    ).rows == ((None,),)


def test_json_containment_operators(engine):
    assert engine.execute(
        "SELECT doc @> '{\"a\": 1}' FROM documents WHERE id = 'a'"
    ).rows == ((True,),)
    assert engine.execute(
        "SELECT doc @> '{\"a\": 2}' FROM documents WHERE id = 'a'"
    ).rows == ((False,),)
    assert engine.execute(
        "SELECT doc @> '{\"b\": [2]}' FROM documents WHERE id = 'a'"
    ).rows == ((True,),)
    assert engine.execute(
        "SELECT '{\"a\": 1}' <@ doc FROM documents WHERE id = 'a'"
    ).rows == ((True,),)
    assert engine.execute(
        "SELECT doc->'b' @> '[2]' FROM documents WHERE id = 'a'"
    ).rows == ((True,),)


def test_json_existence_operators(engine):
    assert engine.execute(
        "SELECT doc ? 'a' FROM documents WHERE id = 'a'"
    ).rows == ((True,),)
    assert engine.execute(
        "SELECT doc ? 'missing' FROM documents WHERE id = 'a'"
    ).rows == ((False,),)
    assert engine.execute(
        "SELECT doc ?| '{a,missing}' FROM documents WHERE id = 'a'"
    ).rows == ((True,),)
    assert engine.execute(
        "SELECT doc ?& '{a,missing}' FROM documents WHERE id = 'a'"
    ).rows == ((False,),)
    assert engine.execute(
        "SELECT doc->'tags' ? 'x' FROM documents WHERE id = 'a'"
    ).rows == ((True,),)


def test_json_operators_are_postgres_only(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "json-operators-mysql.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        engine = Engine(db, Catalog.from_store(db), dialect="mysql")
        with pytest.raises(SQLSyntaxError, match="JSON operator"):
            engine.execute(
                "SELECT doc @> '{\"a\": 1}' FROM documents"
            )
    finally:
        db.close()
