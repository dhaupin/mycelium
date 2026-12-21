"""``GROUP BY`` counts and ``count(DISTINCT col)`` from the payload index."""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

DIALECTS = ("postgres", "mysql", "sqlite")

QUERIES = (
    "SELECT s, count(*) FROM t GROUP BY s",
    "SELECT count(*) AS n, s FROM t GROUP BY s",
    "SELECT s, count(s) FROM t GROUP BY s",
    "SELECT n, count(*) FROM t GROUP BY n",
    "SELECT b, count(*) FROM t GROUP BY b",
    "SELECT s, count(*) FROM t WHERE n > 10 GROUP BY s",
    "SELECT s, count(*) FROM t WHERE s = 'a' GROUP BY s",
    "SELECT s, count(*) FROM t WHERE s <> 'a' GROUP BY s",
    "SELECT s, count(*) FROM t GROUP BY s LIMIT 2",
    "SELECT s, count(*) FROM t GROUP BY s LIMIT 2 OFFSET 1",
    "SELECT count(DISTINCT s) FROM t",
    "SELECT count(s) FROM t",
    "SELECT count(DISTINCT n) FROM t",
    "SELECT count(DISTINCT s) FROM t WHERE n > 10",
    "SELECT count(DISTINCT n) FROM t WHERE s = 'a'",
    "SELECT count(DISTINCT b) FROM t",
    # Refused shapes still have to answer correctly.
    "SELECT s, count(*) FROM t GROUP BY s ORDER BY s",
    "SELECT s, n, count(*) FROM t GROUP BY s, n",
    "SELECT s, count(*) FROM t GROUP BY s HAVING count(*) > 1",
    "SELECT id, count(*) FROM t GROUP BY id",
    "SELECT count(DISTINCT id) FROM t",
    "SELECT count(*) FROM t",
)


def build(path, indexed, count=40):
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    keys = [f"k{index:03d}" for index in range(count)]
    vectors = [[1.0, float(index)] for index in range(count)]
    payloads = []
    for index in range(count):
        payload = {"n": (index * 7) % 13}
        # Every fifth row carries no text field at all, and every seventh is
        # an explicit null: SQL groups both as NULL.
        if index % 5:
            payload["s"] = None if index % 7 == 0 else "abc"[index % 3]
        payload["b"] = index % 2 == 0
        payloads.append(payload)
    db.put_many(keys, vectors, payloads)
    if indexed:
        db.build_payload_index()
    return db, Catalog.from_store(db, table="t", key="id", vector="v")


def answer(db, catalog, dialect, sql):
    return [tuple(row) for row in Engine(db, catalog, dialect=dialect).execute(sql).rows]


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("sql", QUERIES)
def test_the_indexed_answer_matches_the_row_path(tmp_path, dialect, sql):
    fast_db, fast_catalog = build(tmp_path / "fast.npz", indexed=True)
    slow_db, slow_catalog = build(tmp_path / "slow.npz", indexed=False)
    try:
        fast = answer(fast_db, fast_catalog, dialect, sql)
        slow = answer(slow_db, slow_catalog, dialect, sql)
    finally:
        fast_db.close()
        slow_db.close()
    assert fast == slow


@pytest.mark.parametrize("dialect", DIALECTS)
def test_absent_and_null_text_share_one_group(tmp_path, dialect):
    db, catalog = build(tmp_path / "nulls.npz", indexed=True)
    try:
        rows = answer(
            db, catalog, dialect, "SELECT s, count(*) FROM t GROUP BY s"
        )
    finally:
        db.close()
    null_group = [row for row in rows if row[0] is None]
    assert len(null_group) == 1
    assert null_group[0][1] == sum(
        1 for index in range(40) if not index % 5 or index % 7 == 0
    )


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_filter_drops_empty_groups(tmp_path, dialect):
    db, catalog = build(tmp_path / "filtered.npz", indexed=True)
    try:
        rows = answer(
            db,
            catalog,
            dialect,
            "SELECT s, count(*) FROM t WHERE s = 'a' GROUP BY s",
        )
    finally:
        db.close()
    assert [row[0] for row in rows] == ["a"]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_distinct_count_ignores_nulls(tmp_path, dialect):
    db, catalog = build(tmp_path / "distinct.npz", indexed=True)
    try:
        rows = answer(db, catalog, dialect, "SELECT count(DISTINCT s) FROM t")
        counted = answer(db, catalog, dialect, "SELECT count(s) FROM t")
    finally:
        db.close()
    assert rows == [(3,)]
    assert counted[0][0] == sum(
        1 for index in range(40) if index % 5 and index % 7 != 0
    )


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_committed_write_updates_the_groups(tmp_path, dialect):
    """Staged rows stay invisible until the commit updates the index."""
    db, catalog = build(tmp_path / "txn.npz", indexed=True)
    try:
        engine = Engine(db, catalog, dialect=dialect)
        before = [tuple(row) for row in engine.execute(
            "SELECT s, count(*) FROM t GROUP BY s"
        ).rows]
        with db.transaction() as txn:
            txn.put("k000", [1.0, 0.0], {"n": 0, "s": "zzz", "b": True})
            staged = [tuple(row) for row in engine.execute(
                "SELECT s, count(*) FROM t GROUP BY s"
            ).rows]
        after = [tuple(row) for row in engine.execute(
            "SELECT s, count(*) FROM t GROUP BY s"
        ).rows]
    finally:
        db.close()
    assert staged == before
    assert ("zzz", 1) in after
    assert sum(count for _value, count in after) == sum(
        count for _value, count in before
    )
