"""T458-PERF-FB6D3: exact payload pushdown for non-point UPDATE/DELETE."""

from __future__ import annotations

import hashlib
import json

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def _open(tmp_path, name: str, dialect: str = "sqlite"):
    db = MyceliumDB.open(
        tmp_path / name,
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog(), dialect=dialect)
    return db, engine


def _key(i: int) -> str:
    return f"k{i:03d}"


def _seed_docs(engine, rows: int = 80) -> None:
    engine.execute(
        "CREATE TABLE docs ("
        "id TEXT PRIMARY KEY, tenant TEXT NOT NULL, n INTEGER NOT NULL, "
        "r INTEGER NOT NULL, price REAL NOT NULL, s TEXT NOT NULL, note TEXT)"
    )
    for start in range(0, rows, 1000):
        values = ", ".join(
            "("
            f"'{_key(i)}', 't{i % 4}', {i % 10}, {i}, {round(i * 0.25, 2)}, "
            f"'name{i % 6}', "
            + ("NULL" if i % 3 == 0 else f"'note{i % 5}'")
            + ")"
            for i in range(start, min(start + 1000, rows))
        )
        engine.execute(
            "INSERT INTO docs (id, tenant, n, r, price, s, note) VALUES "
            + values
        )


def _state(engine, table: str = "docs", order: str = "id") -> tuple:
    return engine.execute(f"SELECT * FROM {table} ORDER BY {order}").rows


def _digest(rows) -> str:
    return hashlib.sha256(
        json.dumps([list(row) for row in rows], default=str).encode()
    ).hexdigest()


def _pair(tmp_path, *, rows: int = 80, dialect: str = "sqlite"):
    fast_db, fast = _open(tmp_path, f"fast-{dialect}.npz", dialect)
    full_db, full = _open(tmp_path, f"full-{dialect}.npz", dialect)
    _seed_docs(fast, rows)
    _seed_docs(full, rows)
    fast_db.build_payload_index()
    full_db.build_payload_index()
    full._write_pushdown_filter = lambda *args, **kwargs: None
    return fast_db, fast, full_db, full


def _run(engine, sql: str, params=None):
    return engine.execute(sql, params)


@pytest.mark.parametrize("dialect", ("postgres", "mysql", "sqlite"))
def test_update_and_delete_pushdown_matches_full_scan(tmp_path, dialect):
    fast_db, fast, full_db, full = _pair(tmp_path, dialect=dialect)
    try:
        statements = (
            (
                "UPDATE docs SET price = price + 1.0 "
                "WHERE tenant = 't1' AND n = 3",
                None,
            ),
            (
                "UPDATE docs SET price = price + 2.0 "
                "WHERE n = 1 OR n = 4",
                None,
            ),
            (
                "UPDATE docs SET price = price + 3.0 "
                "WHERE r >= 20 AND r < 50",
                None,
            ),
            (
                "UPDATE docs SET price = price + 4.0 "
                "WHERE r BETWEEN 10 AND 25",
                None,
            ),
            (
                "UPDATE docs SET price = price + 5.0 "
                "WHERE s IN ('name1', 'name3')",
                None,
            ),
            (
                "UPDATE docs SET note = 'changed' "
                "WHERE note IS NULL",
                None,
            ),
            (
                "DELETE FROM docs WHERE note IS NOT NULL AND n = 2",
                None,
            ),
            (
                "UPDATE docs SET price = price + 6.0 "
                "WHERE s = 'name1' OR (tenant = 't2' AND n = 2)",
                None,
            ),
            (
                "UPDATE docs SET price = price + 7.0 "
                "WHERE n + 0 = 3",
                None,
            ),
        )
        for sql, params in statements:
            expected = _run(fast, sql, params)
            actual = _run(full, sql, params)
            assert (expected.tag, expected.rows) == (actual.tag, actual.rows)
            assert _state(fast) == _state(full)
        assert _digest(_state(fast)) == _digest(_state(full))
        assert fast_db.verify()["payload_index_ok"] is True
    finally:
        fast_db.close()
        full_db.close()


