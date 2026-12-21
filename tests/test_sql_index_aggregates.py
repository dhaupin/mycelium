"""``count``/``sum``/``avg``/``min``/``max`` answered from the payload index."""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

DIALECTS = ("postgres", "mysql", "sqlite")

QUERIES = (
    "SELECT count(*), sum(n), avg(n), min(n), max(n) FROM t",
    "SELECT sum(n) FROM t",
    "SELECT avg(n) FROM t",
    "SELECT min(n) FROM t",
    "SELECT max(n) FROM t",
    "SELECT min(s), max(s) FROM t",
    "SELECT count(DISTINCT s), count(s), count(*) FROM t",
    "SELECT count(DISTINCT n) FROM t",
    "SELECT sum(n) AS total, avg(n) AS mean FROM t",
    "SELECT sum(n) FROM t WHERE s = 'a'",
    "SELECT avg(n) FROM t WHERE n > 5",
    "SELECT min(n), max(n) FROM t WHERE s = 'b'",
    "SELECT count(*), count(s) FROM t WHERE n >= 3",
    # Refused shapes must still answer correctly.
    "SELECT sum(DISTINCT n) FROM t",
    "SELECT sum(n) FROM t GROUP BY s",
    "SELECT sum(n) FROM t ORDER BY 1",
    "SELECT sum(n) FROM t LIMIT 1",
    "SELECT sum(n) FROM t HAVING sum(n) > 0",
    "SELECT count(*) FROM t",
    "SELECT max(id) FROM t",
    "SELECT sum(f) FROM t",
    "SELECT avg(f) FROM t",
    "SELECT min(f), max(f) FROM t",
)


def build(path, indexed, count=40):
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    keys = [f"k{index:03d}" for index in range(count)]
    vectors = [[1.0, float(index)] for index in range(count)]
    payloads = []
    for index in range(count):
        payload = {"n": (index * 7) % 13, "f": (index % 11) / 2}
        # Every fifth row carries no text field at all.
        if index % 5:
            payload["s"] = "abc"[index % 3]
        payloads.append(payload)
    db.put_many(keys, vectors, payloads)
    if indexed:
        db.build_payload_index()
    return db, Catalog.from_store(db, table="t", key="id", vector="v")


def answer(db, catalog, dialect, sql, disable=False):
    engine = Engine(db, catalog, dialect=dialect)
    if disable:
        engine._fast_aggregates = lambda *args, **kwargs: None
    return [tuple(row) for row in engine.execute(sql).rows]


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("sql", QUERIES)
def test_the_indexed_answer_matches_the_row_path(tmp_path, dialect, sql):
    db, catalog = build(tmp_path / "aggregates.npz", indexed=True)
    try:
        fast = answer(db, catalog, dialect, sql)
        slow = answer(db, catalog, dialect, sql, disable=True)
    finally:
        db.close()
    assert fast == slow


@pytest.mark.parametrize("dialect", DIALECTS)
def test_an_unindexed_store_answers_the_same(tmp_path, dialect):
    indexed_db, indexed_catalog = build(tmp_path / "indexed.npz", indexed=True)
    plain_db, plain_catalog = build(tmp_path / "plain.npz", indexed=False)
    sql = "SELECT count(*), sum(n), avg(n), min(n), max(n) FROM t"
    try:
        indexed = answer(indexed_db, indexed_catalog, dialect, sql)
        plain = answer(plain_db, plain_catalog, dialect, sql)
    finally:
        indexed_db.close()
        plain_db.close()
    assert indexed == plain


@pytest.mark.parametrize("dialect", DIALECTS)
def test_empty_store_answers_null_for_sum_and_avg(tmp_path, dialect):
    db, catalog = build(tmp_path / "empty.npz", indexed=True)
    try:
        db.clear()
        db.build_payload_index()
        rows = answer(
            db, catalog, dialect, "SELECT count(*), sum(n), avg(n) FROM t"
        )
    finally:
        db.close()
    assert rows == [(0, None, None)]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_float_sums_keep_the_row_path(tmp_path, dialect):
    db, catalog = build(tmp_path / "floats.npz", indexed=True)
    try:
        rows = answer(db, catalog, dialect, "SELECT sum(f), avg(f) FROM t")
    finally:
        db.close()
    assert rows[0][0] == pytest.approx(sum((index % 11) / 2 for index in range(40)))


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_filtered_sum_uses_the_exact_candidate_set(tmp_path, dialect):
    db, catalog = build(tmp_path / "filtered.npz", indexed=True)
    try:
        rows = answer(db, catalog, dialect, "SELECT sum(n) FROM t WHERE s = 'a'")
    finally:
        db.close()
    expected = sum(
        (index * 7) % 13 for index in range(40) if index % 5 and "abc"[index % 3] == "a"
    )
    assert rows == [(expected,)]


def test_mysql_rounds_an_integer_average(tmp_path):
    """The index answer keeps MySQL's four-decimal average rule."""
    db, catalog = build(tmp_path / "rounding.npz", indexed=True)
    try:
        rows = answer(db, catalog, "mysql", "SELECT avg(n) FROM t")
    finally:
        db.close()
    mean = sum((index * 7) % 13 for index in range(40)) / 40
    assert rows == [(round(mean, 4),)]
