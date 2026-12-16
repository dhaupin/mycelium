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


def test_fork_copies_connection_local_pragmas(tmp_path):
    db, engine = open_engine(tmp_path / "fork.npz")
    clone = None
    try:
        create_parent_child(engine)
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("PRAGMA synchronous = NORMAL")
        clone = engine.fork()
        assert clone.execute("PRAGMA foreign_keys").rows == ((1,),)
        assert clone.execute("PRAGMA synchronous").rows == ((1,),)
        clone.execute("INSERT INTO parents (id, name) VALUES ('p', 'P')")
        with pytest.raises(SQLError) as error:
            clone.execute(
                "INSERT INTO children (id, parent, name) "
                "VALUES ('c', 'missing', 'C')"
            )
        assert error.value.code == "23503"
    finally:
        if clone is not None:
            clone.close_transaction()
        engine.close_transaction()
        db.close()


def test_fork_preserves_unsafe_synchronous_off(tmp_path):
    db = MyceliumDB.open(tmp_path / "unsafe.npz", dim=2)
    engine = Engine(
        db,
        Catalog.from_store(db),
        dialect="sqlite",
        allow_unsafe_fsync=True,
    )
    try:
        engine.execute("PRAGMA synchronous = OFF")
        assert db.store.fsync is False
        clone = engine.fork()
        try:
            assert clone.execute("PRAGMA synchronous").rows == ((0,),)
            assert db.store.fsync is False
        finally:
            clone.close_transaction()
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
            "CREATE TABLE documents (id TEXT PRIMARY KEY, parent TEXT REFERENCES documents(id) INITIALLY DEFERRED, embedding BLOB)",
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


def create_update_parent_child(engine, action="CASCADE", default=None):
    engine.execute("CREATE TABLE parents (id TEXT PRIMARY KEY, name TEXT)")
    default_sql = f" DEFAULT '{default}'" if default is not None else ""
    engine.execute(
        "CREATE TABLE children ("
        "id TEXT PRIMARY KEY, "
        f"parent TEXT{default_sql} REFERENCES parents(id) "
        f"ON UPDATE {action}, name TEXT)"
    )


def test_on_update_cascade_updates_children(tmp_path):
    db, engine = open_engine(tmp_path / "on-update-cascade.npz")
    try:
        create_update_parent_child(engine, action="CASCADE")
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("INSERT INTO parents (id, name) VALUES ('p', 'P')")
        engine.execute(
            "INSERT INTO children (id, parent, name) VALUES ('c', 'p', 'C')"
        )
        assert engine.execute("UPDATE parents SET id = 'q' WHERE id = 'p'").tag == "UPDATE 1"
        assert engine.execute("SELECT id FROM parents").rows == (("q",),)
        assert engine.execute("SELECT parent FROM children").rows == (("q",),)
        assert engine.execute("PRAGMA foreign_key_check").rows == ()
    finally:
        engine.close_transaction()
        db.close()


def test_on_update_set_null_and_set_default(tmp_path):
    db, engine = open_engine(tmp_path / "on-update-set.npz")
    try:
        engine.execute("CREATE TABLE parents (id TEXT PRIMARY KEY, name TEXT)")
        engine.execute(
            "CREATE TABLE children ("
            "id TEXT PRIMARY KEY, parent TEXT DEFAULT 'd' "
            "REFERENCES parents(id) ON UPDATE SET DEFAULT, name TEXT)"
        )
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("INSERT INTO parents (id, name) VALUES ('p', 'P'), ('d', 'D')")
        engine.execute(
            "INSERT INTO children (id, parent, name) VALUES ('c', 'p', 'C')"
        )
        engine.execute("UPDATE parents SET id = 'q' WHERE id = 'p'")
        assert engine.execute("SELECT parent FROM children").rows == (("d",),)

        engine.execute(
            "CREATE TABLE nullable_children ("
            "id TEXT PRIMARY KEY, parent TEXT REFERENCES parents(id) "
            "ON UPDATE SET NULL)"
        )
        engine.execute(
            "INSERT INTO nullable_children (id, parent) VALUES ('n', 'd')"
        )
        engine.execute("UPDATE parents SET id = 'e' WHERE id = 'd'")
        assert engine.execute("SELECT parent FROM nullable_children").rows == ((None,),)
    finally:
        engine.close_transaction()
        db.close()


