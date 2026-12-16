# SQ21 - REPLACE parent actions and `legacy_alter_table`

> **Update 2026-12-16:** SQ22 and T230 later add rename, recursive triggers,
> and shared SQL features. Current SQLite corpus: 55/55 (161 steps), 0 planned,
> 21 implemented, 5 unsupported. The 48/48 and 86-test counts below are the
> SQ21 snapshot; see `docs/SQL.md`.

Status: done. Tests: `tests/test_sqlite_foreign_keys.py` (32 cases),
`tests/test_sqlite_pragmas.py` (12 cases). Full Python suite: 1281 passed.
Docs: `docs/SQL.md`, `labs/PRD_SQLITE_PRAGMAS.md`, `labs/TASKS.md`.

## Problem

`INSERT OR REPLACE` and `REPLACE INTO` overwrote the conflicting parent row
without running its `ON DELETE` actions. A child could keep a reference to a
parent that SQLite would have cascaded or nulled. Separately,
`PRAGMA legacy_alter_table` was rejected on read but recognized as a read-only
setter, so the error shape depended on which form a client used.

## REPLACE semantics

SQLite treats the conflicting row as deleted before the replacement is
inserted. The engine now computes the same parent-side delete plan for the
keys that actually exist in the target store, then applies that plan and the
replacement rows in one `write_batch`:

- `CASCADE` deletes children recursively.
- `SET NULL` and `SET DEFAULT` update children.
- `RESTRICT` fails with SQLSTATE `23503`.
- `NO ACTION` succeeds because the replacement reinserts the same parent key,
  so the final state is valid. A deferred `NO ACTION` follows the same rule.
- Child cascade delete and update triggers fire. The replaced parent row does
  not fire a delete trigger, matching SQLite with the default
  `recursive_triggers = OFF`.

The behavior was checked against Python's `sqlite3` for all five actions and
for the trigger split. `INSERT OR REPLACE` and `REPLACE INTO` share the path,
so the MySQL `REPLACE INTO` form gets the same parent-action handling.

## `legacy_alter_table`

`PRAGMA legacy_alter_table` is now a connection-local 0/1 setting:

```sql
PRAGMA legacy_alter_table;       -- 0
PRAGMA legacy_alter_table = ON;  -- accepted
PRAGMA legacy_alter_table;       -- 1
PRAGMA legacy_alter_table = OFF;
```

At SQ21 it had no effect because `ALTER TABLE ... RENAME` was still rejected
with `0A000`; SQ22 later adds rename and makes the setting control rewrite
behavior (`SQ22_RENAME.md`). The setting was documented and readable, so it was
not silently ignored. `Engine.fork()` copies it like the other connection-local
PRAGMAs.

## Verification

```bash
.venv/bin/python -m pytest -q tests/test_sqlite_foreign_keys.py
.venv/bin/python -m pytest -q tests/test_sqlite_pragmas.py
.venv/bin/python -m pytest -q tests/test_sqlite_dialect.py \
  tests/test_sqlite_composite_keys.py tests/test_sqlite_triggers.py \
  tests/test_sqlite_pragmas.py tests/test_sqlite_foreign_keys.py \
  tests/test_sql_completion.py
.venv/bin/python -m experiments.sql_corpus --dialect sqlite
.venv/bin/python -m pytest -q
```

Focused SQL suite: 86 passed. SQLite corpus: 48/48, 134 steps. SQLite plan:
0 planned, 19 implemented, 5 unsupported. No new runtime dependencies.