def test_equality_pushdown_filters_are_used_and_exact(tmp_path):
    db, engine = _open(tmp_path, "filter.npz")
    try:
        _seed_docs(engine, 80)
        db.build_payload_index()
        seen = []
        original = db.store.payload_plan

        def spy(where):
            seen.append(where)
            return original(where)

        db.store.payload_plan = spy
        result = engine.execute(
            "UPDATE docs SET price = price + 1.0 "
            "WHERE tenant = ? AND n = ?",
            ["t1", 3],
        )
        assert result.tag == "UPDATE 4"
        assert {"$and": [{"tenant": "t1"}, {"n": 3}]} in seen
        assert engine.execute(
            "SELECT id FROM docs WHERE tenant = 't1' AND n = 3 ORDER BY id"
        ).rows == ((_key(13),), (_key(33),), (_key(53),), (_key(73),))
        seen.clear()
        result = engine.execute(
            "DELETE FROM docs WHERE s = ? AND note IS NULL",
            ["name3"],
        )
        assert result.tag == "DELETE 13"
        assert any("name3" in json.dumps(item) for item in seen)
        assert engine.execute(
            "SELECT count(*) FROM docs WHERE s = 'name3' AND note IS NULL"
        ).rows == ((0,),)
    finally:
        db.close()


def test_or_and_range_filters_reach_the_scan(tmp_path):
    db, engine = _open(tmp_path, "filters.npz")
    try:
        _seed_docs(engine, 80)
        db.build_payload_index()
        seen = []
        original = db.store.payload_plan

        def spy(where):
            seen.append(where)
            return original(where)

        db.store.payload_plan = spy
        engine.execute(
            "UPDATE docs SET price = price + 1.0 WHERE n = 1 OR n = 4"
        )
        assert {"$or": [{"n": 1}, {"n": 4}]} in seen
        seen.clear()
        engine.execute(
            "DELETE FROM docs WHERE r >= 20 AND r < 30"
        )
        assert seen == [{"$and": [{"r": {"$gte": 20}}, {"r": {"$lt": 30}}]}]
    finally:
        db.close()


def test_mixed_kind_range_falls_back_to_the_full_scan(tmp_path):
    fast_db, fast, full_db, full = _pair(tmp_path, rows=0, dialect="sqlite")
    try:
        for engine in (fast, full):
            engine.execute(
                "CREATE TABLE mixed (id TEXT PRIMARY KEY, n INTEGER, "
                "tenant TEXT NOT NULL)"
            )
            engine.execute(
                "INSERT INTO mixed VALUES "
                "('m1', 2, 't1'), ('m2', 5, 't2'), ('m3', 'text', 't3'), "
                "('m4', 9, 't4')"
            )
        fast_db.build_payload_index()
        full_db.build_payload_index()
        full._write_pushdown_filter = lambda *args, **kwargs: None
        filter_for_range = fast._write_pushdown_filter(
            fast._table("mixed"),
            fast_db,
            fast._parse_cached("UPDATE mixed SET tenant = tenant WHERE n > 4").where,
            None,
        )
        assert filter_for_range is None
        seen = []
        original = fast_db._scan_ref_page

        def spy(*args, **kwargs):
            seen.append(kwargs.get("where"))
            return original(*args, **kwargs)

        fast_db._scan_ref_page = spy
        result = fast.execute(
            "UPDATE mixed SET tenant = 'changed' WHERE n > 4"
        )
        assert result.tag == "UPDATE 3"
        assert all(where is None for where in seen)
        full.execute("UPDATE mixed SET tenant = 'changed' WHERE n > 4")
        assert _state(fast, "mixed") == _state(full, "mixed")
        assert _state(fast, "mixed") == (
            ("m1", 2, "t1"),
            ("m2", 5, "changed"),
            ("m3", "text", "changed"),
            ("m4", 9, "changed"),
        )
    finally:
        fast_db.close()
        full_db.close()


