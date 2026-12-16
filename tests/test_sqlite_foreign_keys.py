"""SQLite foreign-key parsing, persistence, and enforcement."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def open_engine(path, **kwargs):
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    return db, Engine(db, Catalog.from_store(db), dialect="sqlite", **kwargs)


def create_nodes(engine, action="CASCADE", parent_nullable=True):
    nullable = "" if parent_nullable else " NOT NULL"
    engine.execute(
        "CREATE TABLE documents ("
        "id TEXT PRIMARY KEY, "
        f"parent TEXT{nullable} REFERENCES documents(id) ON DELETE {action}, "
        "embedding BLOB, "
        "title TEXT)"
    )


def insert(engine, key, parent=None, title=None):
    parent_sql = "NULL" if parent is None else f"'{parent}'"
    title_sql = "NULL" if title is None else f"'{title}'"
    return engine.execute(
        "INSERT INTO documents (id, parent, embedding, title) "
        f"VALUES ('{key}', {parent_sql}, '[1,0]', {title_sql})"
    )


def keys(engine):
    return tuple(row[0] for row in engine.execute("SELECT id FROM documents ORDER BY id").rows)


def test_foreign_key_ddl_persists_and_lists(tmp_path):
    path = tmp_path / "fk.npz"
    db, engine = open_engine(path)
    try:
        create_nodes(engine, action="CASCADE")
        assert engine.execute("PRAGMA foreign_key_list(documents)").rows == (
            (0, 0, "documents", "parent", "id", "NO ACTION", "CASCADE", "NONE"),
        )
        assert engine.execute("PRAGMA foreign_keys").rows == ((0,),)
    finally:
        engine.close_transaction()
        db.close()

    db, engine = open_engine(path)
    try:
        assert engine.execute("PRAGMA foreign_key_list(documents)").rows == (
            (0, 0, "documents", "parent", "id", "NO ACTION", "CASCADE", "NONE"),
        )
    finally:
        engine.close_transaction()
        db.close()


def test_foreign_keys_off_allows_orphans_and_check_reports_them(tmp_path):
    db, engine = open_engine(tmp_path / "orphan.npz")
    try:
        create_nodes(engine)
        insert(engine, "a")
        insert(engine, "b", "missing")
        assert engine.execute("PRAGMA foreign_key_check").rows == (
            ("documents", "b", "documents", 0),
        )
        engine.execute("PRAGMA foreign_keys = ON")
        assert engine.execute("PRAGMA foreign_key_check").rows == (
            ("documents", "b", "documents", 0),
        )
    finally:
        engine.close_transaction()
        db.close()


def test_insert_and_update_reject_missing_parent(tmp_path):
    db, engine = open_engine(tmp_path / "insert.npz")
    try:
        create_nodes(engine)
        engine.execute("PRAGMA foreign_keys = ON")
        insert(engine, "a")
        with pytest.raises(SQLError) as error:
            insert(engine, "b", "missing")
        assert error.value.code == "23503"
        insert(engine, "b", "a")
        with pytest.raises(SQLError) as error:
            engine.execute("UPDATE documents SET parent = 'missing' WHERE id = 'b'")
        assert error.value.code == "23503"
        assert engine.execute("SELECT parent FROM documents WHERE id = 'b'").rows == (("a",),)
    finally:
        engine.close_transaction()
        db.close()


def test_null_foreign_key_is_allowed(tmp_path):
    db, engine = open_engine(tmp_path / "null.npz")
    try:
        create_nodes(engine)
        engine.execute("PRAGMA foreign_keys = ON")
        insert(engine, "a", None)
        assert engine.execute("SELECT parent FROM documents WHERE id = 'a'").rows == ((None,),)
    finally:
        engine.close_transaction()
        db.close()


def test_no_action_and_restrict_reject_parent_delete(tmp_path):
    for action in ("NO ACTION", "RESTRICT"):
        db, engine = open_engine(tmp_path / f"{action.replace(' ', '-')}.npz")
        try:
            create_nodes(engine, action=action)
            engine.execute("PRAGMA foreign_keys = ON")
            insert(engine, "a")
            insert(engine, "b", "a")
            with pytest.raises(SQLError) as error:
                engine.execute("DELETE FROM documents WHERE id = 'a'")
            assert error.value.code == "23503"
            assert keys(engine) == ("a", "b")
        finally:
            engine.close_transaction()
            db.close()


def test_cascade_deletes_children(tmp_path):
    db, engine = open_engine(tmp_path / "cascade.npz")
    try:
        create_nodes(engine, action="CASCADE")
        engine.execute("PRAGMA foreign_keys = ON")
        insert(engine, "a")
        insert(engine, "b", "a")
        insert(engine, "c", "b")
        assert engine.execute("DELETE FROM documents WHERE id = 'a'").tag == "DELETE 1"
        assert keys(engine) == ()
    finally:
        engine.close_transaction()
        db.close()


def test_set_null_and_set_default_update_children(tmp_path):
    for action, expected in (("SET NULL", None), ("SET DEFAULT", None)):
        db, engine = open_engine(tmp_path / f"{action.replace(' ', '-')}.npz")
        try:
            create_nodes(engine, action=action)
            engine.execute("PRAGMA foreign_keys = ON")
            insert(engine, "a")
            insert(engine, "b", "a")
            assert engine.execute("DELETE FROM documents WHERE id = 'a'").tag == "DELETE 1"
            assert engine.execute("SELECT parent FROM documents WHERE id = 'b'").rows == (
                (expected,),
            )
        finally:
            engine.close_transaction()
            db.close()


def test_set_null_on_not_null_child_fails(tmp_path):
    db, engine = open_engine(tmp_path / "not-null.npz")
    try:
        create_nodes(engine, action="SET NULL", parent_nullable=False)
        insert(engine, "a", "a")
        insert(engine, "b", "a")
        engine.execute("PRAGMA foreign_keys = ON")
        with pytest.raises(SQLError) as error:
            engine.execute("DELETE FROM documents WHERE id = 'a'")
        assert error.value.code == "23502"
        assert keys(engine) == ("a", "b")
    finally:
        engine.close_transaction()
        db.close()


def test_foreign_keys_are_connection_local_and_transaction_checked(tmp_path):
    db, first = open_engine(tmp_path / "local.npz")
    second = Engine(db, Catalog.from_store(db), dialect="sqlite")
    try:
        create_nodes(first)
        first.execute("PRAGMA foreign_keys = ON")
        assert first.execute("PRAGMA foreign_keys").rows == ((1,),)
        assert second.execute("PRAGMA foreign_keys").rows == ((0,),)
        first.execute("BEGIN")
        try:
            with pytest.raises(SQLError) as error:
                first.execute("PRAGMA foreign_keys = OFF")
            assert error.value.code == "0A000"
        finally:
            first.execute("ROLLBACK")
    finally:
        first.close_transaction()
        second.close_transaction()
        db.close()


def test_transaction_sees_staged_parent_and_cascade(tmp_path):
    db, engine = open_engine(tmp_path / "txn.npz")
    try:
        create_nodes(engine, action="CASCADE")
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("BEGIN")
        insert(engine, "a")
        insert(engine, "b", "a")
        engine.execute("COMMIT")
        assert keys(engine) == ("a", "b")

        engine.execute("BEGIN")
        engine.execute("DELETE FROM documents WHERE id = 'a'")
        assert keys(engine) == ()
        engine.execute("ROLLBACK")
        assert keys(engine) == ("a", "b")

        engine.execute("DELETE FROM documents WHERE id = 'a'")
        assert keys(engine) == ()
    finally:
        engine.close_transaction()
        db.close()


def test_attached_parent_is_enforced(tmp_path):
    parent_path = tmp_path / "parents.npz"
    db, engine = open_engine(parent_path)
    try:
        engine.execute(
            "CREATE TABLE documents (id TEXT PRIMARY KEY, embedding BLOB, title TEXT)"
        )
        engine.execute("INSERT INTO documents (id, embedding, title) VALUES ('p', '[1,0]', 'P')")
    finally:
        engine.close_transaction()
        db.close()

    child_path = tmp_path / "child.npz"
    db, engine = open_engine(child_path)
    try:
        engine.execute("ATTACH DATABASE ? AS other", [str(parent_path)])
        engine.execute(
            "CREATE TABLE documents ("
            "id TEXT PRIMARY KEY, parent TEXT REFERENCES other.documents(id), "
            "embedding BLOB, title TEXT)"
        )
        engine.execute("PRAGMA foreign_keys = ON")
        insert(engine, "a", "p")
        with pytest.raises(SQLError) as error:
            insert(engine, "b", "missing")
        assert error.value.code == "23503"
    finally:
        engine.catalog.close_attached()
        engine.close_transaction()
        db.close()


def test_unsupported_foreign_key_forms_fail_closed(tmp_path):
    db, engine = open_engine(tmp_path / "unsupported.npz")
    try:
        cases = (
            "CREATE TABLE documents (id TEXT PRIMARY KEY, a TEXT, b TEXT, embedding BLOB, FOREIGN KEY (a, b) REFERENCES documents(id))",
            "CREATE TABLE documents (id TEXT PRIMARY KEY, parent TEXT REFERENCES documents(title), embedding BLOB, title TEXT)",
            "CREATE TABLE documents (id TEXT PRIMARY KEY, parent TEXT REFERENCES documents(id) DEFERRABLE, embedding BLOB)",
        )
        for sql in cases:
            with pytest.raises((SQLError, ValueError)):
                engine.execute(sql)
    finally:
        engine.close_transaction()
        db.close()


def create_parent_child(engine, action="CASCADE"):
    engine.execute(
        "CREATE TABLE parents (id TEXT PRIMARY KEY, name TEXT)"
    )
    engine.execute(
        "CREATE TABLE children ("
        "id TEXT PRIMARY KEY, parent TEXT REFERENCES parents(id) "
        f"ON DELETE {action}, name TEXT)"
    )


def test_cross_table_foreign_key_insert_update_and_cascade(tmp_path):
    path = tmp_path / "cross.npz"
    db, engine = open_engine(path)
    try:
        create_parent_child(engine)
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("INSERT INTO parents (id, name) VALUES ('p', 'P')")
        engine.execute("INSERT INTO children (id, parent, name) VALUES ('c', 'p', 'C')")
        engine.execute("INSERT INTO children (id, parent, name) VALUES ('p', 'p', 'same key')")
        assert engine.execute("SELECT id FROM children").rows == (("c",), ("p",))
        assert engine.execute("SELECT id FROM parents").rows == (("p",),)
        with pytest.raises(SQLError) as error:
            engine.execute(
                "INSERT INTO children (id, parent, name) VALUES ('x', 'missing', 'X')"
            )
        assert error.value.code == "23503"
        with pytest.raises(SQLError) as error:
            engine.execute("UPDATE children SET parent = 'missing' WHERE id = 'c'")
        assert error.value.code == "23503"
        assert engine.execute("DELETE FROM parents WHERE id = 'p'").tag == "DELETE 1"
        assert engine.execute("SELECT id FROM children").rows == ()
        assert engine.execute("PRAGMA foreign_key_check").rows == ()
    finally:
        engine.close_transaction()
        db.close()

    db, engine = open_engine(path)
    try:
        assert engine.execute("PRAGMA foreign_key_list(children)").rows == (
            (0, 0, "parents", "parent", "id", "NO ACTION", "CASCADE", "NONE"),
        )
        assert engine.execute("SELECT id FROM parents").rows == ()
    finally:
        engine.close_transaction()
        db.close()


def test_cross_table_set_null_and_restrict(tmp_path):
    db, engine = open_engine(tmp_path / "set-null.npz")
    try:
        create_parent_child(engine, action="SET NULL")
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("INSERT INTO parents (id, name) VALUES ('p', 'P')")
        engine.execute("INSERT INTO children (id, parent, name) VALUES ('c', 'p', 'C')")
        engine.execute("DELETE FROM parents WHERE id = 'p'")
        assert engine.execute("SELECT id, parent FROM children").rows == (("c", None),)
    finally:
        engine.close_transaction()
        db.close()

    db, engine = open_engine(tmp_path / "restrict.npz")
    try:
        create_parent_child(engine, action="RESTRICT")
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("INSERT INTO parents (id, name) VALUES ('p', 'P')")
        engine.execute("INSERT INTO children (id, parent, name) VALUES ('c', 'p', 'C')")
        with pytest.raises(SQLError) as error:
            engine.execute("DELETE FROM parents WHERE id = 'p'")
        assert error.value.code == "23503"
        assert engine.execute("SELECT id FROM parents").rows == (("p",),)
    finally:
        engine.close_transaction()
        db.close()


def test_cross_table_foreign_key_check_reports_orphans(tmp_path):
    db, engine = open_engine(tmp_path / "orphan-cross.npz")
    try:
        create_parent_child(engine)
        engine.execute("INSERT INTO children (id, parent, name) VALUES ('c', 'missing', 'C')")
        assert engine.execute("PRAGMA foreign_key_check").rows == (
            ("children", "c", "parents", 0),
        )
        engine.execute("PRAGMA foreign_keys = ON")
        assert engine.execute("PRAGMA foreign_key_check").rows == (
            ("children", "c", "parents", 0),
        )
    finally:
        engine.close_transaction()
        db.close()