def test_on_update_no_action_and_restrict_reject(tmp_path):
    for action in ("NO ACTION", "RESTRICT"):
        db, engine = open_engine(tmp_path / f"on-update-{action.replace(' ', '-')}.npz")
        try:
            create_update_parent_child(engine, action=action)
            engine.execute("PRAGMA foreign_keys = ON")
            engine.execute("INSERT INTO parents (id, name) VALUES ('p', 'P')")
            engine.execute(
                "INSERT INTO children (id, parent, name) VALUES ('c', 'p', 'C')"
            )
            with pytest.raises(SQLError) as error:
                engine.execute("UPDATE parents SET id = 'q' WHERE id = 'p'")
            assert error.value.code == "23503"
            assert engine.execute("SELECT id FROM parents").rows == (("p",),)
            assert engine.execute("SELECT parent FROM children").rows == (("p",),)
        finally:
            engine.close_transaction()
            db.close()


def test_primary_key_update_rejects_duplicate_and_works_without_children(tmp_path):
    db, engine = open_engine(tmp_path / "on-update-key.npz")
    try:
        engine.execute("CREATE TABLE parents (id TEXT PRIMARY KEY, name TEXT)")
        engine.execute("INSERT INTO parents (id, name) VALUES ('a', 'A'), ('b', 'B')")
        with pytest.raises(SQLError) as error:
            engine.execute("UPDATE parents SET id = 'b' WHERE id = 'a'")
        assert error.value.code == "23505"
        engine.execute("UPDATE parents SET id = 'c' WHERE id = 'a'")
        assert engine.execute("SELECT id FROM parents ORDER BY id").rows == (
            ("b",),
            ("c",),
        )
    finally:
        engine.close_transaction()
        db.close()


def test_deferred_foreign_key_checks_at_commit(tmp_path):
    db, engine = open_engine(tmp_path / "deferred.npz")
    try:
        engine.execute("CREATE TABLE parents (id TEXT PRIMARY KEY, name TEXT)")
        engine.execute(
            "CREATE TABLE children ("
            "id TEXT PRIMARY KEY, parent TEXT REFERENCES parents(id) "
            "DEFERRABLE INITIALLY DEFERRED)"
        )
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("BEGIN")
        engine.execute("INSERT INTO children (id, parent) VALUES ('c', 'p')")
        engine.execute("INSERT INTO parents (id, name) VALUES ('p', 'P')")
        assert engine.execute("COMMIT").tag == "COMMIT"
        assert engine.execute("SELECT parent FROM children").rows == (("p",),)
    finally:
        engine.close_transaction()
        db.close()


def test_deferred_violation_rolls_back_and_immediate_rejects(tmp_path):
    db, engine = open_engine(tmp_path / "deferred-fail.npz")
    try:
        engine.execute("CREATE TABLE parents (id TEXT PRIMARY KEY, name TEXT)")
        engine.execute(
            "CREATE TABLE children ("
            "id TEXT PRIMARY KEY, parent TEXT REFERENCES parents(id) "
            "DEFERRABLE INITIALLY DEFERRED)"
        )
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("BEGIN")
        engine.execute("INSERT INTO children (id, parent) VALUES ('c', 'missing')")
        with pytest.raises(SQLError) as error:
            engine.execute("COMMIT")
        assert error.value.code == "23503"
        assert engine.execute("SELECT id FROM children").rows == ()

        engine.execute(
            "CREATE TABLE immediate_children ("
            "id TEXT PRIMARY KEY, parent TEXT REFERENCES parents(id) "
            "DEFERRABLE INITIALLY IMMEDIATE)"
        )
        engine.execute("BEGIN")
        with pytest.raises(SQLError) as error:
            engine.execute(
                "INSERT INTO immediate_children (id, parent) VALUES ('c', 'missing')"
            )
        assert error.value.code == "23503"
        engine.execute("ROLLBACK")
    finally:
        engine.close_transaction()
        db.close()


