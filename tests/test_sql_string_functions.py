"""Cross-dialect string and encoding functions."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError


def _engine(tmp_path, dialect):
    db = MyceliumDB.open(
        tmp_path / f"string-{dialect}.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    return db, Engine(db, Catalog.from_store(db), dialect=dialect)


@pytest.fixture(params=("postgres", "mysql", "sqlite"))
def engine(request, tmp_path):
    db, engine = _engine(tmp_path, request.param)
    try:
        yield engine
    finally:
        db.close()


def test_printf_and_format(engine):
    if engine.dialect.name == "mysql":
        assert engine.execute("SELECT format(1234.5, 2)").rows == (("1,234.50",),)
        assert engine.execute("SELECT printf('%s-%d', 'a', 2)").rows == (("a-2",),)
    elif engine.dialect.name == "sqlite":
        assert engine.execute("SELECT printf('%s-%d', 'a', 2)").rows == (("a-2",),)
        assert engine.execute("SELECT format('%04d', 7)").rows == (("0007",),)
    else:
        assert engine.execute("SELECT format('%s-%s', 'a', 2)").rows == (("a-2",),)
        assert engine.execute("SELECT format('%I', 'a b')").rows == (('"a b"',),)
        assert engine.execute("SELECT format('%L', 'it''s')").rows == (("'it''s'",),)


def test_postgres_string_helpers(tmp_path):
    db, engine = _engine(tmp_path, "postgres")
    try:
        assert engine.execute("SELECT split_part('a-b-c', '-', 2)").rows == (("b",),)
        assert engine.execute("SELECT split_part('a-b-c', '-', -1)").rows == (("c",),)
        assert engine.execute(
            "SELECT regexp_replace('abc123', '([a-z]+)([0-9]+)', '\\2-\\1')"
        ).rows == (("123-abc",),)
        assert engine.execute(
            "SELECT regexp_replace('a-b-c', '-', '_', 'g')"
        ).rows == (("a_b_c",),)
        assert engine.execute("SELECT translate('abc', 'ab', 'xy')").rows == (("xyc",),)
        assert engine.execute("SELECT initcap('hello world')").rows == (("Hello World",),)
        assert engine.execute("SELECT to_hex(255)").rows == (("ff",),)
        assert engine.execute("SELECT quote_ident('a b')").rows == (('"a b"',),)
        assert engine.execute("SELECT quote_literal('it''s')").rows == (("'it''s'",),)
        assert engine.execute("SELECT encode('AB', 'hex')").rows == (("4142",),)
        assert engine.execute("SELECT decode('4142', 'hex')").rows == ((b"AB",),)
        with pytest.raises(SQLError, match="encode format"):
            engine.execute("SELECT encode('AB', 'rot13')")
    finally:
        db.close()


def test_mysql_string_helpers(tmp_path):
    db, engine = _engine(tmp_path, "mysql")
    try:
        assert engine.execute("SELECT locate('b', 'abc')").rows == ((2,),)
        assert engine.execute("SELECT locate('b', 'abc', 3)").rows == ((0,),)
        assert engine.execute("SELECT field('b', 'a', 'b', 'c')").rows == ((2,),)
        assert engine.execute("SELECT field('z', 'a', 'b')").rows == ((0,),)
        assert engine.execute("SELECT elt(2, 'a', 'b', 'c')").rows == (("b",),)
        assert engine.execute("SELECT md5('abc')").rows == (
            ("900150983cd24fb0d6963f7d28e17f72",),
        )
        assert engine.execute("SELECT sha1('abc')").rows == (
            ("a9993e364706816aba3e25717850c26c9cd0d89d",),
        )
        assert engine.execute("SELECT sha2('abc', 256)").rows == (
            ("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",),
        )
        assert engine.execute("SELECT hex('AB')").rows == (("4142",),)
        assert engine.execute("SELECT unhex('4142')").rows == ((b"AB",),)
        assert engine.execute("SELECT to_base64('AB')").rows == (("QUI=",),)
        assert engine.execute("SELECT from_base64('QUI=')").rows == ((b"AB",),)
        assert engine.execute("SELECT quote('it''s')").rows == (("'it''s'",),)
        assert engine.execute(
            "SELECT regexp_replace('abc123', '([a-z]+)([0-9]+)', '$2-$1')"
        ).rows == (("123-abc",),)
    finally:
        db.close()


def test_sqlite_string_helpers(tmp_path):
    db, engine = _engine(tmp_path, "sqlite")
    try:
        assert engine.execute("SELECT unicode('A')").rows == ((65,),)
        assert engine.execute("SELECT char(65, 66)").rows == (("AB",),)
        assert engine.execute("SELECT hex('AB')").rows == (("4142",),)
        assert engine.execute("SELECT unhex('4142')").rows == ((b"AB",),)
        assert engine.execute("SELECT quote('it''s')").rows == (("'it''s'",),)
        assert engine.execute("SELECT zeroblob(3)").rows == ((b"\x00\x00\x00",),)
        assert engine.execute("SELECT iif(1, 'yes', 'no')").rows == (("yes",),)
        assert engine.execute("SELECT likely('x')").rows == (("x",),)
    finally:
        db.close()
