"""MySQL JSON_TABLE table function."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


@pytest.fixture
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "json-table.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="mysql")
    engine.execute(
        "CREATE TABLE documents (id INT AUTO_INCREMENT PRIMARY KEY, doc JSON)"
    )
    engine.execute(
        """INSERT INTO documents (doc) VALUES
        ('{"tags": ["a", "b"], "n": 1}'),
        ('{"tags": [], "n": 2}')"""
    )
    try:
        yield engine
    finally:
        db.close()


def test_root_array_columns_and_ordinality(engine):
    result = engine.execute(
        "SELECT jt.ord, jt.name, jt.age FROM JSON_TABLE("
        "'[{\"name\":\"Ada\",\"age\":36},{\"name\":\"Grace\",\"age\":85}]', "
        "'$[*]' COLUMNS ("
        "ord FOR ORDINALITY, "
        "name VARCHAR(20) PATH '$.name', "
        "age INT PATH '$.age'"
        ")) AS jt ORDER BY jt.ord"
    )
    assert [column.name for column in result.columns] == ["ord", "name", "age"]
    assert result.rows == ((1, "Ada", 36), (2, "Grace", 85))


def test_wildcard_path_and_exists(engine):
    assert engine.execute(
        "SELECT jt.n, jt.has_tags FROM JSON_TABLE("
        "'{\"items\":[{\"n\":1,\"tags\":[\"x\"]},{\"n\":2}]}', "
        "'$.items[*]' COLUMNS ("
        "n INT PATH '$.n', "
        "has_tags INT EXISTS PATH '$.tags'"
        ")) AS jt ORDER BY jt.n"
    ).rows == ((1, 1), (2, 0))


def test_nested_path_and_ordinality(engine):
    assert engine.execute(
        "SELECT jt.n, jt.tag, jt.pos FROM JSON_TABLE("
        "'{\"items\":[{\"n\":1,\"tags\":[\"a\",\"b\"]},{\"n\":2,\"tags\":[]}]}', "
        "'$.items[*]' COLUMNS ("
        "n INT PATH '$.n', "
        "NESTED PATH '$.tags[*]' COLUMNS ("
        "pos FOR ORDINALITY, "
        "tag VARCHAR(10) PATH '$'"
        "))) AS jt ORDER BY jt.n, jt.pos"
    ).rows == ((1, "a", 1), (1, "b", 2), (2, None, None))


def test_empty_and_error_actions(engine):
    assert engine.execute(
        "SELECT jt.a, jt.b FROM JSON_TABLE("
        "'{\"a\":\"not-an-int\"}', '$' COLUMNS ("
        "a INT PATH '$.a' DEFAULT 7 ON ERROR, "
        "b INT PATH '$.missing' DEFAULT 9 ON EMPTY"
        ")) AS jt"
    ).rows == ((7, 9),)
    assert engine.execute(
        "SELECT jt.a FROM JSON_TABLE('{\"a\":\"not-an-int\"}', '$' COLUMNS ("
        "a INT PATH '$.a' NULL ON ERROR)) AS jt"
    ).rows == ((None,),)
    with pytest.raises(SQLError, match="failed on empty"):
        engine.execute(
            "SELECT jt.a FROM JSON_TABLE('{}', '$' COLUMNS ("
            "a INT PATH '$.a' ERROR ON EMPTY)) AS jt"
        )
    with pytest.raises(SQLError, match="failed on error"):
        engine.execute(
            "SELECT jt.a FROM JSON_TABLE('{\"a\":\"x\"}', '$' COLUMNS ("
            "a INT PATH '$.a' ERROR ON ERROR)) AS jt"
        )


def test_json_column_and_star_projection(engine):
    result = engine.execute(
        "SELECT * FROM JSON_TABLE("
        "'{\"obj\":{\"x\":1},\"n\":2,\"flag\":true}', '$' COLUMNS ("
        "obj JSON PATH '$.obj', n INT PATH '$.n', flag BOOLEAN PATH '$.flag')) AS jt"
    )
    assert result.rows == (({"x": 1}, 2, True),)


def test_correlated_join_is_implicitly_lateral(engine):
    assert engine.execute(
        "SELECT d.id, jt.tag FROM documents AS d "
        "JOIN JSON_TABLE(d.doc, '$.tags[*]' COLUMNS (tag VARCHAR(10) PATH '$')) AS jt "
        "ON TRUE ORDER BY d.id, jt.tag"
    ).rows == ((1, "a"), (1, "b"))
    assert engine.execute(
        "SELECT d.id, jt.tag FROM documents AS d "
        "LEFT JOIN JSON_TABLE("
        "d.doc, '$.tags[*]' COLUMNS (tag VARCHAR(10) PATH '$')) AS jt "
        "ON TRUE ORDER BY d.id, jt.tag"
    ).rows == ((1, "a"), (1, "b"), (2, None))


def test_json_table_is_mysql_only(tmp_path):
    for dialect in ("postgres", "sqlite"):
        db = MyceliumDB.open(
            tmp_path / f"json-table-{dialect}.npz",
            dim=4,
            compact=False,
            auto_flush=False,
            log=False,
            fsync=False,
        )
        try:
            engine = Engine(db, Catalog.from_store(db), dialect=dialect)
            with pytest.raises(SQLSyntaxError, match="mysql"):
                engine.execute(
                    "SELECT * FROM JSON_TABLE('[]', '$[*]' COLUMNS (n INT PATH '$')) jt"
                )
        finally:
            db.close()


def test_invalid_json_path_is_rejected(engine):
    with pytest.raises(SQLError, match="invalid JSON path"):
        engine.execute(
            "SELECT * FROM JSON_TABLE('{}', '$.a[' COLUMNS (n INT PATH '$')) jt"
        )


def test_json_table_path_is_bounded(engine):
    path = "$" + ".a" * 257
    with pytest.raises(SQLError, match="too many components"):
        engine.execute(
            f"SELECT * FROM JSON_TABLE('{{}}', '{path}' COLUMNS (n INT PATH '$')) jt"
        )