def test_literal_column_defaults_fill_omitted_columns(tmp_path):
    db, engine = open_engine(tmp_path / "defaults.npz")
    try:
        engine.execute(
            "CREATE TABLE defaults ("
            "id TEXT PRIMARY KEY, status TEXT DEFAULT 'new', "
            "score INTEGER DEFAULT 7, embedding BLOB)"
        )
        engine.execute("INSERT INTO defaults (id, embedding) VALUES ('a', '[1,0]')")
        assert engine.execute("SELECT status, score FROM defaults").rows == (
            ("new", 7),
        )
    finally:
        engine.close_transaction()
        db.close()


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


def test_match_clause_is_accepted_and_ignored(tmp_path):
    db, engine = open_engine(tmp_path / "match.npz")
    try:
        engine.execute("CREATE TABLE parents (id TEXT PRIMARY KEY, name TEXT)")
        engine.execute(
            "CREATE TABLE children ("
            "id TEXT PRIMARY KEY, parent TEXT REFERENCES parents(id) MATCH SIMPLE)"
        )
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("INSERT INTO parents (id, name) VALUES ('p', 'P')")
        engine.execute("INSERT INTO children (id, parent) VALUES ('c', 'p')")
        with pytest.raises(SQLError) as error:
            engine.execute("INSERT INTO children (id, parent) VALUES ('x', 'missing')")
        assert error.value.code == "23503"
    finally:
        engine.close_transaction()
        db.close()


def test_composite_foreign_key_must_match_parent_key(tmp_path):
    db, engine = open_engine(tmp_path / "composite.npz")
    try:
        engine.execute("CREATE TABLE parents (a TEXT PRIMARY KEY, b TEXT)")
        with pytest.raises(SQLError) as error:
            engine.execute(
                "CREATE TABLE children ("
                "id TEXT PRIMARY KEY, a TEXT, b TEXT, "
                "FOREIGN KEY (a, b) REFERENCES parents(a, b))"
            )
        assert error.value.code == "0A000"
    finally:
        engine.close_transaction()
        db.close()


@pytest.mark.parametrize("verb", ("INSERT OR REPLACE", "REPLACE"))
def test_replace_parent_runs_cascade_delete_actions(tmp_path, verb):
    db, engine = open_engine(tmp_path / f"replace-{verb.split()[0].lower()}.npz")
    try:
        create_parent_child(engine, action="CASCADE")
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("INSERT INTO parents (id, name) VALUES ('p', 'old')")
        engine.execute(
            "INSERT INTO children (id, parent, name) VALUES ('c', 'p', 'child')"
        )
        into = "" if verb == "REPLACE" else " INTO"
        statement = (
            f"{verb}{into} parents (id, name) VALUES ('p', 'new')"
            if verb == "REPLACE"
            else f"{verb} INTO parents (id, name) VALUES ('p', 'new')"
        )
        assert engine.execute(statement).tag == "INSERT 0 1"
        assert engine.execute("SELECT name FROM parents").rows == (("new",),)
        assert engine.execute("SELECT id FROM children").rows == ()
        assert engine.execute("PRAGMA foreign_key_check").rows == ()
    finally:
        engine.close_transaction()
        db.close()


def test_replace_parent_set_null_and_set_default(tmp_path):
    db, engine = open_engine(tmp_path / "replace-set.npz")
    try:
        engine.execute("CREATE TABLE parents (id TEXT PRIMARY KEY, name TEXT)")
        engine.execute(
            "CREATE TABLE children ("
            "id TEXT PRIMARY KEY, "
            "parent TEXT DEFAULT 'p0' REFERENCES parents(id) ON DELETE SET NULL, "
            "name TEXT)"
        )
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("INSERT INTO parents (id, name) VALUES ('p0', 'zero')")
        engine.execute("INSERT INTO parents (id, name) VALUES ('p1', 'one')")
        engine.execute("INSERT INTO children (id, parent) VALUES ('c', 'p1')")
        engine.execute("INSERT OR REPLACE INTO parents (id, name) VALUES ('p1', 'new')")
        assert engine.execute("SELECT parent FROM children WHERE id = 'c'").rows == (
            (None,),
        )

        engine.execute("UPDATE children SET parent = 'p1' WHERE id = 'c'")
        engine.execute("DROP TABLE children")
        engine.execute(
            "CREATE TABLE children ("
            "id TEXT PRIMARY KEY, "
            "parent TEXT DEFAULT 'p0' REFERENCES parents(id) ON DELETE SET DEFAULT, "
            "name TEXT)"
        )
        engine.execute("INSERT INTO children (id, parent) VALUES ('c', 'p1')")
        engine.execute("INSERT OR REPLACE INTO parents (id, name) VALUES ('p1', 'newer')")
        assert engine.execute("SELECT parent FROM children WHERE id = 'c'").rows == (
            ("p0",),
        )
        assert engine.execute("PRAGMA foreign_key_check").rows == ()
    finally:
        engine.close_transaction()
        db.close()


