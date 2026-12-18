"""Dialect string aggregates: GROUP_CONCAT and STRING_AGG."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


def _engine(tmp_path, dialect):
    db = MyceliumDB.open(
        tmp_path / f"string-agg-{dialect}.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put(
        "a",
        [1, 0, 0, 0],
        {"tenant": "t1", "title": "alpha", "price": 10, "tag": None},
    )
    db.put(
        "b",
        [0, 1, 0, 0],
        {"tenant": "t1", "title": "beta", "price": 20, "tag": "x"},
    )
    db.put(
        "c",
        [0, 0, 1, 0],
        {"tenant": "t2", "title": "gamma", "price": 30, "tag": "y"},
    )
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    return db, Engine(db, catalog, dialect=dialect)


def test_postgres_string_agg(tmp_path):
    db, engine = _engine(tmp_path, "postgres")
    try:
        assert engine.execute(
            "SELECT string_agg(title, ',') FROM documents"
        ).rows == (("alpha,beta,gamma",),)
        assert engine.execute(
            "SELECT string_agg(tag, ',') FROM documents"
        ).rows == (("x,y",),)
        assert engine.execute(
            "SELECT string_agg(DISTINCT tenant, '|') FROM documents"
        ).rows == (("t1|t2",),)
        assert engine.execute(
            "SELECT string_agg(title, '|' ORDER BY price DESC) FROM documents"
        ).rows == (("gamma|beta|alpha",),)
        assert engine.execute(
            "SELECT string_agg(DISTINCT tenant, ',' ORDER BY tenant DESC) "
            "FROM documents"
        ).rows == (("t2,t1",),)
        assert engine.execute(
            "SELECT tenant, string_agg(title, '|') FROM documents "
            "GROUP BY tenant ORDER BY tenant"
        ).rows == (("t1", "alpha|beta"), ("t2", "gamma"))
        assert engine.execute(
            "SELECT string_agg(title, ',') FILTER (WHERE price > 10) "
            "FROM documents"
        ).rows == (("beta,gamma",),)
        assert engine.execute(
            "SELECT title, string_agg(title, ',') OVER ("
            "ORDER BY price ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) "
            "FROM documents ORDER BY price"
        ).rows == (
            ("alpha", "alpha"),
            ("beta", "alpha,beta"),
            ("gamma", "alpha,beta,gamma"),
        )
    finally:
        db.close()


def test_mysql_group_concat(tmp_path):
    db, engine = _engine(tmp_path, "mysql")
    try:
        assert engine.execute(
            "SELECT group_concat(title) FROM documents"
        ).rows == (("alpha,beta,gamma",),)
        assert engine.execute(
            "SELECT group_concat(tag) FROM documents"
        ).rows == (("x,y",),)
        assert engine.execute(
            "SELECT group_concat(title SEPARATOR '|') FROM documents"
        ).rows == (("alpha|beta|gamma",),)
        assert engine.execute(
            "SELECT group_concat(DISTINCT tenant) FROM documents"
        ).rows == (("t1,t2",),)
        assert engine.execute(
            "SELECT group_concat(title ORDER BY price DESC SEPARATOR '|') "
            "FROM documents"
        ).rows == (("gamma|beta|alpha",),)
        assert engine.execute(
            "SELECT group_concat(title, ':', price) FROM documents"
        ).rows == (("alpha:10,beta:20,gamma:30",),)
        assert engine.execute(
            "SELECT group_concat(title, tag) FROM documents"
        ).rows == (("alpha,betax,gammay",),)
        assert engine.execute(
            "SELECT group_concat(title, '|' ORDER BY price DESC) FROM documents"
        ).rows == (("gamma|,beta|,alpha|",),)
        assert engine.execute(
            "SELECT group_concat(DISTINCT tenant, ':', title ORDER BY title) "
            "FROM documents"
        ).rows == (("t1:alpha,t1:beta,t2:gamma",),)
        assert engine.execute(
            "SELECT group_concat(DISTINCT tenant ORDER BY tenant DESC) "
            "FROM documents"
        ).rows == (("t2,t1",),)
        assert engine.execute(
            "SELECT tenant, group_concat(title) FROM documents "
            "GROUP BY tenant ORDER BY tenant"
        ).rows == (("t1", "alpha,beta"), ("t2", "gamma"))
        assert engine.execute(
            "SELECT title, group_concat(title) OVER ("
            "ORDER BY price ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) "
            "FROM documents ORDER BY price"
        ).rows == (
            ("alpha", "alpha"),
            ("beta", "alpha,beta"),
            ("gamma", "alpha,beta,gamma"),
        )
        assert engine.execute(
            "SELECT group_concat(title SEPARATOR NULL) FROM documents"
        ).rows == ((None,),)
    finally:
        db.close()


def test_sqlite_group_concat(tmp_path):
    db, engine = _engine(tmp_path, "sqlite")
    try:
        assert engine.execute(
            "SELECT group_concat(title) FROM documents"
        ).rows == (("alpha,beta,gamma",),)
        assert engine.execute(
            "SELECT group_concat(tag) FROM documents"
        ).rows == (("x,y",),)
        assert engine.execute(
            "SELECT group_concat(title, '|') FROM documents"
        ).rows == (("alpha|beta|gamma",),)
        assert engine.execute(
            "SELECT group_concat(title, '|' ORDER BY price DESC) FROM documents"
        ).rows == (("gamma|beta|alpha",),)
        assert engine.execute(
            "SELECT group_concat(DISTINCT tenant ORDER BY tenant DESC) "
            "FROM documents"
        ).rows == (("t2,t1",),)
        assert engine.execute(
            "SELECT tenant, group_concat(title) FROM documents "
            "GROUP BY tenant ORDER BY tenant"
        ).rows == (("t1", "alpha,beta"), ("t2", "gamma"))
    finally:
        db.close()


def test_string_aggregate_order_by_inside_a_window(tmp_path):
    db, engine = _engine(tmp_path, "mysql")
    try:
        assert engine.execute(
            "SELECT title, group_concat(title ORDER BY price DESC SEPARATOR '|') "
            "OVER (ORDER BY price ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) "
            "FROM documents ORDER BY price"
        ).rows == (
            ("alpha", "alpha"),
            ("beta", "beta|alpha"),
            ("gamma", "gamma|beta|alpha"),
        )
    finally:
        db.close()


def test_string_aggregates_are_dialect_gated(tmp_path):
    db, engine = _engine(tmp_path, "postgres")
    try:
        with pytest.raises(SQLError, match="does not exist"):
            engine.execute("SELECT group_concat(title) FROM documents")
    finally:
        db.close()

    db, engine = _engine(tmp_path, "mysql")
    try:
        with pytest.raises(SQLError, match="does not exist"):
            engine.execute("SELECT string_agg(title, ',') FROM documents")
        with pytest.raises(SQLError, match="at least one argument"):
            engine.execute("SELECT group_concat() FROM documents")
        with pytest.raises(SQLSyntaxError, match="NULLS FIRST/LAST"):
            engine.execute(
                "SELECT group_concat(title ORDER BY price DESC NULLS LAST) "
                "FROM documents"
            )
    finally:
        db.close()

    db, engine = _engine(tmp_path, "sqlite")
    try:
        with pytest.raises(SQLSyntaxError, match="SEPARATOR"):
            engine.execute(
                "SELECT group_concat(title SEPARATOR '|') FROM documents"
            )
    finally:
        db.close()


def test_string_aggregates_reject_nested_aggregates(tmp_path):
    db, engine = _engine(tmp_path, "mysql")
    try:
        with pytest.raises(SQLError, match="nested"):
            engine.execute(
                "SELECT group_concat(max(title)) FROM documents"
            )
        with pytest.raises(SQLError, match="nested"):
            engine.execute(
                "SELECT group_concat(title ORDER BY max(price)) FROM documents"
            )
    finally:
        db.close()
