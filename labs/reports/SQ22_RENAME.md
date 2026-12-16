# SQ22 - Table and column rename, recursive triggers

> **Update 2026-12-16:** T230 later adds shared SQL features. Current SQLite
> corpus: 55/55 (161 steps), 0 planned, 21 implemented, 5 unsupported. The 50/50
> count below is the SQ22 snapshot.

Status: done. Tests: `tests/test_sqlite_rename.py` (9 cases),
`tests/test_sqlite_recursive_triggers.py` (2 cases),
`tests/test_sqlite_pragmas.py` (12 cases). Full Python suite: 1292 passed.
SQLite corpus: 50/50, 143 steps. SQLite plan: 0 planned, 21 implemented, 5
unsupported. Docs: `docs/SQL.md`, `labs/PRD_SQLITE.md`,
`labs/PRD_SQLITE_PRAGMAS.md`, `labs/TASKS.md`.

## Problem

`ALTER TABLE` only accepted `ADD COLUMN`. SQLite clients that rename a table
or column failed with `0A000`, and `PRAGMA legacy_alter_table` was a documented
no-op. Trigger recursion was hard-coded to suppress re-entry, so
`PRAGMA recursive_triggers` was not available even though the engine already
had a depth guard.

## Table rename

`ALTER TABLE old RENAME TO new` now:

- validates that the target table or view name is free;
- moves every row from the old storage prefix to the new prefix in one
  `write_batch`, preserving vectors and payloads;
- keeps the primary `documents` table unprefixed and gives other tables a
  `<name>\x1f` prefix;
- updates foreign-key parents, indexes, view SQL, and trigger targets and
  bodies;
- persists the catalog, so the rename survives reopen.

`legacy_alter_table=ON` matches SQLite's compatibility behavior: the table,
foreign-key parents, and trigger `ON` targets change, but view SQL and trigger
body references are left alone. With it `OFF`, those references are rewritten.
A view that is not rewritten then fails with `42P01`, as it does in SQLite.

The new name cannot be schema-qualified. A duplicate table/view name or a
storage-prefix collision fails with `42P07`. DDL inside a transaction still
fails with `0A000`. Renaming an attached table updates foreign keys in that
attached schema and qualified references to it, but leaves an unqualified
main-schema foreign key with the same table name alone.

## Column rename

`ALTER TABLE table RENAME [COLUMN] old TO new` now:

- renames the catalog column and updates `key`, `vector`, `key_columns`,
  index columns, and foreign-key columns and parent columns;
- updates view SQL and trigger SQL;
- moves the payload key for ordinary columns, leaving key and vector storage
  untouched;
- persists the catalog, so the rename survives reopen.

A missing column fails with `42703`; a duplicate column fails with `42701`.
Composite-key columns keep their encoded storage keys, so existing rows do not
move. Renaming a key or vector column updates the role without rewriting the
stored key or vector.

SQL rewriting uses a small dialect-aware scanner rather than a bare string
replace. It skips string literals, comments, and unquoted keywords, and only
rewrites identifiers in table-reference positions (or the trigger `ON`
target). This keeps a column that happens to share a table name from corrupting
an alias or a table name.

## Recursive triggers

`PRAGMA recursive_triggers` is now a connection-local 0/1 setting:

```sql
PRAGMA recursive_triggers;       -- 0
PRAGMA recursive_triggers = ON;  -- accepted
PRAGMA recursive_triggers;       -- 1
```

The default `0` suppresses re-entry into an active trigger, matching SQLite.
With `1`, recursive and cross-trigger re-entry is allowed until the engine's
existing trigger-depth guard fires. The test uses two triggers (one on the
table, one on a log table) and matches Python's `sqlite3` for both modes:
default gives `n=2`, log count 1; recursive gives `n=5`, log count 4.

`Engine.fork()` copies `_legacy_alter_table` and `_recursive_triggers` along
with the other connection-local PRAGMA values.

## Verification

```bash
.venv/bin/python -m pytest -q tests/test_sqlite_rename.py
.venv/bin/python -m pytest -q tests/test_sqlite_recursive_triggers.py
.venv/bin/python -m pytest -q tests/test_sqlite_pragmas.py \
  tests/test_sqlite_triggers.py tests/test_sqlite_foreign_keys.py
.venv/bin/python -m experiments.sql_corpus --dialect sqlite
.venv/bin/python -m experiments.sqlite_corpus
.venv/bin/python scripts/check_docs.py
.venv/bin/python scripts/check_release.py
.venv/bin/python -m pytest -q
```

Focused SQL suite: 97 passed. No new runtime dependencies. The rename path uses
the existing `scan` and `write_batch` APIs; it does not add a storage format.
