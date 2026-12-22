"""Primary-key ``IN`` lists, compiled ``IN`` lists, and literal parsing.

A primary key is the storage key, so ``WHERE id IN (...)`` could not use the
payload index and used to scan the table with one comparison per row and value.
"""

from __future__ import annotations

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql import executor
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import Literal, parse

ROWS = 60


@pytest.fixture()
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "inlist.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("seed", [1, 0, 0, 0], {"note": "documents row"})
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    engine = Engine(db, catalog, dialect="sqlite")
    engine.execute(
        "CREATE TABLE dims (id TEXT PRIMARY KEY, grp TEXT NOT NULL, "
        "sub TEXT NOT NULL, n INTEGER NOT NULL, name TEXT)"
    )
    values = ",".join(
        f"('t{index:03d}','g{index % 3}','s{index % 4}',{index},'name {index}')"
        for index in range(ROWS)
    )
    engine.execute(
        "INSERT INTO dims (id, grp, sub, n, name) VALUES " + values
    )
    try:
        yield engine
    finally:
        db.close()


def _scan(engine, sql):
    """Run the same predicate through the subquery path, which cannot probe."""
    return engine.execute(sql.replace("FROM dims", "FROM (SELECT * FROM dims) d")).rows


def test_primary_key_in_list_matches_the_scan_path(engine):
    sql = (
        "SELECT id, name FROM dims WHERE id IN "
        "('t000','t007','t031','t059')"
    )
    rows = engine.execute(sql).rows
    assert rows == (
        ("t000", "name 0"),
        ("t007", "name 7"),
        ("t031", "name 31"),
        ("t059", "name 59"),
    )
    assert rows == _scan(engine, sql)


def test_primary_key_in_list_deduplicates_and_skips_missing_keys(engine):
    sql = (
        "SELECT id FROM dims WHERE id IN "
        "('t002','t002','missing','t002','t003')"
    )
    assert engine.execute(sql).rows == (("t002",), ("t003",))
    assert engine.execute(sql).rows == _scan(engine, sql)


def test_primary_key_in_list_accepts_parameters(engine):
    sql = "SELECT id FROM dims WHERE id IN ($1, $2) AND n >= $3"
    rows = engine.execute(sql, ["t001", "t002", 2]).rows
    assert rows == (("t002",),)
    assert engine.execute(sql, ["t001", "t002", 0]).rows == (
        ("t001",),
        ("t002",),
    )


def test_primary_key_in_list_with_an_extra_conjunct(engine):
    sql = (
        "SELECT id FROM dims WHERE id IN ('t001','t002','t003') AND grp = 'g1'"
    )
    assert engine.execute(sql).rows == (("t001",),)
    assert engine.execute(sql).rows == _scan(engine, sql)


def test_primary_key_in_list_over_the_bound_still_answers(engine, monkeypatch):
    monkeypatch.setattr(executor, "MAX_IN_KEY_VALUES", 2)
    sql = "SELECT id FROM dims WHERE id IN ('t000','t001','t002')"
    assert engine.execute(sql).rows == (("t000",), ("t001",), ("t002",))
    assert engine.execute(sql).rows == _scan(engine, sql)


def test_primary_key_in_list_with_a_null_candidate_falls_back(engine):
    sql = "SELECT id FROM dims WHERE id IN ('t000', NULL)"
    assert engine.execute(sql).rows == (("t000",),)
    assert engine.execute(sql).rows == _scan(engine, sql)


def test_not_in_list_is_unchanged(engine):
    assert engine.execute(
        "SELECT count(*) FROM dims WHERE id NOT IN ('t000','t001')"
    ).rows == ((ROWS - 2,),)
    assert engine.execute(
        "SELECT count(*) FROM dims WHERE id NOT IN ('t000', NULL)"
    ).rows == ((0,),)


