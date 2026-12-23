from dataclasses import replace

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


@pytest.fixture()
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "documents.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10})
    db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta", "price": 20})
    db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma", "price": 30})
    tenants = MyceliumDB.open(
        tmp_path / "tenants.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    tenants.put("t1", [1, 0], {"name": "Tenant One"})
    tenants.put("t2", [0, 1], {"name": "Tenant Two"})
    tenants.put("t3", [0.5, 0.5], {"name": "Tenant Three"})
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    extra = Catalog.from_store(
        tenants, table="tenants", key="id", vector="embedding"
    )
    catalog.add(replace(extra.table("tenants"), db=tenants))
    try:
        yield Engine(db, catalog)
    finally:
        tenants.close()
        db.close()


def rows(engine, sql, params=None):
    return engine.execute(sql, params).rows


def test_inner_and_left_join(engine):
    assert rows(
        engine,
        "SELECT d.id AS doc_id, t.name AS tenant_name "
        "FROM documents d JOIN tenants t ON d.tenant = t.id ORDER BY d.id",
    ) == (
        ("a", "Tenant One"),
        ("b", "Tenant One"),
        ("c", "Tenant Two"),
    )
    assert rows(
        engine,
        "WITH t AS (SELECT id, name FROM tenants WHERE id = 't1') "
        "SELECT d.id AS doc_id, t.name AS tenant_name "
        "FROM documents d LEFT JOIN t ON d.tenant = t.id ORDER BY d.id",
    ) == (
        ("a", "Tenant One"),
        ("b", "Tenant One"),
        ("c", None),
    )


def test_right_and_full_join(engine):
    assert rows(
        engine,
        "SELECT d.id AS doc_id, t.name AS tenant_name "
        "FROM documents d RIGHT JOIN tenants t ON d.tenant = t.id "
        "ORDER BY t.id, d.id",
    ) == (
        ("a", "Tenant One"),
        ("b", "Tenant One"),
        ("c", "Tenant Two"),
        (None, "Tenant Three"),
    )
    assert rows(
        engine,
        "WITH t AS (SELECT id, name FROM tenants WHERE id IN ('t1', 't3')) "
        "SELECT d.id AS doc_id, t.name AS tenant_name "
        "FROM documents d FULL JOIN t ON d.tenant = t.id ORDER BY d.id, t.name",
    ) == (
        ("a", "Tenant One"),
        ("b", "Tenant One"),
        ("c", None),
        (None, "Tenant Three"),
    )


def test_join_side_filter_uses_payload_index(engine):
    assert rows(
        engine,
        "SELECT a.id AS left_id, b.id AS right_id "
        "FROM documents a JOIN documents b ON a.tenant = b.tenant "
        "WHERE b.price = 10 ORDER BY a.id",
    ) == (("a", "a"), ("b", "a"))
    assert engine.db.payload_index_stats()["built"] is True


def test_left_filter_prunes_right_join_side(engine):
    assert rows(
        engine,
        "SELECT a.id AS left_id, b.id AS right_id "
        "FROM documents a JOIN documents b ON a.tenant = b.tenant "
        "WHERE a.price = 10 ORDER BY a.id, b.id",
    ) == (("a", "a"), ("a", "b"))
    assert engine.db.payload_index_stats()["built"] is True


def test_right_join_keeps_unmatched_right_side(engine):
    assert rows(
        engine,
        "SELECT a.id AS left_id, b.id AS right_id "
        "FROM documents a RIGHT JOIN documents b ON a.tenant = b.tenant "
        "WHERE a.price = 10 OR a.id IS NULL ORDER BY b.id",
    ) == (("a", "a"), ("a", "b"), (None, "c"))


def test_right_filter_prunes_inner_join_left_side(engine):
    assert rows(
        engine,
        "SELECT a.id AS left_id, b.id AS right_id "
        "FROM documents a JOIN documents b ON a.tenant = b.tenant "
        "WHERE b.price = 30 ORDER BY a.id, b.id",
    ) == (("c", "c"),)
    assert engine.db.payload_index_stats()["built"] is True


def test_right_join_filter_keeps_unmatched_right_side(engine):
    assert rows(
        engine,
        "SELECT a.id AS left_id, t.id AS right_id "
        "FROM documents a RIGHT JOIN tenants t ON a.tenant = t.id "
        "WHERE t.name = 'Tenant Three' ORDER BY t.id",
    ) == ((None, "t3"),)


def test_left_filter_prunes_left_join_side(engine):
    assert rows(
        engine,
        "SELECT a.id AS left_id, b.id AS right_id "
        "FROM documents a LEFT JOIN documents b ON a.tenant = b.tenant "
        "WHERE a.price = 30 ORDER BY a.id, b.id",
    ) == (("c", "c"),)


def test_left_filter_count_uses_payload_index(engine):
    assert rows(
        engine,
        "SELECT count(*) FROM documents a JOIN documents b "
        "ON a.tenant = b.tenant WHERE a.price = 10",
    ) == ((2,),)
    assert engine.db.payload_index_stats()["built"] is True


def test_join_filter_count_uses_payload_index(engine):
    assert rows(
        engine,
        "SELECT count(*) FROM documents a JOIN documents b "
        "ON a.tenant = b.tenant WHERE b.price = 10",
    ) == ((2,),)
    assert engine.db.payload_index_stats()["built"] is True


def test_composite_join_keys(engine):
    assert rows(
        engine,
        "SELECT a.id AS left_id, b.id AS right_id "
        "FROM documents a JOIN documents b "
        "ON a.tenant = b.tenant AND a.price = b.price "
        "WHERE a.price = 10 ORDER BY a.id, b.id",
    ) == (("a", "a"),)
    assert rows(
        engine,
        "SELECT a.id AS left_id, b.id AS right_id "
        "FROM documents a JOIN documents b USING (tenant, price) "
        "WHERE a.price = 10 ORDER BY a.id, b.id",
    ) == (("a", "a"),)
    assert rows(
        engine,
        "SELECT count(*) FROM documents a JOIN documents b "
        "ON a.tenant = b.tenant AND a.price = b.price",
    ) == ((3,),)
    assert rows(
        engine,
        "SELECT count(*) FROM documents a JOIN documents b "
        "ON a.tenant = b.tenant AND a.price = b.price "
        "WHERE a.price = 10",
    ) == ((1,),)
    assert rows(
        engine,
        "SELECT count(*) FROM documents a JOIN documents b "
        "ON a.tenant = b.tenant AND a.price = b.price "
        "WHERE b.price >= 20",
    ) == ((2,),)
    assert rows(
        engine,
        "SELECT count(*) FROM documents a JOIN documents b "
        "USING (tenant, price)",
    ) == ((3,),)


def test_composite_left_join_keeps_unmatched_rows(engine):
    assert rows(
        engine,
        "SELECT a.id AS left_id, b.id AS right_id "
        "FROM documents a LEFT JOIN documents b "
        "ON a.tenant = b.tenant AND a.price = b.price AND b.id = 'a' "
        "ORDER BY a.id, b.id",
    ) == (("a", "a"), ("b", None), ("c", None))
    assert rows(
        engine,
        "SELECT a.id AS left_id, b.id AS right_id "
        "FROM documents a RIGHT JOIN documents b "
        "ON a.tenant = b.tenant AND a.price = b.price AND a.id = 'a' "
        "ORDER BY b.id",
    ) == (("a", "a"), (None, "b"), (None, "c"))


def test_composite_join_keeps_or_predicates_exact(engine):
    assert rows(
        engine,
        "SELECT a.id AS left_id, b.id AS right_id "
        "FROM documents a JOIN documents b "
        "ON a.tenant = b.tenant "
        "AND (a.price = b.price OR b.price = 20) "
        "ORDER BY a.id, b.id",
    ) == (("a", "a"), ("a", "b"), ("b", "b"), ("c", "c"))


def test_cross_join_and_using(engine):
    assert rows(
        engine, "SELECT count(*) AS n FROM documents a CROSS JOIN tenants t"
    ) == ((9,),)
    assert rows(
        engine,
        "SELECT a.id AS left_id, b.title AS right_title "
        "FROM documents a JOIN documents b USING (tenant) ORDER BY a.id, b.id",
    ) == (
        ("a", "alpha"),
        ("a", "beta"),
        ("b", "alpha"),
        ("b", "beta"),
        ("c", "gamma"),
    )
    assert [column.name for column in engine.describe(
        "SELECT * FROM documents a JOIN documents b USING (tenant)"
    )] == ["id", "embedding", "tenant", "title", "price", "id", "embedding", "title", "price"]


def test_derived_table_and_qualified_star(engine):
    assert rows(
        engine,
        "SELECT * FROM (SELECT id, price FROM documents WHERE price >= 20) x "
        "ORDER BY id",
    ) == (("b", 20), ("c", 30))
    assert [column.name for column in engine.describe(
        "SELECT d.* FROM documents d"
    )] == ["id", "embedding", "tenant", "title", "price"]


def test_scalar_and_correlated_subqueries(engine):
    assert rows(engine, "SELECT (SELECT count(*) FROM documents) AS n") == ((3,),)
    assert rows(
        engine,
        "SELECT a.id, "
        "(SELECT count(*) FROM documents b WHERE b.tenant = a.tenant) AS n "
        "FROM documents a ORDER BY a.id",
    ) == (("a", 2), ("b", 2), ("c", 1))


def test_in_and_exists_subqueries(engine):
    assert rows(
        engine,
        "SELECT id FROM documents WHERE tenant IN "
        "(SELECT tenant FROM documents WHERE price >= 30) ORDER BY id",
    ) == (("c",),)
    assert rows(
        engine,
        "SELECT a.id FROM documents a WHERE EXISTS "
        "(SELECT 1 FROM documents b WHERE b.tenant = a.tenant AND b.id <> a.id) "
        "ORDER BY a.id",
    ) == (("a",), ("b",))
    assert rows(
        engine,
        "SELECT a.id FROM documents a WHERE NOT EXISTS "
        "(SELECT 1 FROM documents b WHERE b.tenant = a.tenant AND b.id <> a.id) "
        "ORDER BY a.id",
    ) == (("c",),)


def test_cte_basic_columns_and_scope(engine):
    assert rows(
        engine,
        "WITH t AS (SELECT tenant, count(*) AS n FROM documents GROUP BY tenant) "
        "SELECT tenant, n FROM t ORDER BY tenant",
    ) == (("t1", 2), ("t2", 1))
    assert rows(
        engine,
        "WITH t(k, v) AS (SELECT id, price FROM documents) "
        "SELECT k, v FROM t ORDER BY k",
    ) == (("a", 10), ("b", 20), ("c", 30))
    assert rows(
        engine,
        "WITH x AS (SELECT id FROM documents WHERE price >= 20) "
        "SELECT (SELECT count(*) FROM x) AS n",
    ) == ((2,),)
    assert rows(
        engine,
        "WITH x AS (SELECT id FROM documents), "
        "y AS (SELECT id FROM x WHERE id = 'a') SELECT * FROM y",
    ) == (("a",),)


def test_cte_join_and_aggregate(engine):
    assert rows(
        engine,
        "WITH t AS (SELECT tenant, count(*) AS n FROM documents GROUP BY tenant) "
        "SELECT d.id, t.n FROM documents d JOIN t ON d.tenant = t.tenant "
        "ORDER BY d.id",
    ) == (("a", 2), ("b", 2), ("c", 1))
    assert rows(
        engine,
        "SELECT t.name, count(*) AS n FROM documents d "
        "JOIN tenants t ON d.tenant = t.id GROUP BY t.name ORDER BY t.name",
    ) == (("Tenant One", 2), ("Tenant Two", 1))


def test_join_errors_are_explicit(engine):
    with pytest.raises(SQLError, match="ambiguous"):
        engine.execute("SELECT id FROM documents a JOIN documents b ON a.id = b.id")
    with pytest.raises(SQLError, match="relation does not exist"):
        engine.execute("SELECT * FROM documents d JOIN missing m ON d.id = m.id")
    with pytest.raises(SQLError, match="columns were specified"):
        engine.execute("WITH x(a, b) AS (SELECT 1) SELECT * FROM x")
    with pytest.raises(SQLError, match="more than one row"):
        engine.execute("SELECT (SELECT id FROM documents) AS n")
    with pytest.raises(SQLSyntaxError, match="JOIN requires ON or USING"):
        engine.execute("SELECT * FROM documents a JOIN documents b")
    with pytest.raises(SQLError, match="recursive reference"):
        engine.execute("WITH RECURSIVE x AS (SELECT 1 FROM x) SELECT * FROM x")


def test_grouping_does_not_mix_join_aliases(engine):
    with pytest.raises(SQLError, match="must appear in GROUP BY"):
        engine.execute(
            "SELECT a.tenant, count(*) FROM documents a "
            "JOIN documents b ON a.tenant = b.tenant GROUP BY b.tenant"
        )


def test_secondary_collection_is_read_only(engine):
    with pytest.raises(SQLError, match="read-only in this catalog"):
        engine.execute(
            "INSERT INTO tenants (id, embedding, name) "
            "VALUES ('t4', '[1,1]', 'Tenant Four')"
        )


def test_explain_reports_nested_loop(engine):
    result = engine.execute(
        "EXPLAIN SELECT d.id, t.name FROM documents d "
        "JOIN tenants t ON d.tenant = t.id"
    )
    assert result.tag == "EXPLAIN"
    assert '"strategy":"nested_loop"' in result.rows[0][0]
    assert '"type":"join"' in result.rows[0][0]


def _bulk_join_engine(tmp_path, fan_out=False):
    db = MyceliumDB.open(
        tmp_path / "bulk.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    engine.execute(
        "CREATE TABLE facts (id INTEGER PRIMARY KEY, k TEXT NOT NULL, n INTEGER NOT NULL)"
    )
    engine.execute(
        "CREATE TABLE dims (id INTEGER PRIMARY KEY, k TEXT NOT NULL, label TEXT NOT NULL)"
    )
    engine.execute("BEGIN")
    for index in range(2000):
        key = "k0" if fan_out else f"k{index}"
        engine.execute(
            f"INSERT INTO facts (id, k, n) VALUES ({index}, '{key}', {index % 7})"
        )
    for index in range(600):
        key = "k0" if fan_out else f"k{index}"
        engine.execute(
            f"INSERT INTO dims (id, k, label) VALUES ({index}, '{key}', 'l{index}')"
        )
    engine.execute("COMMIT")
    return db, engine


def test_equi_join_cap_counts_matches_not_pairs(tmp_path):
    """2000 x 600 pairs is over the cap; the keyed output is 600 rows."""
    db, engine = _bulk_join_engine(tmp_path)
    try:
        result = engine.execute(
            "SELECT f.id, d.label FROM facts f JOIN dims d ON f.k = d.k"
        )
        assert len(result.rows) == 600
        grouped = engine.execute(
            "SELECT d.label, count(*) FROM facts f JOIN dims d ON f.k = d.k "
            "GROUP BY d.label ORDER BY d.label LIMIT 1"
        )
        assert [tuple(row) for row in grouped.rows] == [("l0", 1)]
    finally:
        db.close()


def test_equi_join_cap_still_refuses_a_fan_out(tmp_path):
    db, engine = _bulk_join_engine(tmp_path, fan_out=True)
    try:
        with pytest.raises(SQLError, match="would exceed"):
            engine.execute("SELECT f.id, d.label FROM facts f JOIN dims d ON f.k = d.k")
    finally:
        db.close()