def test_replace_parent_no_action_keeps_child_and_restrict_fails(tmp_path):
    for action in ("NO ACTION", "RESTRICT"):
        db, engine = open_engine(tmp_path / f"replace-{action.replace(' ', '-')}.npz")
        try:
            create_parent_child(engine, action=action)
            engine.execute("PRAGMA foreign_keys = ON")
            engine.execute("INSERT INTO parents (id, name) VALUES ('p', 'old')")
            engine.execute(
                "INSERT INTO children (id, parent, name) VALUES ('c', 'p', 'child')"
            )
            if action == "RESTRICT":
                with pytest.raises(SQLError) as error:
                    engine.execute(
                        "INSERT OR REPLACE INTO parents (id, name) "
                        "VALUES ('p', 'new')"
                    )
                assert error.value.code == "23503"
                assert engine.execute("SELECT name FROM parents").rows == (("old",),)
                assert engine.execute("SELECT id FROM children").rows == (("c",),)
            else:
                assert engine.execute(
                    "INSERT OR REPLACE INTO parents (id, name) VALUES ('p', 'new')"
                ).tag == "INSERT 0 1"
                assert engine.execute("SELECT name FROM parents").rows == (("new",),)
                assert engine.execute("SELECT parent FROM children").rows == (("p",),)
            assert engine.execute("PRAGMA foreign_key_check").rows == ()
        finally:
            engine.close_transaction()
            db.close()


def test_replace_parent_fires_child_delete_trigger_not_parent_trigger(tmp_path):
    db, engine = open_engine(tmp_path / "replace-trigger.npz")
    try:
        create_parent_child(engine, action="CASCADE")
        engine.execute("CREATE TABLE audit (id TEXT PRIMARY KEY, msg TEXT)")
        engine.execute(
            "CREATE TRIGGER parent_deleted AFTER DELETE ON parents "
            "BEGIN INSERT INTO audit (id, msg) VALUES ('parent', 'parent'); END"
        )
        engine.execute(
            "CREATE TRIGGER child_deleted AFTER DELETE ON children "
            "BEGIN INSERT INTO audit (id, msg) VALUES ('child', 'child'); END"
        )
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("INSERT INTO parents (id, name) VALUES ('p', 'old')")
        engine.execute(
            "INSERT INTO children (id, parent, name) VALUES ('c', 'p', 'child')"
        )
        engine.execute("INSERT OR REPLACE INTO parents (id, name) VALUES ('p', 'new')")
        assert engine.execute("SELECT msg FROM audit").rows == (("child",),)
    finally:
        engine.close_transaction()
        db.close()


def test_replace_multiple_parents_cascades_each(tmp_path):
    db, engine = open_engine(tmp_path / "replace-many.npz")
    try:
        create_parent_child(engine, action="CASCADE")
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("INSERT INTO parents (id, name) VALUES ('p1', 'a'), ('p2', 'b')")
        engine.execute(
            "INSERT INTO children (id, parent, name) VALUES "
            "('c1', 'p1', 'one'), ('c2', 'p2', 'two')"
        )
        assert engine.execute(
            "INSERT OR REPLACE INTO parents (id, name) VALUES "
            "('p1', 'a2'), ('p2', 'b2')"
        ).tag == "INSERT 0 2"
        assert engine.execute("SELECT id FROM children").rows == ()
        assert engine.execute("SELECT name FROM parents ORDER BY id").rows == (
            ("a2",),
            ("b2",),
        )
    finally:
        engine.close_transaction()
        db.close()
