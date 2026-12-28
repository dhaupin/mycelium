"""``UPDATE ... FROM`` and ``DELETE ... USING`` match through a key index.

Both statements merged the target with every source row, so a 5k x 5k statement
built 25M pairs. The equality conjuncts now bucket the source once; the exact
predicate still runs on each candidate. These tests hold the index path to the
cartesian path's answers and pin the fallback guard.
"""

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def _engine(tmp_path, rows, *, dialect="postgres", vectorless=True):
    db = MyceliumDB.open(
        tmp_path / "from.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(
        db,
        table="records",
        key="id",
        vector=None if vectorless else "v",
        schema_path=tmp_path / "schema.json",
    )
    engine = Engine(db, catalog, dialect=dialect)
    engine.execute(
        "CREATE TABLE t (id TEXT PRIMARY KEY, a TEXT, b INTEGER, n INTEGER)"
    )
    engine.execute("CREATE TABLE s (id TEXT PRIMARY KEY, a TEXT, b INTEGER, n INTEGER)")
    for number in range(rows):
        engine.execute(
            "INSERT INTO t (id, a, b, n) VALUES ($1, $2, $3, $4)",
            [f"k{number:04d}", f"a{number % 7}", number, 0],
        )
        engine.execute(
            "INSERT INTO s (id, a, b, n) VALUES ($1, $2, $3, $4)",
            [f"k{number:04d}", f"a{number % 7}", number, number * 10],
        )
    db.flush()
    return db, engine


def _rows(engine, table="t"):
    return engine.execute(
        f"SELECT id, n FROM {table} ORDER BY id"
    ).rows


@pytest.mark.parametrize("dialect", ["postgres", "sqlite"])
def test_update_from_matches_through_the_key(tmp_path, dialect):
    db, engine = _engine(tmp_path, 400, dialect=dialect)
    try:
        result = engine.execute(
            "UPDATE t SET n = s.n FROM s WHERE t.id = s.id AND s.n < 500"
        )
        assert result.tag == "UPDATE 50"
        rows = dict(_rows(engine))
        assert rows["k0000"] == 0
        assert rows["k0049"] == 490
        assert rows["k0050"] == 0
        assert rows["k0399"] == 0
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["postgres", "sqlite"])
def test_delete_using_matches_through_the_key(tmp_path, dialect):
    if dialect == "sqlite":
        # SQLite has no DELETE ... USING; add it to the SQLite dialect to run this.
        pytest.skip("sqlite has no DELETE ... USING")
    db, engine = _engine(tmp_path, 400, dialect=dialect)
    try:
        result = engine.execute(
            "DELETE FROM t USING s WHERE t.id = s.id AND s.n = 3990"
        )
        assert result.tag == "DELETE 1"
        remaining = {row[0] for row in _rows(engine)}
        assert "k0399" not in remaining
        assert len(remaining) == 399
    finally:
        db.close()


def test_the_index_path_answers_like_the_cartesian_path(tmp_path):
    db, engine = _engine(tmp_path, 300)
    try:
        statement = (
            "UPDATE t SET n = s.n FROM s "
            "WHERE t.id = s.id AND s.a = 'a3' AND s.n > 1000"
        )
        engine.execute(statement)
        indexed = _rows(engine)
        # Rebuild the same rows and run the statement without the key index.
        db.close()
        db, engine = _engine(tmp_path / "again", 300)
        try:
            engine._source_equality_pairs = lambda *args, **kwargs: None
            engine.execute(statement)
            assert _rows(engine) == indexed
        finally:
            db.close()
    finally:
        db.close()


def test_a_composite_key_buckets_on_both_columns(tmp_path):
    db, engine = _engine(tmp_path, 200)
    try:
        result = engine.execute(
            "UPDATE t SET n = s.n FROM s "
            "WHERE t.a = s.a AND t.b = s.b AND s.b < 5"
        )
        assert result.tag == "UPDATE 5"
        assert dict(_rows(engine))["k0004"] == 40
        assert dict(_rows(engine))["k0005"] == 0
    finally:
        db.close()


def test_the_first_matching_source_row_wins(tmp_path):
    db, engine = _engine(tmp_path, 10)
    try:
        # k0003 and zzzz share the join value 'a3'; source order decides.
        engine.execute(
            "INSERT INTO s (id, a, b, n) VALUES ($1, $2, $3, $4)",
            ["zzzz", "a3", 99, 999],
        )
        result = engine.execute(
            "UPDATE t SET n = s.n FROM s WHERE t.a = s.a AND t.id = 'k0003'"
        )
        assert result.tag == "UPDATE 1"
        assert dict(_rows(engine))["k0003"] == 30
    finally:
        db.close()


def test_a_statement_without_equality_still_runs_below_the_cap(tmp_path):
    db, engine = _engine(tmp_path, 20)
    try:
        result = engine.execute(
            "UPDATE t SET n = s.n FROM s WHERE s.n = t.n + 10"
        )
        assert result.tag == "UPDATE 20"
        assert dict(_rows(engine))["k0001"] == 10
    finally:
        db.close()


def test_a_statement_without_equality_fails_fast_above_the_cap(tmp_path):
    db, engine = _engine(tmp_path, 1100)
    try:
        with pytest.raises(SQLError) as error:
            engine.execute("UPDATE t SET n = s.n FROM s WHERE s.n = t.n + 10")
        assert error.value.code == "54000"
        assert "equality" in str(error.value)
    finally:
        db.close()


def test_a_vector_table_matches_through_the_key(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "vectors.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db, table="records", key="id", vector="v")
    engine = Engine(db, catalog, dialect="postgres")
    try:
        engine.execute("CREATE TABLE t (id TEXT PRIMARY KEY, n INTEGER)")
        engine.execute("CREATE TABLE s (id TEXT PRIMARY KEY, n INTEGER)")
        for number in range(50):
            engine.execute(
                "INSERT INTO t (id, n) VALUES ($1, $2)", [f"k{number}", number]
            )
            engine.execute(
                "INSERT INTO s (id, n) VALUES ($1, $2)", [f"k{number}", number * 2]
            )
        db.flush()
        result = engine.execute(
            "UPDATE t SET n = s.n FROM s WHERE t.id = s.id AND s.n < 10"
        )
        assert result.tag == "UPDATE 5"
        assert engine.execute("SELECT n FROM t WHERE id = 'k4'").rows == ((8,),)
        # The vectors are untouched.
        vector = db.get("t\x1fk4")[0]
        assert np.asarray(vector).shape == (4,)
    finally:
        db.close()
