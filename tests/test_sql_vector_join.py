"""Vector-index ORDER BY combined with a two-table join.

The driving table is answered by ``MyceliumDB.search_with_budget`` and only the
top-k rows are joined, so the query no longer materializes both sides.
"""

import json
import os
from dataclasses import replace

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import parse


def _open(path, dim):
    return MyceliumDB.open(
        path,
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


@pytest.fixture()
def engine(tmp_path):
    rng = np.random.default_rng(20261219)
    docs = _open(tmp_path / "docs.npz", 8)
    count = 400
    vectors = rng.standard_normal((count, 8)).astype(np.float32)
    keys = [f"d{index:04d}" for index in range(count)]
    payloads = [
        {
            "tenant": f"t{index % 12}",
            "n": index,
            "bucket": "even" if index % 2 == 0 else "odd",
        }
        for index in range(count)
    ]
    docs.put_many(keys, vectors, payloads)
    tenants = _open(tmp_path / "tenants.npz", 2)
    tenant_keys = [f"t{index}" for index in range(12)]
    tenants.put_many(
        tenant_keys,
        rng.standard_normal((12, 2)),
        [{"name": f"Tenant {index}", "rank": index} for index in range(12)],
    )
    catalog = Catalog.from_store(docs, table="documents", key="id", vector="embedding")
    extra = Catalog.from_store(
        tenants, table="tenants", key="id", vector="embedding"
    )
    catalog.add(replace(extra.table("tenants"), db=tenants))
    try:
        yield Engine(docs, catalog)
    finally:
        tenants.close()
        docs.close()


QUERY = [0.25, -0.5, 0.75, 0.0, 0.1, -0.2, 0.3, 0.9]
WIDE_QUERY = [0.25, -0.5, 0.75, 0.1]


def rows(engine, sql, params=None):
    return engine.execute(sql, params).rows


def baseline(engine, sql):
    """Force the scan path by making the driving side a subquery."""
    return engine.execute(sql, [QUERY]).rows


def test_inner_join_matches_scan_baseline(engine):
    optimized = rows(
        engine,
        "SELECT d.id, t.name FROM documents d "
        "JOIN tenants t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1 LIMIT 7",
        [QUERY],
    )
    scan = baseline(
        engine,
        "SELECT d.id, t.name FROM (SELECT * FROM documents) d "
        "JOIN tenants t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1 LIMIT 7",
    )
    assert len(optimized) == 7
    assert optimized == scan


def test_left_join_keeps_unmatched_rows_in_order(engine):
    optimized = rows(
        engine,
        "SELECT d.id, t.name FROM documents d "
        "LEFT JOIN tenants t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1 LIMIT 9",
        [QUERY],
    )
    scan = baseline(
        engine,
        "SELECT d.id, t.name FROM (SELECT * FROM documents) d "
        "LEFT JOIN tenants t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1 LIMIT 9",
    )
    assert optimized == scan
    assert all(row[1] is not None for row in optimized)


def test_offset_and_limit(engine):
    ordered = rows(
        engine,
        "SELECT d.id FROM documents d "
        "JOIN tenants t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1 LIMIT 20",
        [QUERY],
    )
    paged = rows(
        engine,
        "SELECT d.id FROM documents d "
        "JOIN tenants t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1 LIMIT 5 OFFSET 10",
        [QUERY],
    )
    assert paged == ordered[10:15]


def test_driving_side_filter_is_pushed(engine):
    result = engine.execute(
        "EXPLAIN SELECT d.id FROM documents d "
        "JOIN tenants t ON d.tenant = t.id "
        "WHERE d.n < 200 "
        "ORDER BY d.embedding <-> $1 LIMIT 5",
        [QUERY],
    )
    plan = json.loads(result.rows[0][0])
    assert plan["strategy"] == "vector_join"
    assert plan["where_pushdown"] is True
    assert plan["where"] == {"n": {"$lt": 200}}

    optimized = rows(
        engine,
        "SELECT d.id FROM documents d "
        "JOIN tenants t ON d.tenant = t.id "
        "WHERE d.n < 200 "
        "ORDER BY d.embedding <-> $1 LIMIT 5",
        [QUERY],
    )
    scan = baseline(
        engine,
        "SELECT d.id FROM (SELECT * FROM documents) d "
        "JOIN tenants t ON d.tenant = t.id "
        "WHERE d.n < 200 "
        "ORDER BY d.embedding <-> $1 LIMIT 5",
    )
    assert optimized == scan
    assert len(optimized) == 5


def test_other_side_filter(engine):
    optimized = rows(
        engine,
        "SELECT d.id, t.name FROM documents d "
        "JOIN tenants t ON d.tenant = t.id "
        "WHERE t.name = 'Tenant 3' "
        "ORDER BY d.embedding <-> $1 LIMIT 4",
        [QUERY],
    )
    scan = baseline(
        engine,
        "SELECT d.id, t.name FROM (SELECT * FROM documents) d "
        "JOIN tenants t ON d.tenant = t.id "
        "WHERE t.name = 'Tenant 3' "
        "ORDER BY d.embedding <-> $1 LIMIT 4",
    )
    assert optimized == scan
    assert len(optimized) == 4
    assert all(row[1] == "Tenant 3" for row in optimized)


def test_iterative_deepening_skips_unmatched_rows(engine):
    # The nearest rows belong to a tenant with no row in the other table.
    for index in range(6):
        engine.db.put(
            f"x{index:04d}",
            [value + 0.0005 * index for value in QUERY],
            {"tenant": "t99", "n": -1, "bucket": "odd"},
        )
    left = rows(
        engine,
        "SELECT d.id, t.name FROM documents d "
        "LEFT JOIN tenants t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1 LIMIT 40",
        [QUERY],
    )
    assert all(row[1] is None for row in left[:6])
    matched = [row[0] for row in left if row[1] is not None]
    result = rows(
        engine,
        "SELECT d.id, t.name FROM documents d "
        "JOIN tenants t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1 LIMIT 25",
        [QUERY],
    )
    assert [row[0] for row in result] == matched[:25]


@pytest.mark.parametrize(
    "sql",
    [
        # descending order cannot use the nearest-neighbour index
        "SELECT d.id, t.name FROM documents d JOIN tenants t "
        "ON d.tenant = t.id ORDER BY d.embedding <-> $1 DESC LIMIT 5",
        # a cross-side predicate cannot be split per side
        "SELECT d.id, t.name FROM documents d JOIN tenants t "
        "ON d.tenant = t.id WHERE d.n > t.rank "
        "ORDER BY d.embedding <-> $1 LIMIT 5",
        # the vector column belongs to the right side
        "SELECT d.id, t.name FROM tenants t JOIN documents d "
        "ON d.tenant = t.id ORDER BY d.embedding <-> $1 LIMIT 5",
        # a right join emits unmatched right rows after the matches
        "SELECT d.id, t.name FROM documents d RIGHT JOIN tenants t "
        "ON d.tenant = t.id ORDER BY d.embedding <-> $1 LIMIT 5",
    ],
)
def test_fallback_paths_stay_correct(engine, sql):
    result = rows(engine, sql, [QUERY])
    assert len(result) == 5


def test_no_limit_still_orders_every_row(engine):
    optimized = rows(
        engine,
        "SELECT d.id, t.name FROM documents d "
        "JOIN tenants t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1",
        [QUERY],
    )
    scan = baseline(
        engine,
        "SELECT d.id, t.name FROM (SELECT * FROM documents) d "
        "JOIN tenants t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1",
    )
    assert len(optimized) == 400
    assert optimized == scan


def test_non_unique_right_side_falls_back(engine):
    # Join on a non-primary-key column: one left row can match many right rows.
    engine.execute(
        "CREATE TABLE labels (id TEXT PRIMARY KEY, bucket TEXT, label TEXT)"
    )
    engine.execute("INSERT INTO labels (id, bucket, label) VALUES ('l1', 'even', 'E')")
    engine.execute("INSERT INTO labels (id, bucket, label) VALUES ('l2', 'even', 'E2')")
    engine.execute("INSERT INTO labels (id, bucket, label) VALUES ('l3', 'odd', 'O')")
    sql = (
        "SELECT d.id, l.label FROM documents d JOIN labels l "
        "ON d.bucket = l.bucket ORDER BY d.embedding <-> $1 LIMIT 6"
    )
    optimized = rows(engine, sql, [QUERY])
    scan = rows(
        engine,
        "SELECT d.id, l.label FROM (SELECT * FROM documents) d JOIN labels l "
        "ON d.bucket = l.bucket ORDER BY d.embedding <-> $1 LIMIT 6",
        [QUERY],
    )
    assert optimized == scan
    plan = json.loads(
        engine.execute("EXPLAIN " + sql, [QUERY]).rows[0][0]
    )
    assert plan["strategy"] == "nested_loop"


def test_join_larger_than_row_cap_uses_the_index(engine, tmp_path):
    docs = _open(tmp_path / "large_docs.npz", 4)
    rng = np.random.default_rng(5)
    count = 1_200
    docs.put_many(
        [f"x{index:05d}" for index in range(count)],
        rng.standard_normal((count, 4)),
        [{"group_id": f"g{index % 1_000}"} for index in range(count)],
    )
    groups = _open(tmp_path / "groups.npz", 2)
    groups.put_many(
        [f"g{index}" for index in range(1_000)],
        rng.standard_normal((1_000, 2)),
        [{"name": f"G{index}"} for index in range(1_000)],
    )
    catalog = Catalog.from_store(docs, table="docs", key="id", vector="embedding")
    extra = Catalog.from_store(groups, table="groups", key="id", vector="embedding")
    catalog.add(replace(extra.table("groups"), db=groups))
    big = Engine(docs, catalog)
    try:
        query = [0.1, 0.2, 0.3, 0.4]
        result = big.execute(
            "SELECT d.id, g.name FROM docs d JOIN groups g "
            "ON d.group_id = g.id ORDER BY d.embedding <-> $1 LIMIT 3",
            [query],
        )
        assert len(result.rows) == 3
        plan = json.loads(
            big.execute(
                "EXPLAIN SELECT d.id FROM docs d JOIN groups g "
                "ON d.group_id = g.id ORDER BY d.embedding <-> $1 LIMIT 3",
                [query],
            ).rows[0][0]
        )
        assert plan["strategy"] == "vector_join"
    finally:
        groups.close()
        docs.close()


def test_vector_distance_function_form(engine):
    optimized = rows(
        engine,
        "SELECT d.id FROM documents d JOIN tenants t ON d.tenant = t.id "
        "ORDER BY vector_distance(d.embedding, $1) LIMIT 6",
        [QUERY],
    )
    scan = baseline(
        engine,
        "SELECT d.id FROM (SELECT * FROM documents) d "
        "JOIN tenants t ON d.tenant = t.id "
        "ORDER BY vector_distance(d.embedding, $1) LIMIT 6",
    )
    assert optimized == scan


def test_left_join_with_right_filter(engine):
    # A right-side predicate turns a left join into an inner join at run time;
    # the search must keep deepening until enough rows survive the filter.
    optimized = rows(
        engine,
        "SELECT d.id, t.name FROM documents d "
        "LEFT JOIN tenants t ON d.tenant = t.id "
        "WHERE t.rank < 2 "
        "ORDER BY d.embedding <-> $1 LIMIT 25",
        [QUERY],
    )
    scan = baseline(
        engine,
        "SELECT d.id, t.name FROM (SELECT * FROM documents) d "
        "LEFT JOIN tenants t ON d.tenant = t.id "
        "WHERE t.rank < 2 "
        "ORDER BY d.embedding <-> $1 LIMIT 25",
    )
    assert optimized == scan
    assert len(optimized) == 25


def test_left_join_with_right_filter_exhausts_the_driving_side(engine):
    optimized = rows(
        engine,
        "SELECT d.id, t.name FROM documents d "
        "LEFT JOIN tenants t ON d.tenant = t.id "
        "WHERE t.rank = 0 "
        "ORDER BY d.embedding <-> $1 LIMIT 100",
        [QUERY],
    )
    scan = baseline(
        engine,
        "SELECT d.id, t.name FROM (SELECT * FROM documents) d "
        "LEFT JOIN tenants t ON d.tenant = t.id "
        "WHERE t.rank = 0 "
        "ORDER BY d.embedding <-> $1 LIMIT 100",
    )
    assert optimized == scan
    assert 0 < len(optimized) < 100


def test_using_join_does_not_duplicate_the_key(engine):
    engine.execute(
        "CREATE TABLE tenant_codes (tenant TEXT PRIMARY KEY, code TEXT)"
    )
    for index in range(12):
        engine.execute(
            "INSERT INTO tenant_codes (tenant, code) VALUES ($1, $2)",
            [f"t{index}", f"C{index}"],
        )
    result = engine.execute(
        "SELECT * FROM documents d JOIN tenant_codes USING (tenant) "
        "ORDER BY d.embedding <-> $1 LIMIT 5",
        [QUERY],
    )
    names = [column.name for column in result.columns]
    assert names.count("tenant") == 1
    assert len(result.rows) == 5
    optimized = rows(
        engine,
        "SELECT d.id, d.tenant, c.code FROM documents d "
        "JOIN tenant_codes c USING (tenant) "
        "ORDER BY d.embedding <-> $1 LIMIT 5",
        [QUERY],
    )
    scan = rows(
        engine,
        "SELECT d.id, d.tenant, c.code FROM (SELECT * FROM documents) d "
        "JOIN tenant_codes c USING (tenant) "
        "ORDER BY d.embedding <-> $1 LIMIT 5",
        [QUERY],
    )
    assert optimized == scan


def test_self_join_on_primary_key(engine):
    optimized = rows(
        engine,
        "SELECT d.id, e.n FROM documents d JOIN documents e "
        "ON d.id = e.id ORDER BY d.embedding <-> $1 LIMIT 5",
        [QUERY],
    )
    scan = baseline(
        engine,
        "SELECT d.id, e.n FROM (SELECT * FROM documents) d "
        "JOIN documents e ON d.id = e.id "
        "ORDER BY d.embedding <-> $1 LIMIT 5",
    )
    assert optimized == scan
    assert len(optimized) == 5


def test_explain_and_query_plan_report_the_search(engine, tmp_path):
    plan = json.loads(
        engine.execute(
            "EXPLAIN SELECT d.id FROM documents d "
            "JOIN tenants t ON d.tenant = t.id "
            "ORDER BY d.embedding <-> $1 LIMIT 5",
            [QUERY],
        ).rows[0][0]
    )
    assert plan["strategy"] == "vector_join"
    assert plan["table"] == "documents"
    assert plan["join"] == {
        "kind": "inner",
        "driving": "d",
        "other": "t",
        "k": 5,
    }

    sqlite = parse(
        "EXPLAIN QUERY PLAN SELECT d.id FROM documents d "
        "JOIN tenants t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1 LIMIT 5",
        "sqlite",
    )
    details = engine._sqlite_query_plan(sqlite.statement, [QUERY]).rows
    assert details[0][3].startswith("SEARCH documents USING INDEX")


def test_explain_analyze_runs_the_index(engine):
    result = engine.execute(
        "EXPLAIN ANALYZE SELECT d.id FROM documents d "
        "JOIN tenants t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1 LIMIT 5",
        [QUERY],
    )
    plan = json.loads(result.rows[0][0])
    assert plan["strategy"] == "vector_join"
    assert plan["execution"]["rows"] == 5
    assert plan["execution"]["search"] is not None


def test_ambiguous_vector_column_requires_qualification(engine):
    with pytest.raises(SQLError) as error:
        engine.execute(
            "SELECT id FROM documents d JOIN tenants t ON d.tenant = t.id "
            "ORDER BY embedding <-> $1 LIMIT 5",
            [QUERY],
        )
    assert error.value.code == "42702"


@pytest.mark.parametrize(
    "where",
    [
        "",
        "WHERE d.n < 40",
        "WHERE t.rank = 0",
        "WHERE t.rank >= 10",
        "WHERE d.n < 40 AND t.rank < 4",
        "WHERE d.bucket = 'even'",
    ],
)
@pytest.mark.parametrize("kind", ["JOIN", "LEFT JOIN"])
@pytest.mark.parametrize("limit, offset", [(1, 0), (5, 3), (100, 0), (500, 0)])
def test_equivalence_sweep(engine, where, kind, limit, offset):
    optimized = rows(
        engine,
        f"SELECT d.id, t.name FROM documents d {kind} tenants t "
        f"ON d.tenant = t.id {where} "
        f"ORDER BY d.embedding <-> $1 LIMIT {limit} OFFSET {offset}",
        [QUERY],
    )
    scan = baseline(
        engine,
        f"SELECT d.id, t.name FROM (SELECT * FROM documents) d {kind} tenants t "
        f"ON d.tenant = t.id {where} "
        f"ORDER BY d.embedding <-> $1 LIMIT {limit} OFFSET {offset}",
    )
    assert optimized == scan


def _declared_engine(tmp_path):
    """A SQLite-dialect engine whose right table has a composite key."""
    import numpy as np

    db = MyceliumDB.open(
        tmp_path / "declared.npz",
        dim=4,
        index="flat",
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    engine = Engine(db, catalog, dialect="sqlite")
    engine.execute(
        "CREATE TABLE docs (id TEXT PRIMARY KEY, grp TEXT NOT NULL, "
        "sub TEXT NOT NULL, embedding BLOB)"
    )
    engine.execute(
        "CREATE TABLE pairs (grp TEXT NOT NULL, sub TEXT NOT NULL, label TEXT, "
        "PRIMARY KEY (grp, sub))"
    )
    rng = np.random.default_rng(31)
    for index in range(40):
        vector = ",".join(f"{value:.4f}" for value in rng.standard_normal(4))
        engine.execute(
            "INSERT INTO docs (id, grp, sub, embedding) VALUES "
            f"('d{index:02d}', 'g{index % 4}', 's{index % 5}', '{vector}')"
        )
    for group in range(4):
        for sub in range(5):
            engine.execute(
                "INSERT INTO pairs (grp, sub, label) VALUES "
                f"('g{group}', 's{sub}', 'L{group}{sub}')"
            )
    return db, engine, rng


@pytest.mark.parametrize("kind", ["JOIN", "LEFT JOIN"])
def test_composite_primary_key_target_uses_the_vector_index(tmp_path, kind):
    db, engine, rng = _declared_engine(tmp_path)
    query = ",".join(f"{value:.4f}" for value in rng.standard_normal(4))
    sql = (
        f"SELECT d.id, p.label FROM docs d {kind} pairs p "
        "ON d.grp = p.grp AND d.sub = p.sub "
        f"ORDER BY d.embedding <-> '{query}' LIMIT 5"
    )
    try:
        plan = json.loads(engine.execute("EXPLAIN " + sql).rows[0][0])
        assert plan["strategy"] == "vector_join"
        assert plan["join"]["other"] == "p"
        optimized = engine.execute(sql).rows
        assert len(optimized) == 5
        scan = engine.execute(
            f"SELECT d.id, p.label FROM (SELECT * FROM docs) d {kind} pairs p "
            "ON d.grp = p.grp AND d.sub = p.sub "
            f"ORDER BY d.embedding <-> '{query}' LIMIT 5"
        ).rows
        assert optimized == scan
    finally:
        db.close()


def test_partial_composite_key_target_falls_back(tmp_path):
    """Join keys that miss part of the primary key are not unique."""
    db, engine, rng = _declared_engine(tmp_path)
    query = ",".join(f"{value:.4f}" for value in rng.standard_normal(4))
    sql = (
        "SELECT d.id, p.label FROM docs d JOIN pairs p ON d.grp = p.grp "
        f"ORDER BY d.embedding <-> '{query}' LIMIT 5"
    )
    try:
        plan = json.loads(engine.execute("EXPLAIN " + sql).rows[0][0])
        assert plan["strategy"] != "vector_join"
    finally:
        db.close()


@pytest.mark.parametrize("kind", ["JOIN", "LEFT JOIN"])
def test_second_vector_table_in_one_store_is_filtered(tmp_path, kind):
    """A shared store holds several tables' vectors; foreign rows are dropped."""
    db, engine, rng = _declared_engine(tmp_path)
    try:
        engine.execute("CREATE TABLE extra (id TEXT PRIMARY KEY, embedding BLOB)")
        for index in range(30):
            vector = ",".join(
                f"{value:.4f}" for value in rng.standard_normal(4) + 100.0
            )
            engine.execute(
                f"INSERT INTO extra (id, embedding) VALUES ('x{index:02d}', "
                f"'{vector}')"
            )
        query = ",".join(f"{value:.4f}" for value in rng.standard_normal(4))
        sql = (
            f"SELECT d.id, p.label FROM docs d {kind} pairs p "
            "ON d.grp = p.grp AND d.sub = p.sub "
            f"ORDER BY d.embedding <-> '{query}' LIMIT 5"
        )
        plan = json.loads(engine.execute("EXPLAIN " + sql).rows[0][0])
        assert plan["strategy"] == "vector_join"
        optimized = engine.execute(sql).rows
        assert len(optimized) == 5
        assert all(row[0].startswith("d") for row in optimized)
        scan = engine.execute(
            f"SELECT d.id, p.label FROM (SELECT * FROM docs) d {kind} pairs p "
            "ON d.grp = p.grp AND d.sub = p.sub "
            f"ORDER BY d.embedding <-> '{query}' LIMIT 5"
        ).rows
        assert optimized == scan
    finally:
        db.close()


@pytest.fixture(scope="module")
def large(tmp_path_factory):
    """A declared right side past MAX_JOIN_INDEX_ROWS, built once."""
    import numpy as np

    path = tmp_path_factory.mktemp("large")
    db = MyceliumDB.open(
        path / "docs.npz",
        dim=4,
        index="flat",
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    engine = Engine(db, catalog, dialect="sqlite")
    engine.execute(
        "CREATE TABLE docs (id TEXT PRIMARY KEY, tenant TEXT NOT NULL, "
        "grp TEXT NOT NULL, sub TEXT NOT NULL, n INTEGER NOT NULL, "
        "embedding BLOB)"
    )
    engine.execute(
        "CREATE TABLE dims (id TEXT PRIMARY KEY, grp TEXT NOT NULL, "
        "sub TEXT NOT NULL, region TEXT NOT NULL, name TEXT)"
    )
    rng = np.random.default_rng(77)
    for index in range(120):
        vector = ",".join(f"{value:.4f}" for value in rng.standard_normal(4))
        engine.execute(
            "INSERT INTO docs (id, tenant, grp, sub, n, embedding) VALUES "
            f"('d{index:04d}', 't{index:06d}', 'g{index % 6}', "
            f"'s{index % 5}', {index}, '{vector}')"
        )
    for start in range(0, 12_000, 1_000):
        values = ",".join(
            f"('t{index:06d}','g{index % 6}','s{index % 5}',"
            f"'r{index % 9}','tenant {index}')"
            for index in range(start, min(start + 1_000, 12_000))
        )
        engine.execute(
            "INSERT INTO dims (id, grp, sub, region, name) VALUES " + values
        )
    engine.execute(
        "INSERT INTO docs (id, tenant, grp, sub, n, embedding) VALUES "
        "('d9999', 'missing', 'g0', 's0', 1, '[0,0,0,0]')"
    )
    yield db, engine
    db.close()


def _reference(engine, kind, limit):
    """Top-k docs joined to dims through two cheap primary-key reads."""
    docs = engine.execute(
        "SELECT id, tenant FROM docs ORDER BY embedding <-> $1 LIMIT 500",
        [WIDE_QUERY],
    ).rows
    rows = []
    for doc_id, tenant in docs:
        name = engine.execute(
            "SELECT name FROM dims WHERE id = ?", [tenant]
        ).rows
        if name:
            rows.append((doc_id, name[0][0]))
        elif kind == "LEFT JOIN":
            rows.append((doc_id, None))
        if len(rows) == limit:
            break
    return sorted(rows)


@pytest.mark.parametrize("kind", ["JOIN", "LEFT JOIN"])
def test_large_right_side_pk_join_matches_a_primary_key_reference(large, kind):
    _, engine = large
    sql = (
        f"SELECT d.id, t.name FROM docs d {kind} dims t "
        "ON d.tenant = t.id ORDER BY d.embedding <-> $1 LIMIT 12"
    )
    plan = json.loads(engine.execute("EXPLAIN " + sql, [WIDE_QUERY]).rows[0][0])
    assert plan["strategy"] == "vector_join"
    rows = engine.execute(sql, [WIDE_QUERY]).rows
    assert sorted(rows) == _reference(engine, kind, 12)
    if kind == "LEFT JOIN":
        assert ("d9999", None) in rows
    else:
        assert ("d9999", None) not in rows


def test_vector_join_reads_the_large_right_side_by_probe(large, monkeypatch):
    _, engine = large
    calls = []
    original = Engine._relation_rows

    def recording(self, *args, **kwargs):
        calls.append((kwargs.get("extra_keys"), kwargs.get("extra_filter")))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Engine, "_relation_rows", recording)
    sql = (
        "SELECT d.id, t.name FROM docs d JOIN dims t ON d.tenant = t.id "
        "ORDER BY d.embedding <-> $1 LIMIT 7"
    )
    assert len(engine.execute(sql, [WIDE_QUERY]).rows) == 7
    probed = [call for call in calls if call[0] or call[1]]
    assert probed, "the large right side was materialized instead of probed"
    keys, filters = probed[-1]
    assert keys and filters is None
    assert len(keys) <= 7


def test_vector_search_returns_only_the_queried_table(large):
    _, engine = large
    rows = engine.execute(
        "SELECT id FROM docs ORDER BY embedding <-> $1 LIMIT 20", [WIDE_QUERY]
    ).rows
    ids = {row[0] for row in engine.execute("SELECT id FROM docs").rows}
    assert len(rows) == 20
    assert {row[0] for row in rows} <= ids
    # The same store holds 12,000 dims rows under their own key prefix.
    assert len(ids) == 121


def test_vector_join_driving_rows_stay_inside_the_table(tmp_path):
    """An unprefixed table shares its store with declared tables."""
    import numpy as np

    db = MyceliumDB.open(
        tmp_path / "shared.npz",
        dim=4,
        index="flat",
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    engine = Engine(db, catalog, dialect="sqlite")
    engine.execute(
        "CREATE TABLE dims (id TEXT PRIMARY KEY, tenant TEXT, embedding BLOB)"
    )
    rng = np.random.default_rng(11)
    db.put_many(
        [f"d{index:03d}" for index in range(20)],
        rng.standard_normal((20, 4)).astype(np.float32),
        [{"tenant": "t0"} for _ in range(20)],
    )
    for index in range(5):
        engine.execute(
            "INSERT INTO dims (id, tenant, embedding) VALUES "
            f"('t{index}', 't0', '[0,0,0,0]')"
        )
    try:
        sql = (
            "SELECT d.id FROM documents d JOIN dims t ON d.tenant = t.id "
            "ORDER BY d.embedding <-> '[0,0,0,0]' LIMIT 3"
        )
        rows = engine.execute(sql).rows
        assert len(rows) == 3
        assert all(row[0].startswith("d") for row in rows)
    finally:
        db.close()