def test_missing_and_null_payload_fields_match_the_full_scan(tmp_path):
    fast_db, fast = _open(tmp_path, "nullable-fast.npz", "postgres")
    full_db, full = _open(tmp_path, "nullable-full.npz", "postgres")
    try:
        payloads = [
            ("k0", {"n": 1, "s": None}),
            ("k1", {"n": 2}),
            ("k2", {"n": 3, "s": "a"}),
            ("k3", {"n": 4, "s": "b"}),
        ]
        for db, engine in ((fast_db, fast), (full_db, full)):
            db.put_many(
                [key for key, _ in payloads],
                [[0.0, 0.0]] * len(payloads),
                [payload for _, payload in payloads],
            )
            engine.catalog = Catalog.from_store(
                db, table="t", key="id", vector=None, sample=10
            )
            engine.db = db
        fast_db.build_payload_index()
        full_db.build_payload_index()
        full._write_pushdown_filter = lambda *args, **kwargs: None
        for sql, params in (
            ("UPDATE t SET n = n + 10 WHERE s IS NULL RETURNING id", None),
            ("DELETE FROM t WHERE s <> 'a'", None),
            ("UPDATE t SET n = n + 1 WHERE s = 'a'", None),
        ):
            a = fast.execute(sql, params)
            b = full.execute(sql, params)
            assert (a.tag, a.rows) == (b.tag, b.rows)
            assert _state(fast, "t") == _state(full, "t")
    finally:
        fast_db.close()
        full_db.close()


def test_triggers_key_change_and_returning_still_see_every_row(tmp_path):
    fast_db, fast, full_db, full = _pair(tmp_path, rows=80, dialect="sqlite")
    try:
        for engine in (fast, full):
            engine.execute(
                "CREATE TABLE audit ("
                "seq INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT)"
            )
            engine.execute(
                "CREATE TRIGGER docs_after_update AFTER UPDATE ON docs "
                "BEGIN INSERT INTO audit (doc_id) VALUES (NEW.id); END"
            )
        fast.execute(
            "UPDATE docs SET price = price + 1.0 "
            "WHERE tenant = 't1' AND n = 3 RETURNING id, price"
        )
        full.execute(
            "UPDATE docs SET price = price + 1.0 "
            "WHERE tenant = 't1' AND n = 3 RETURNING id, price"
        )
        assert _state(fast) == _state(full)
        assert _state(fast, "audit", order="seq") == _state(
            full, "audit", order="seq"
        )
        assert len(_state(fast, "audit", order="seq")) == 4
    finally:
        fast_db.close()
        full_db.close()


def test_transaction_update_delete_with_staged_rows_matches_full_scan(tmp_path):
    fast_db, fast, full_db, full = _pair(tmp_path, rows=40, dialect="sqlite")
    try:
        for engine in (fast, full):
            engine.execute("BEGIN")
            engine.execute(
                "INSERT INTO docs (id, tenant, n, r, price, s, note) "
                "VALUES ('k999', 't1', 3, 999, 1.0, 'staged', NULL)"
            )
            engine.execute(
                "UPDATE docs SET price = price + 1.0 "
                "WHERE tenant = 't1' AND n = 3"
            )
            engine.execute(
                "DELETE FROM docs WHERE tenant = 't1' AND n = 3 AND id < 'k500'"
            )
            assert engine.execute(
                "SELECT count(*) FROM docs WHERE tenant = 't1' AND n = 3"
            ).rows == ((1,),)
            engine.execute("COMMIT")
        assert _state(fast) == _state(full)
    finally:
        fast_db.close()
        full_db.close()


def test_composite_key_change_with_pushdown_matches_full_scan(tmp_path):
    fast_db, fast = _open(tmp_path, "composite-fast.npz")
    full_db, full = _open(tmp_path, "composite-full.npz")
    try:
        for engine in (fast, full):
            engine.execute(
                "CREATE TABLE t (a TEXT, b INTEGER, v TEXT, "
                "PRIMARY KEY(a, b))"
            )
            for letter in "abc":
                for number in range(4):
                    engine.execute(
                        "INSERT INTO t VALUES (?, ?, ?)",
                        [letter, number, f"{letter}{number}"],
                    )
        full._write_pushdown_filter = lambda *args, **kwargs: None
        for engine in (fast, full):
            engine.execute("UPDATE t SET b = b + 10 WHERE a = 'c'")
        assert _state(fast, "t", order="a, b") == _state(
            full, "t", order="a, b"
        )
        assert fast.execute(
            "SELECT a, b FROM t WHERE a = 'c' ORDER BY b"
        ).rows == (("c", 10), ("c", 11), ("c", 12), ("c", 13))
    finally:
        fast_db.close()
        full_db.close()
