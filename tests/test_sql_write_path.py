"""A write reads an omitted payload column as NULL (T300-SQL)."""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine

DIALECTS = ("postgres", "mysql", "sqlite")

RETURNING = {"postgres": True, "mysql": False, "sqlite": True}


@pytest.fixture()
def sparse(tmp_path):
    """Rows that omit a declared column, one that carries it, one explicit NULL."""
    db = MyceliumDB.open(
        tmp_path / "sparse.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        ["k0", "k1", "k2"],
        [[1.0, 0.0] for _ in range(3)],
        [{"n": 5, "s": "a"}, {"other": 1}, {"n": None, "s": None}],
    )
    catalog = Catalog.from_store(db, table="t", key="id", vector="v")
    try:
        yield db, catalog
    finally:
        db.close()


def payloads(db):
    return {
        key: db.store.payload_for_key(key) for key in db.store.ordered_keys()
    }


@pytest.mark.parametrize("dialect", DIALECTS)
def test_delete_matches_a_column_some_row_omits(sparse, dialect):
    db, catalog = sparse
    engine = Engine(db, catalog, dialect=dialect)
    result = engine.execute("DELETE FROM t WHERE n IS NOT NULL")
    assert result.tag == "DELETE 1"
    assert list(payloads(db)) == ["k1", "k2"]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_update_matches_a_column_some_row_omits(sparse, dialect):
    db, catalog = sparse
    engine = Engine(db, catalog, dialect=dialect)
    result = engine.execute("UPDATE t SET s = 'z' WHERE n IS NULL")
    assert result.tag == "UPDATE 2"
    assert payloads(db) == {"k0": {"n": 5, "s": "a"}, "k1": {"other": 1, "s": "z"},
                            "k2": {"n": None, "s": "z"}}


@pytest.mark.parametrize("dialect", DIALECTS)
def test_an_update_does_not_materialize_the_columns_it_filled(sparse, dialect):
    db, catalog = sparse
    engine = Engine(db, catalog, dialect=dialect)
    engine.execute("UPDATE t SET n = 9 WHERE id = 'k1'")
    # k1 never carried `s`, so the stored payload must not gain it.
    assert payloads(db)["k1"] == {"other": 1, "n": 9}


@pytest.mark.parametrize("dialect", DIALECTS)
def test_returning_reads_an_omitted_column_as_null(sparse, dialect):
    if not RETURNING[dialect]:
        # MySQL has no RETURNING; add RETURNING to the MySQL dialect to run this.
        pytest.skip(f"{dialect} has no RETURNING")
    db, catalog = sparse
    engine = Engine(db, catalog, dialect=dialect)
    rows = engine.execute(
        "DELETE FROM t WHERE id = 'k1' RETURNING id, n"
    ).rows
    assert [tuple(row) for row in rows] == [("k1", None)]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_write_from_a_join_reads_an_omitted_column(sparse, dialect):
    if dialect == "mysql":
        # MySQL has no DELETE ... USING/UPDATE ... FROM; add them to its dialect to run.
        pytest.skip("mysql has no DELETE ... USING or UPDATE ... FROM")
    db, catalog = sparse
    engine = Engine(db, catalog, dialect=dialect)
    statement = (
        "DELETE FROM t USING t AS d WHERE t.id = d.id AND t.n IS NULL"
        if dialect == "postgres"
        else "UPDATE t SET s = 'z' FROM t AS d WHERE t.id = d.id AND t.n IS NULL"
    )
    result = engine.execute(statement)
    assert result.tag == ("DELETE 2" if dialect == "postgres" else "UPDATE 2")
    if dialect == "postgres":
        assert list(payloads(db)) == ["k0"]
    else:
        assert payloads(db)["k1"] == {"other": 1, "s": "z"}


@pytest.mark.parametrize("dialect", DIALECTS)
def test_an_unknown_column_still_fails(sparse, dialect):
    db, catalog = sparse
    engine = Engine(db, catalog, dialect=dialect)
    with pytest.raises(SQLError):
        engine.execute("DELETE FROM t WHERE missing = 1")
    with pytest.raises(SQLError):
        engine.execute("UPDATE t SET missing = 1 WHERE id = 'k0'")
    assert len(payloads(db)) == 3
