"""Regression tests for SQL semantics added in staging T237-T241."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


def _open(tmp_path, dialect):
    db = MyceliumDB.open(
        tmp_path / f"{dialect}.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    return db, Engine(db, Catalog.from_store(db), dialect=dialect)


def test_jsonb_containment_distinguishes_booleans_from_numbers(tmp_path):
    db, engine = _open(tmp_path, "postgres")
    try:
        assert engine.execute(
            "SELECT '{\"a\": true}' @> '{\"a\": 1}'"
        ).rows == ((False,),)
        assert engine.execute(
            "SELECT '{\"a\": false}' @> '{\"a\": 0}'"
        ).rows == ((False,),)
        assert engine.execute(
            "SELECT '{\"a\": true}' @> '{\"a\": true}'"
        ).rows == ((True,),)
    finally:
        db.close()


def test_json_path_array_handles_quoted_comma_key(tmp_path):
    db, engine = _open(tmp_path, "postgres")
    try:
        assert engine.execute(
            "SELECT '{\"a,b\": 1, \"x\": {\"y,z\": 2}}' #> '{\"a,b\"}'"
        ).rows == ((1,),)
        assert engine.execute(
            "SELECT '{\"a,b\": 1, \"x\": {\"y,z\": 2}}' #> '{x,\"y,z\"}'"
        ).rows == ((2,),)
    finally:
        db.close()


def test_json_arrow_looks_up_leading_zero_object_key(tmp_path):
    db, engine = _open(tmp_path, "postgres")
    try:
        assert engine.execute("SELECT '{\"01\": 5}' -> '01'").rows == ((5,),)
    finally:
        db.close()


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM jsonb_array_elements(CAST(NULL AS JSONB))",
        "SELECT * FROM jsonb_array_elements_text(CAST(NULL AS JSONB))",
        "SELECT * FROM json_array_elements(CAST(NULL AS JSON))",
        "SELECT * FROM json_array_elements_text(CAST(NULL AS JSON))",
        "SELECT * FROM jsonb_each(CAST(NULL AS JSONB))",
        "SELECT * FROM jsonb_each_text(CAST(NULL AS JSONB))",
        "SELECT * FROM jsonb_object_keys(CAST(NULL AS JSONB))",
    ],
)
def test_postgres_table_functions_on_null_return_no_rows(tmp_path, query):
    db, engine = _open(tmp_path, "postgres")
    try:
        assert engine.execute(query).rows == ()
    finally:
        db.close()


def test_postgres_table_function_is_implicitly_lateral_without_keyword(tmp_path):
    db, engine = _open(tmp_path, "postgres")
    try:
        engine.execute(
            "CREATE TABLE authors (id TEXT PRIMARY KEY, tags TEXT)"
        )
        engine.execute(
            "INSERT INTO authors VALUES ('a1', '[\"x\", \"y\"]')"
        )
        assert engine.execute(
            "SELECT a.id, x.value FROM authors AS a "
            "CROSS JOIN jsonb_array_elements_text(a.tags) AS x(value) "
            "ORDER BY x.value"
        ).rows == (("a1", "x"), ("a1", "y"))
    finally:
        db.close()


@pytest.mark.parametrize("bound", ["NaN", "Infinity", "-Infinity"])
def test_generate_series_nonfinite_bounds_raise_sql_error(tmp_path, bound):
    db, engine = _open(tmp_path, "postgres")
    try:
        with pytest.raises(SQLError):
            engine.execute(
                f"SELECT * FROM generate_series(1, CAST('{bound}' AS DOUBLE))"
            )
    finally:
        db.close()


def test_collate_applies_in_simple_case_and_in_rhs(tmp_path):
    db, engine = _open(tmp_path, "sqlite")
    try:
        assert engine.execute(
            "SELECT CASE 'ABC' COLLATE NOCASE WHEN 'abc' THEN 1 ELSE 0 END"
        ).rows == ((1,),)
        assert engine.execute(
            "SELECT 'abc' IN ('ABC' COLLATE NOCASE)"
        ).rows == ((True,),)
    finally:
        db.close()


def test_collate_min_max_use_collation_order(tmp_path):
    db, engine = _open(tmp_path, "sqlite")
    try:
        engine.execute(
            "CREATE TABLE documents (id TEXT PRIMARY KEY, title TEXT)"
        )
        engine.execute("INSERT INTO documents VALUES ('1', 'B'), ('2', 'a')")
        assert engine.execute(
            "SELECT min(title COLLATE NOCASE) FROM documents"
        ).rows == (("a",),)
        assert engine.execute(
            "SELECT max(title COLLATE NOCASE) FROM documents"
        ).rows == (("B",),)
    finally:
        db.close()


def test_date_trunc_preserves_fractional_seconds(tmp_path):
    db, engine = _open(tmp_path, "postgres")
    try:
        assert engine.execute(
            "SELECT date_trunc('microseconds', "
            "'2024-03-05 06:07:08.123456')"
        ).rows == (("2024-03-05 06:07:08.123456",),)
        assert engine.execute(
            "SELECT date_trunc('milliseconds', "
            "'2024-03-05 06:07:08.123456')"
        ).rows == (("2024-03-05 06:07:08.123",),)
    finally:
        db.close()


def test_omitted_column_defaults_are_coerced(tmp_path):
    db, engine = _open(tmp_path, "sqlite")
    try:
        engine.execute(
            "CREATE TABLE items ("
            "id TEXT PRIMARY KEY, "
            "qty INTEGER DEFAULT '5', "
            "txt TEXT DEFAULT 123)"
        )
        engine.execute("INSERT INTO items (id) VALUES ('a')")
        rows = engine.execute("SELECT qty, txt FROM items").rows
        assert rows == ((5, "123"),)
        assert type(rows[0][0]) is int
        assert type(rows[0][1]) is str
    finally:
        db.close()


def test_update_from_does_not_leak_qualified_keys_or_break_next_update(tmp_path):
    db, engine = _open(tmp_path, "postgres")
    try:
        engine.execute(
            "CREATE TABLE tgt (id TEXT PRIMARY KEY, val INTEGER)"
        )
        engine.execute(
            "CREATE TABLE src (id TEXT PRIMARY KEY, val INTEGER)"
        )
        engine.execute("INSERT INTO tgt VALUES ('a', 1), ('b', 2)")
        engine.execute("INSERT INTO src VALUES ('a', 10), ('b', 20)")
        engine.execute(
            "UPDATE tgt SET val = s.val FROM src AS s WHERE tgt.id = s.id"
        )
        table = engine._write_table("tgt")
        _, payload = db.get(engine._storage_key(table, "a"))
        assert set(payload) == {"val"}
        assert engine.execute("SELECT id, val FROM tgt ORDER BY id").rows == (
            ("a", 10),
            ("b", 20),
        )
        rows = engine.execute(
            "UPDATE tgt SET val = old.val + 1 FROM tgt AS old "
            "WHERE tgt.id = old.id RETURNING id, val"
        ).rows
        assert rows == (("a", 11), ("b", 21))
        assert engine.execute("SELECT id, val FROM tgt ORDER BY id").rows == (
            ("a", 11),
            ("b", 21),
        )
    finally:
        db.close()


def test_update_from_accepts_comma_separated_sources(tmp_path):
    db, engine = _open(tmp_path, "postgres")
    try:
        engine.execute(
            "CREATE TABLE items (id TEXT PRIMARY KEY, name TEXT)"
        )
        engine.execute(
            "CREATE TABLE a (id TEXT PRIMARY KEY, name TEXT)"
        )
        engine.execute(
            "CREATE TABLE b (id TEXT PRIMARY KEY, suffix TEXT)"
        )
        engine.execute("INSERT INTO items VALUES ('1', 'old')")
        engine.execute("INSERT INTO a VALUES ('1', 'new')")
        engine.execute("INSERT INTO b VALUES ('1', '!')")
        assert engine.execute(
            "UPDATE items SET name = a.name || b.suffix FROM a, b "
            "WHERE items.id = a.id AND a.id = b.id RETURNING id, name"
        ).rows == (("1", "new!"),)
    finally:
        db.close()


@pytest.mark.parametrize(
    "dialect, sql",
    [
        ("sqlite", "SELECT group_concat(title, max(title)) FROM documents"),
        ("postgres", "SELECT string_agg(title, max(title)) FROM documents"),
        (
            "mysql",
            "SELECT group_concat(title SEPARATOR max(title)) FROM documents",
        ),
    ],
)
def test_string_aggregate_rejects_nested_aggregate_in_separator(
    tmp_path, dialect, sql
):
    db, engine = _open(tmp_path, dialect)
    try:
        engine.execute(
            "CREATE TABLE documents (id TEXT PRIMARY KEY, title TEXT)"
        )
        engine.execute("INSERT INTO documents VALUES ('1', 'a'), ('2', 'b')")
        with pytest.raises(SQLError, match="nested|misuse"):
            engine.execute(sql)
    finally:
        db.close()


def test_json_table_keeps_separate_on_empty_and_on_error_defaults(tmp_path):
    db, engine = _open(tmp_path, "mysql")
    try:
        assert engine.execute(
            "SELECT jt.missing, jt.bad FROM JSON_TABLE("
            "'{\"x\": \"bad\"}', '$' COLUMNS ("
            "missing INT PATH '$.missing' "
            "DEFAULT 3 ON EMPTY DEFAULT 4 ON ERROR, "
            "bad INT PATH '$.x' "
            "DEFAULT 5 ON EMPTY DEFAULT 6 ON ERROR)) AS jt"
        ).rows == ((3, 6),)
    finally:
        db.close()


def test_json_table_json_null_is_value_not_empty(tmp_path):
    db, engine = _open(tmp_path, "mysql")
    try:
        assert engine.execute(
            "SELECT jt.a, jt.has_a FROM JSON_TABLE("
            "'{\"a\": null}', '$' COLUMNS ("
            "a INT PATH '$.a' DEFAULT 7 ON EMPTY, "
            "has_a INT EXISTS PATH '$.a')) AS jt"
        ).rows == ((None, 1),)
    finally:
        db.close()


def test_json_table_rejects_invalid_json_document(tmp_path):
    db, engine = _open(tmp_path, "mysql")
    try:
        with pytest.raises(SQLError):
            engine.execute(
                "SELECT jt.a FROM JSON_TABLE("
                "'not json', '$' COLUMNS (a JSON PATH '$')) AS jt"
            )
    finally:
        db.close()


def test_json_table_json_column_preserves_json_string(tmp_path):
    db, engine = _open(tmp_path, "mysql")
    try:
        rows = engine.execute(
            "SELECT jt.a FROM JSON_TABLE("
            "'{\"a\": \"123\"}', '$' COLUMNS (a JSON PATH '$.a')) AS jt"
        ).rows
        assert rows == (("123",),)
        assert type(rows[0][0]) is str
    finally:
        db.close()


def test_json_table_sibling_nested_paths_union_not_cross_product(tmp_path):
    db, engine = _open(tmp_path, "mysql")
    try:
        assert engine.execute(
            "SELECT jt.x, jt.y FROM JSON_TABLE("
            "'{\"a\": [1, 2], \"b\": [3, 4]}', '$' COLUMNS ("
            "NESTED PATH '$.a[*]' COLUMNS (x INT PATH '$'), "
            "NESTED PATH '$.b[*]' COLUMNS (y INT PATH '$'))) AS jt"
        ).rows == (
            (1, None),
            (2, None),
            (None, 3),
            (None, 4),
        )
    finally:
        db.close()


def test_json_table_empty_siblings_emit_one_null_row(tmp_path):
    db, engine = _open(tmp_path, "mysql")
    try:
        for document, expected in (
            ("{}", ((None, None),)),
            ('{"a": [1], "b": []}', ((1, None),)),
        ):
            sql = (
                f"SELECT jt.x, jt.y FROM JSON_TABLE('{document}', '$' COLUMNS ("
                "NESTED PATH '$.a[*]' COLUMNS (x INT PATH '$'), "
                "NESTED PATH '$.b[*]' COLUMNS (y INT PATH '$'))) AS jt"
            )
            assert engine.execute(sql).rows == expected
    finally:
        db.close()


def test_json_table_rejects_duplicate_column_names(tmp_path):
    db, engine = _open(tmp_path, "mysql")
    try:
        with pytest.raises((SQLError, SQLSyntaxError), match="(?i)duplicate"):
            engine.execute(
                "SELECT * FROM JSON_TABLE("
                "'{\"a\": 1, \"b\": 2}', '$' COLUMNS ("
                "a INT PATH '$.a', a INT PATH '$.b')) AS jt"
            )
    finally:
        db.close()