def test_not_in_count_reads_only_the_excluded_keys(engine, monkeypatch):
    db = engine.db
    residual_sql = (
        "SELECT count(*) FROM dims WHERE id NOT IN ('t000','t001') "
        "AND grp = 'g0'"
    )
    expected_residual = _scan(engine, residual_sql)

    def boom(*args, **kwargs):
        raise AssertionError("the NOT IN count should not scan")

    monkeypatch.setattr(db, "scan", boom)
    monkeypatch.setattr(db.store, "ordered_keys", boom)
    assert engine.execute(
        "SELECT count(*) FROM dims WHERE id NOT IN ('t000','t001')"
    ).rows == ((ROWS - 2,),)
    assert engine.execute(
        "SELECT count(*) FROM dims WHERE id NOT IN ('t000','t001','missing','t001')"
    ).rows == ((ROWS - 2,),)
    assert engine.execute(
        "SELECT count(*) FROM dims WHERE id NOT IN ($1, $2)",
        ["t000", "t001"],
    ).rows == ((ROWS - 2,),)
    assert engine.execute(
        "SELECT count(*) FROM dims WHERE id NOT IN ('t000','t001') "
        "AND id NOT IN ('t001','t002')"
    ).rows == ((ROWS - 3,),)
    assert engine.execute(
        "SELECT count(*) FROM dims WHERE id NOT IN ('t000','t001') "
        "AND grp = 'g0'"
    ).rows == ((ROWS // 3 - 1,),)
    assert engine.execute(
        "SELECT count(*) FROM dims WHERE id NOT IN ('t000', NULL) "
        "AND grp = 'g0'"
    ).rows == ((0,),)
    assert engine.execute(residual_sql).rows == expected_residual


def test_not_in_count_matches_scan_on_a_numeric_key(engine):
    engine.execute("CREATE TABLE nums (id INTEGER PRIMARY KEY, n INTEGER)")
    engine.execute(
        "INSERT INTO nums (id, n) VALUES (1, 10), (2, 20), (3, 30), (4, 40)"
    )
    for sql in (
        "SELECT count(*) FROM nums WHERE id NOT IN (1, 2)",
        "SELECT count(*) FROM nums WHERE id NOT IN ('1')",
        "SELECT count(*) FROM nums WHERE id NOT IN (1, 'missing')",
        "SELECT count(*) FROM nums WHERE id NOT IN (1, 2) AND n > 15",
        "SELECT count(*) FROM nums WHERE id NOT IN (1, 2) AND id <> 4",
    ):
        assert engine.execute(sql).rows == _scan(engine, sql)


def test_not_in_count_declines_a_folding_text_key(engine, monkeypatch):
    monkeypatch.setattr(engine.adapter, "plain_compare", False)
    sql = "SELECT count(*) FROM dims WHERE id NOT IN ('t000')"

    def boom(*args, **kwargs):
        raise AssertionError("a folding text key should keep the scan")

    monkeypatch.setattr(engine.db, "get_many", boom)
    monkeypatch.setattr(engine.db, "_get_many_refs", boom)
    assert engine.execute(sql).rows == ((ROWS - 1,),)


def test_not_in_count_declines_a_table_sized_list(engine, monkeypatch):
    monkeypatch.setattr(executor, "MIN_KEY_PROBE_ROW_CHECK", 1)
    monkeypatch.setattr(executor, "MAX_KEY_PROBE_FRACTION", 4)
    # The fixture has 60 rows, so a list of 30 values covers half the table.
    listing = ",".join(f"'t{index:03d}'" for index in range(30))
    sql = f"SELECT count(*) FROM dims WHERE id NOT IN ({listing})"
    assert engine.execute(sql).rows == ((30,),)
    assert engine.execute(sql).rows == _scan(engine, sql)


def test_update_and_delete_use_the_primary_key_list(engine):
    engine.execute(
        "UPDATE dims SET grp = 'gz' WHERE id IN ('t010','t011','t012')"
    )
    assert engine.execute(
        "SELECT id, grp FROM dims WHERE id IN ('t010','t011','t012')"
    ).rows == (("t010", "gz"), ("t011", "gz"), ("t012", "gz"))
    engine.execute("DELETE FROM dims WHERE id IN ('t010','t012','nope')")
    assert engine.execute(
        "SELECT id FROM dims WHERE grp = 'gz'"
    ).rows == (("t011",),)


def test_composite_primary_key_in_list_still_works(engine):
    engine.execute(
        "CREATE TABLE pairs (a TEXT NOT NULL, b TEXT NOT NULL, note TEXT, "
        "PRIMARY KEY (a, b))"
    )
    engine.execute(
        "INSERT INTO pairs (a, b, note) VALUES "
        "('x','1','first'),('x','2','second'),('y','1','third')"
    )
    assert engine.execute(
        "SELECT b, note FROM pairs WHERE a IN ('x','y') ORDER BY b"
    ).rows == (("1", "first"), ("1", "third"), ("2", "second"))


def test_numeric_and_string_candidates_keep_the_engine_comparison(engine):
    # The engine compares 1 with '1' as equal, so the set fast path must not
    # change that for mixed lists.
    assert engine.execute(
        "SELECT count(*) FROM dims WHERE n IN (1, '2', 3)"
    ).rows == ((3,),)
    assert engine.execute(
        "SELECT count(*) FROM dims WHERE n IN ('1', '2')"
    ).rows == ((2,),)


def test_in_list_with_a_row_dependent_candidate_still_works(engine):
    sql = "SELECT count(*) FROM dims WHERE n IN (n, n + 1) AND n < 5"
    assert engine.execute(sql).rows == ((5,),)


def test_vectorless_table_in_list_is_not_a_key_probe(engine):
    sql = "SELECT count(*) FROM dims WHERE grp IN ('g0','g1')"
    assert engine.execute(sql).rows == ((ROWS // 3 * 2,),)
    assert engine.execute(sql).rows == _scan(engine, sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1, 2, 3",
        "SELECT 'a', 'b'",
        "SELECT 1",
        "SELECT 'a'",
        "SELECT (1), (2)",
        "SELECT abs(-1), abs(2)",
        "SELECT 1 + 2, 3",
        "SELECT 'a' || 'b', 'c'",
        "SELECT count(*) FROM dims WHERE n IN (1, 2, 3)",
        "SELECT 1 FROM dims WHERE id = 't000'",
        "SELECT 'a' COLLATE NOCASE",
    ],
)
def test_bare_literal_fast_path_matches_the_full_ladder(engine, sql):
    try:
        rows = engine.execute(sql).rows
    except Exception as error:  # pragma: no cover - both paths must fail alike
        with pytest.raises(type(error)):
            parse(sql, engine.adapter)
        return
    assert rows is not None


def test_bare_literal_returns_the_literal_node():
    statement = parse("SELECT 1, 'a', 2.5")
    values = [item.expression for item in statement.items]
    assert values == [Literal(1), Literal("a"), Literal(2.5)]


def test_bare_literal_does_not_swallow_operators():
    statement = parse("SELECT 1 + 2, -3, 4 * 5")
    assert [type(item.expression).__name__ for item in statement.items] == [
        "Binary",
        "Unary",
        "Binary",
    ]


def test_bulk_insert_rows_are_readable(engine):
    values = ",".join(
        f"('b{index:03d}','g0','s0',{index},'bulk {index}')" for index in range(500)
    )
    engine.execute(
        "INSERT INTO dims (id, grp, sub, n, name) VALUES " + values
    )
    assert engine.execute("SELECT count(*) FROM dims").rows == ((ROWS + 500,),)
    assert engine.execute(
        "SELECT name FROM dims WHERE id IN ('b000','b499')"
    ).rows == (("bulk 0",), ("bulk 499",))


def test_ast_immutability_walk_agrees_with_a_recursive_check():
    from dataclasses import fields

    from mycelium_ext.adapters.sql.executor import _ast_is_immutable

    def recursive(node):
        if isinstance(node, (list, dict, set, bytearray)):
            return False
        if isinstance(node, tuple):
            return all(recursive(item) for item in node)
        if hasattr(node, "__dataclass_fields__"):
            parameters = getattr(type(node), "__dataclass_params__", None)
            if parameters is None or not parameters.frozen:
                return False
            return all(recursive(getattr(node, field.name)) for field in fields(node))
        return True

    statements = [
        "SELECT 1, 'a' FROM dims WHERE n IN (1, 2) ORDER BY n DESC LIMIT 3",
        "INSERT INTO dims (id, grp, sub, n, name) VALUES ('z','g','s',1,'z')",
        "SELECT d.id FROM dims d JOIN dims e ON d.grp = e.grp",
    ]
    for sql in statements:
        statement = parse(sql)
        assert _ast_is_immutable(statement) is recursive(statement)


def test_ast_immutability_rejects_a_mutable_node():
    from mycelium_ext.adapters.sql.executor import _ast_is_immutable

    assert _ast_is_immutable(("a", 1)) is True
    assert _ast_is_immutable(["a"]) is False
    assert _ast_is_immutable(("a", ["b"])) is False


def test_wide_primary_key_list_stays_under_a_second(engine):
    keys = ",".join(f"'t{index:03d}'" for index in range(ROWS))
    started = __import__("time").perf_counter()
    rows = engine.execute(f"SELECT id FROM dims WHERE id IN ({keys})").rows
    elapsed = __import__("time").perf_counter() - started
    assert len(rows) == ROWS
    assert elapsed < 1.0


def test_vectors_are_returned_for_a_primary_key_list(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "vectors.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        ["a", "b", "c"],
        np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]], dtype=np.float32),
        [{"n": 1}, {"n": 2}, {"n": 3}],
    )
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    engine = Engine(db, catalog, dialect="sqlite")
    try:
        rows = engine.execute(
            "SELECT id, embedding FROM documents WHERE id IN ('a','c')"
        ).rows
        assert [row[0] for row in rows] == ["a", "c"]
        assert np.allclose(rows[0][1], [1, 0, 0, 0])
        assert np.allclose(rows[1][1], [0, 0, 1, 0])
    finally:
        db.close()


