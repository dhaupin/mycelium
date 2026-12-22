"""Join-key probes for a wide filtered side, and calibrated recall.

A join whose driving side is filtered to many rows with many distinct join keys
probes the other side in bounded rounds instead of materializing it. A
primary-key join column is probed by storage key, because the key is not in the
payload. ``Engine(calibration=...)`` feeds a measured search plan to vector
``ORDER BY`` queries.
"""

import json
from dataclasses import replace

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.search_calibration import SearchCalibration
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import (
    MAX_JOIN_INDEX_VALUES,
    Engine,
    JoinProbe,
)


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
    rng = np.random.default_rng(20261220)
    docs = _open(tmp_path / "docs.npz", 8)
    count = 600
    docs.put_many(
        [f"d{index:04d}" for index in range(count)] + ["d9999"],
        rng.standard_normal((count + 1, 8)).astype(np.float32),
        [
            {
                "tenant": f"t{index % 300}",
                "region": f"r{index % 7}",
                "n": index,
            }
            for index in range(count)
        ]
        + [{"tenant": "t999", "region": "r0", "n": count}],
    )
    tenants = _open(tmp_path / "tenants.npz", 2)
    tenants.put_many(
        [f"t{index}" for index in range(300)],
        rng.standard_normal((300, 2)),
        [
            {"name": f"Tenant {index}", "region": f"r{index % 7}"}
            for index in range(300)
        ],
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


def rows(engine, sql, params=None):
    return engine.execute(sql, params).rows


def fallback_rows(engine, sql, params=None):
    """Disable the probe with a right-side predicate that keeps every row."""
    return rows(engine, sql.replace("WHERE ", "WHERE t.name LIKE '%' AND "), params)


def scan_rows(engine, sql, params=None):
    """Disable the probe by hiding the driving table behind a subquery."""
    return rows(
        engine, sql.replace("FROM documents d", "FROM (SELECT * FROM documents) d")
    )


def _probe(engine, sql, side="left"):
    statement = engine._parse_cached(sql)
    item = statement.from_item
    source = item.left if side == "left" else item.right
    source_rows, source_columns = engine._relation_rows(
        source, {}, [], where=statement.where
    )
    return engine._join_index_probe(
        item,
        source_rows,
        source_columns,
        {},
        statement.where,
        source_side=side,
    )


def test_primary_key_join_probes_storage_keys(engine):
    sql = (
        "SELECT d.id, t.name FROM documents d JOIN tenants t "
        "ON d.tenant = t.id WHERE d.n < 10 LIMIT 100"
    )
    probe = _probe(engine, sql)
    assert isinstance(probe, JoinProbe)
    assert not probe.filters
    assert probe.keys == tuple(sorted(f"t{index}" for index in range(10)))


def test_primary_key_join_matches_scan_baseline(engine):
    sql = (
        "SELECT d.id, t.name FROM documents d JOIN tenants t "
        "ON d.tenant = t.id WHERE d.n < 200 ORDER BY d.id"
    )
    assert rows(engine, sql) == fallback_rows(engine, sql)
    assert len(rows(engine, sql)) == 200


def test_wide_primary_key_join_count_matches(engine):
    sql = (
        "SELECT count(*) FROM documents d JOIN tenants t "
        "ON d.tenant = t.id WHERE d.n < 400"
    )
    assert rows(engine, sql) == fallback_rows(engine, sql) == ((400,),)


def test_left_join_keeps_unmatched_rows_through_the_probe(engine):
    sql = (
        "SELECT d.id, t.name FROM documents d LEFT JOIN tenants t "
        "ON d.tenant = t.id WHERE d.n >= 599 ORDER BY d.id"
    )
    expected = scan_rows(engine, sql)
    assert rows(engine, sql) == expected
    assert expected == (("d0599", "Tenant 299"), ("d9999", None))


def test_right_side_probe_still_prunes_the_left_side(engine):
    sql = (
        "SELECT d.id, t.name FROM documents d JOIN tenants t "
        "ON d.tenant = t.id WHERE t.region = 'r3' ORDER BY d.id"
    )
    probe = _probe(engine, sql, side="right")
    assert isinstance(probe, JoinProbe)
    assert probe.filters
    assert rows(engine, sql) == fallback_rows(engine, sql)


def test_payload_join_key_is_chunked(tmp_path):
    """A non-key join column uses payload filters in bounded chunks."""
    count = MAX_JOIN_INDEX_VALUES + 104
    target = 12_000
    docs = _open(tmp_path / "wide.npz", 2)
    docs.put_many(
        [f"d{index:05d}" for index in range(count)],
        np.zeros((count, 2)),
        [{"n": index} for index in range(count)],
    )
    codes = _open(tmp_path / "codes.npz", 2)
    codes.put_many(
        [f"c{index:05d}" for index in range(target)],
        np.zeros((target, 2)),
        [{"code": index, "label": f"c{index}"} for index in range(target)],
    )
    catalog = Catalog.from_store(docs, table="documents", key="id", vector="embedding")
    extra = Catalog.from_store(codes, table="codes", key="id", vector="embedding")
    catalog.add(replace(extra.table("codes"), db=codes))
    engine = Engine(docs, catalog)
    try:
        sql = (
            "SELECT d.id, c.label FROM documents d JOIN codes c "
            f"ON d.n = c.code WHERE d.n < {count} LIMIT 5"
        )
        probe = _probe(engine, sql)
        assert isinstance(probe, JoinProbe)
        assert not probe.keys
        assert len(probe.filters) == 2
        assert rows(engine, sql) == (
            ("d00000", "c0"),
            ("d00001", "c1"),
            ("d00002", "c2"),
            ("d00003", "c3"),
            ("d00004", "c4"),
        )
        narrow = sql.replace(f"d.n < {count}", "d.n < 10")
        assert len(_probe(engine, narrow).filters) == 1
    finally:
        codes.close()
        docs.close()


def test_composite_join_key_probe(engine, tmp_path):
    pairs = _open(tmp_path / "pairs.npz", 2)
    keys = [f"p{index:03d}" for index in range(300)]
    pairs.put_many(
        keys,
        np.zeros((300, 2)),
        [
            {"code": index, "region": f"r{index % 7}", "label": f"L{index}"}
            for index in range(300)
        ],
    )
    catalog = Catalog.from_store(
        engine.db, table="documents", key="id", vector="embedding"
    )
    extra = Catalog.from_store(pairs, table="pairs", key="id", vector="embedding")
    catalog.add(replace(extra.table("pairs"), db=pairs))
    wide = Engine(engine.db, catalog)
    try:
        sql = (
            "SELECT d.id, p.label FROM documents d JOIN pairs p "
            "ON d.n = p.code AND d.region = p.region "
            "WHERE d.n < 60 ORDER BY d.id"
        )
        probe = _probe(wide, sql)
        assert isinstance(probe, JoinProbe)
        assert not probe.keys
        assert len(probe.filters) == 1
        assert wide.execute(sql).rows == wide.execute(
            sql.replace("WHERE ", "WHERE p.label LIKE 'L%' AND ")
        ).rows
    finally:
        pairs.close()


def test_probe_is_used_when_both_sides_are_filtered(engine):
    sql = (
        "SELECT d.id, t.name FROM documents d JOIN tenants t "
        "ON d.tenant = t.id WHERE d.n < 10 AND t.region = 'r1'"
    )
    probe = _probe(engine, sql)
    assert isinstance(probe, JoinProbe)
    assert probe.keys == tuple(f"t{index}" for index in range(10))
    assert rows(engine, sql) == fallback_rows(engine, sql)
    assert rows(engine, sql) == (("d0001", "Tenant 1"), ("d0008", "Tenant 8"))


def test_probe_is_skipped_for_too_many_keys_when_both_sides_are_filtered(
    tmp_path,
):
    count = MAX_JOIN_INDEX_VALUES + 1
    docs = _open(tmp_path / "many.npz", 2)
    tenants = _open(tmp_path / "few.npz", 2)
    docs.put_many(
        [f"d{index:05d}" for index in range(count)],
        np.zeros((count, 2)),
        [{"tenant": f"t{index:05d}", "n": index} for index in range(count)],
    )
    tenants.put_many(
        [f"t{index:05d}" for index in range(count)],
        np.zeros((count, 2)),
        [{"region": "r0", "name": f"T{index}"} for index in range(count)],
    )
    catalog = Catalog.from_store(docs, table="documents", key="id", vector="embedding")
    extra = Catalog.from_store(
        tenants, table="tenants", key="id", vector="embedding"
    )
    catalog.add(replace(extra.table("tenants"), db=tenants))
    wide = Engine(docs, catalog)
    try:
        sql = (
            "SELECT d.id, t.name FROM documents d JOIN tenants t "
            "ON d.tenant = t.id WHERE d.n >= 0 AND t.region = 'r0' LIMIT 3"
        )
        assert _probe(wide, sql) is None
        assert wide.execute(sql).rows == (
            ("d00000", "T0"),
            ("d00001", "T1"),
            ("d00002", "T2"),
        )
    finally:
        tenants.close()
        docs.close()


def test_probe_is_skipped_without_a_driving_filter(engine):
    sql = "SELECT d.id, t.name FROM documents d JOIN tenants t ON d.tenant = t.id"
    assert _probe(engine, sql) is None


def _calibration(tmp_path, index="e8ivf", dim=8):
    receipt = {
        "schema": "mycelium-search-perf@1",
        "index": index,
        "corpus": {"dim": dim},
        "rows": [
            {
                "plan": {"nprobe": 8, "candidates": 150},
                "recall_at_10": 0.99,
                "p50_ms": 1.0,
                "p99_ms": 2.0,
                "qps": 100.0,
                "bytes_per_query": 1024,
            }
        ],
    }
    path = tmp_path / "calibration.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    return path


def test_engine_calibration_applies_to_vector_order(tmp_path):
    rng = np.random.default_rng(7)
    db = MyceliumDB.open(
        tmp_path / "cal.npz",
        dim=8,
        index="e8ivf",
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        [f"k{index:03d}" for index in range(200)],
        rng.standard_normal((200, 8)),
        [{"n": index} for index in range(200)],
    )
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    engine = Engine(db, catalog, calibration=_calibration(tmp_path))
    try:
        assert engine.calibration is not None
        result = engine.execute(
            "SELECT id FROM documents ORDER BY embedding <-> $1 LIMIT 3",
            [np.zeros(8)],
        )
        assert len(result.rows) == 3
        plan = engine.execute(
            "EXPLAIN ANALYZE SELECT id FROM documents "
            "ORDER BY embedding <-> $1 LIMIT 3",
            [np.zeros(8)],
        ).rows
        search = json.loads(plan[0][0])["execution"]["search"]
        assert search["nprobe"] == 8
        assert search["candidates"] == 150
        assert search["estimated_recall"] == 0.99
        assert engine.calibration_for(db) is not None
        assert engine.fork().calibration is engine.calibration
    finally:
        db.close()


def test_calibration_mismatch_is_ignored_per_database(tmp_path):
    rng = np.random.default_rng(11)
    db = MyceliumDB.open(
        tmp_path / "flat.npz",
        dim=8,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        [f"k{index:03d}" for index in range(50)],
        rng.standard_normal((50, 8)),
        [{"n": index} for index in range(50)],
    )
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    calibration = SearchCalibration.from_receipt(_calibration(tmp_path))
    engine = Engine(db, catalog, calibration=calibration)
    try:
        assert engine.calibration_for(db) is None
        result = engine.execute(
            "SELECT id FROM documents ORDER BY embedding <-> $1 LIMIT 3",
            [np.zeros(8)],
        )
        assert len(result.rows) == 3
    finally:
        db.close()


def _declared_pair_store(tmp_path, rows=400):
    """A store whose dimension table has a composite primary key."""
    db = _open(tmp_path / "declared.npz", 8)
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    engine = Engine(db, catalog, dialect="sqlite")
    engine.execute(
        "CREATE TABLE docs (id TEXT PRIMARY KEY, grp TEXT NOT NULL, "
        "sub TEXT NOT NULL, n INTEGER NOT NULL, embedding BLOB)"
    )
    engine.execute(
        "CREATE TABLE pairs (grp TEXT NOT NULL, sub TEXT NOT NULL, label TEXT, "
        "PRIMARY KEY (grp, sub))"
    )
    rng = np.random.default_rng(5)
    for index in range(rows):
        vector = ",".join(f"{value:.4f}" for value in rng.standard_normal(8))
        engine.execute(
            "INSERT INTO docs (id, grp, sub, n, embedding) VALUES "
            f"('d{index:04d}', 'g{index % 20}', 's{index % 7}', {index}, "
            f"'{vector}')"
        )
    for group in range(20):
        for sub in range(7):
            engine.execute(
                "INSERT INTO pairs (grp, sub, label) VALUES "
                f"('g{group}', 's{sub}', 'L{group}-{sub}')"
            )
    return db, engine


def test_composite_primary_key_target_is_probed_by_storage_key(tmp_path):
    db, engine = _declared_pair_store(tmp_path)
    try:
        sql = (
            "SELECT d.id, p.label FROM docs d JOIN pairs p "
            "ON d.grp = p.grp AND d.sub = p.sub "
            "WHERE d.n < 40 ORDER BY d.id"
        )
        probe = _probe(engine, sql)
        assert isinstance(probe, JoinProbe)
        assert probe.filters == ()
        assert probe.keys
        assert all(key.startswith("pairs\x1f") for key in probe.keys)
        rows = engine.execute(sql).rows
        assert rows == engine.execute(
            "SELECT d.id, p.label FROM (SELECT * FROM docs) d JOIN pairs p "
            "ON d.grp = p.grp AND d.sub = p.sub "
            "WHERE d.n < 40 ORDER BY d.id"
        ).rows
        assert len(rows) == 40
        assert rows[0][1].startswith("L")
    finally:
        db.close()


def test_partial_composite_key_still_materializes(tmp_path):
    db, engine = _declared_pair_store(tmp_path)
    try:
        sql = (
            "SELECT d.id, p.label FROM docs d JOIN pairs p ON d.grp = p.grp "
            "WHERE d.n < 40 ORDER BY d.id"
        )
        # One key column is not unique on the target, so the join must fan out.
        assert _probe(engine, sql) is None
        assert len(engine.execute(sql).rows) == 40 * 7
    finally:
        db.close()
