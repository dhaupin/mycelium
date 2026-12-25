"""MySQL JSON mutators and the path walker they share."""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.jsonpath import parse_mysql_path


@pytest.fixture()
def engine(tmp_path):
    store = MyceliumDB.open(
        tmp_path / "json.npz",
        dim=3,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put("a", [1, 0, 0], {"tenant": "t1"})
    try:
        yield Engine(store, Catalog.from_store(store), dialect="mysql")
    finally:
        store.close()


def _one(engine, sql):
    return engine.execute(sql).rows[0][0]


def test_path_parsing_covers_keys_quotes_and_indexes():
    assert parse_mysql_path("$") == []
    assert parse_mysql_path("$.a") == ["a"]
    assert parse_mysql_path("$.a.b") == ["a", "b"]
    assert parse_mysql_path("$[0]") == [0]
    assert parse_mysql_path("$.a[2].b") == ["a", 2, "b"]
    assert parse_mysql_path('$."b c"') == ["b c"]


def test_a_path_must_start_at_the_root():
    with pytest.raises(SQLError) as error:
        parse_mysql_path("a.b")
    assert error.value.code == "22023"


def test_json_set_replaces_and_adds(engine):
    assert _one(engine, "SELECT JSON_SET('{\"a\": 1}', '$.a', 2)") == {"a": 2}


def test_json_set_adds_a_missing_top_level_key(engine):
    assert _one(engine, "SELECT JSON_SET('{\"a\": 1}', '$.b', 3)") == {"a": 1, "b": 3}


def test_json_set_does_not_invent_intermediate_objects(engine):
    # MySQL leaves the document alone when the parent path is missing.
    assert _one(engine, "SELECT JSON_SET('{\"a\": 1}', '$.b.c', 3)") == {"a": 1}


def test_json_set_reaches_nested_objects_and_arrays(engine):
    assert _one(engine, "SELECT JSON_SET('{\"a\": {\"b\": 1}}', '$.a.b', 9)") == {"a": {"b": 9}}
    assert _one(engine, "SELECT JSON_SET('[1, 2]', '$[1]', 9)") == [1, 9]


def test_json_set_applies_several_pairs_in_order(engine):
    result = _one(engine, "SELECT JSON_SET('{\"a\": 1}', '$.a', 2, '$.c', 4)")
    assert result == {"a": 2, "c": 4}


def test_json_set_returns_a_new_document(engine):
    row = engine.execute(
        "SELECT JSON_SET('{\"a\": 1}', '$.b', 3), JSON_LENGTH('{\"a\": 1}')"
    ).rows[0]
    assert row == ({"a": 1, "b": 3}, 1)


def test_json_remove_drops_keys_and_shifts_arrays(engine):
    assert _one(engine, "SELECT JSON_REMOVE('{\"a\": 1, \"b\": 2}', '$.a')") == {"b": 2}
    assert _one(engine, "SELECT JSON_REMOVE('[10, 20, 30]', '$[1]')") == [10, 30]
    assert _one(engine, "SELECT JSON_REMOVE('{\"a\": 1}', '$.zzz')") == {"a": 1}


def test_json_keys_lists_object_keys_only(engine):
    assert _one(engine, "SELECT JSON_KEYS('{\"a\": 1, \"b\": 2}')") == ["a", "b"]
    assert _one(engine, "SELECT JSON_KEYS('{\"a\": {\"b\": 1}}', '$.a')") == ["b"]
    assert _one(engine, "SELECT JSON_KEYS('[1, 2]')") is None


def test_json_length_counts_keys_and_elements(engine):
    assert _one(engine, "SELECT JSON_LENGTH('{\"a\": 1, \"b\": 2}')") == 2
    assert _one(engine, "SELECT JSON_LENGTH('[1, 2, 3]')") == 3
    assert _one(engine, "SELECT JSON_LENGTH('{\"a\": [1, 2]}', '$.a')") == 2


def test_null_documents_stay_null(engine):
    assert _one(engine, "SELECT JSON_SET(NULL, '$.a', 1)") is None
    assert _one(engine, "SELECT JSON_REMOVE(NULL, '$.a')") is None
    assert _one(engine, "SELECT JSON_KEYS(NULL)") is None


def test_a_wildcard_is_refused_by_a_mutator(engine):
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT JSON_SET('{\"a\": 1}', '$.*', 1)")
    assert error.value.code == "42000"


def test_json_mutators_are_mysql_only(engine):
    postgres = Engine(engine.db, engine.catalog, dialect="postgres")
    with pytest.raises(SQLError) as error:
        postgres.execute("SELECT JSON_SET('{\"a\": 1}', '$.a', 2)")
    assert error.value.code == "42883"