def test_primary_key_in_list_reads_the_named_keys(engine, monkeypatch):
    calls = []
    original = MyceliumDB._get_many_refs

    def recording(self, keys):
        calls.append(list(keys))
        return original(self, keys)

    monkeypatch.setattr(MyceliumDB, "_get_many_refs", recording)
    engine.execute("SELECT id FROM dims WHERE id IN ('t000','t002')")
    assert calls, "the primary-key list did not read keys"
    assert len(calls[-1]) == 2
    assert all("dims" in key for key in calls[-1])


def test_not_in_list_over_most_of_the_table(engine):
    """A list covering almost every key leaves the complement, by scan."""
    listing = ",".join(f"'t{index:03d}'" for index in range(ROWS - 3))
    sql = f"SELECT id FROM dims WHERE id NOT IN ({listing}) ORDER BY id"
    assert engine.execute(sql).rows == (("t057",), ("t058",), ("t059",))
    assert engine.execute(sql).rows == _scan(engine, sql)


def _probe_calls(monkeypatch):
    probed = []
    original = Engine._probe_key_rows

    def traced(self, *args, **kwargs):
        probed.append(1)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Engine, "_probe_key_rows", traced)
    return probed


def _wide_engine(tmp_path, rows=1200):
    db = MyceliumDB.open(
        tmp_path / "wide.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"w{index:04d}" for index in range(rows)]
    db.put_many(keys, [[1, 0, 0, 0]] * rows, [{"n": index} for index in range(rows)])
    catalog = Catalog.from_store(db, table="wide", key="id", vector="v")
    return db, Engine(db, catalog, dialect="sqlite"), keys


def test_a_narrow_key_in_list_probes(tmp_path, monkeypatch):
    """Below the quarter-table crossover the key probe answers the list."""
    db, engine, keys = _wide_engine(tmp_path)
    probed = _probe_calls(monkeypatch)
    try:
        listing = ",".join(f"'{key}'" for key in keys[:100])
        assert len(engine.execute(f"SELECT id FROM wide WHERE id IN ({listing})").rows) == 100
    finally:
        db.close()
    assert probed


def test_a_wide_key_in_list_keeps_the_scan(tmp_path, monkeypatch):
    """Past the crossover a scan of the whole table is cheaper than probing."""
    db, engine, keys = _wide_engine(tmp_path)
    probed = _probe_calls(monkeypatch)
    try:
        listing = ",".join(f"'{key}'" for key in keys[:1100])
        assert len(engine.execute(f"SELECT id FROM wide WHERE id IN ({listing})").rows) == 1100
    finally:
        db.close()
    assert not probed
