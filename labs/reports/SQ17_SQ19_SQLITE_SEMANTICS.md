# SQ17-SQ19 - SQLite foreign-key and ATTACH semantics

> **Update 2026-12-16:** SQ20-SQ22 and T230 later add composite keys, REPLACE
> actions, rename, recursive triggers, and shared SQL features. Current corpora
> pass PostgreSQL 87/87, MySQL 85/85, and SQLite 55/55 (161 steps). The counts
> and limits below are the SQ17-SQ19 snapshot; see `docs/SQL.md` and
> `labs/TASKS.md`.

Date: 2026-12-16
Status: done
Scope: `mycelium_ext/adapters/sql`, tests only. No core package change.

## What changed

### SQ17 - `ON UPDATE` actions and literal defaults

- `Column` stores `default` and `has_default`; schema version 2 persists them.
- `ForeignKey` stores `name`, `on_delete`, `on_update`, `deferrable`, and
  `initially`.
- `UPDATE` accepts a primary-key change when the new key is free. It builds an
  `ON UPDATE` plan before writing:
  - `NO ACTION` and `RESTRICT` fail with `23503`.
  - `CASCADE` rewrites the child key.
  - `SET NULL` writes `NULL`.
  - `SET DEFAULT` writes the declared default, or `NULL`.
- `SET DEFAULT` on delete uses the same default lookup.
- `INSERT` fills omitted columns from literal defaults. Expression defaults
  fail closed with `0A000`.
- A key update that collides with an existing row returns `23505`.
- Self-referential `ON UPDATE` fails closed; self-referential delete actions
  still work.

### SQ18 - deferred constraints

- Parser accepts `DEFERRABLE`, `NOT DEFERRABLE`, `INITIALLY DEFERRED`, and
  `INITIALLY IMMEDIATE` on column and table foreign keys.
- Immediate constraints are checked at statement end. Deferred constraints are
  skipped until `COMMIT`.
- `COMMIT` runs the deferred check before closing the transaction. A violation
  raises `23503` and rolls back staged writes.
- A rolled-back deferred violation leaves the prior committed state intact.

### SQ19 - writable attached databases

- `ATTACH DATABASE` opens the attached snapshot read-write instead of
  read-only.
- `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `CREATE TABLE`, `ALTER TABLE`,
  `CREATE INDEX`, and `DROP TABLE` route through the schema-qualified catalog
  and the attached store.
- Attached schema changes persist in `<attached>.schema.json`.
- Attached writes are rejected inside a transaction with `0A000`. The primary
  and attached snapshots do not share an atomic commit.
- Attached views and triggers remain unsupported and fail closed with `0A000`.
- `Catalog.save_schema` now saves every table owned by that catalog. The old
  `table.db is None` filter wrote `dropped: true` for attached catalogs because
  all their tables carry a `db` reference.

## Compatibility notes

- Schema version 2 is unchanged in shape; new fields are optional and old
  schemas load without them.
- Existing snapshots and single-table keys are untouched.
- `MATCH` is parsed and ignored, matching SQLite, which does not enforce
  `MATCH` either. Composite foreign keys still fail with `0A000`; they need a
  composite storage key and are not faked with a concatenated text key.
- The attached-write boundary is single-database and non-transactional. This is
  not SQLite's multi-database atomic commit.

## Verification

```bash
.venv/bin/python -m pytest -q tests/test_sqlite_foreign_keys.py
.venv/bin/python -m pytest -q tests/test_sqlite_attach.py
.venv/bin/python -m pytest -q tests/test_sqlite_pragmas.py tests/test_sqlite_ddl.py
```

- `tests/test_sqlite_foreign_keys.py`: 22 passed.
- `tests/test_sqlite_attach.py`: 14 passed.
- `tests/test_sqlite_pragmas.py`: 11 passed.
- `tests/test_sqlite_ddl.py`: 10 passed.
- Focused SQL set: 57 passed.
- Full Python suite: 1262 passed.
- PostgreSQL corpus: 83/83. MySQL corpus: 21/21. SQLite corpus: 48/48.
- `python scripts/check_docs.py`: 218 markdown files, 0 missing links, 0
  release-version drift.

## Files

- `mycelium_ext/adapters/sql/catalog.py`
- `mycelium_ext/adapters/sql/parser.py`
- `mycelium_ext/adapters/sql/executor.py`
- `tests/test_sqlite_foreign_keys.py`
- `tests/test_sqlite_attach.py`
- `tests/test_sql_engine.py`, `tests/test_sql_c4.py`,
  `sql/corpus/postgres/corpus.json` (primary-key updates are now a success case)
- `labs/PRD_SQLITE_PRAGMAS.md`, `labs/PRD_SQLITE.md`, `labs/DECISIONS.md`,
  `docs/SQL.md`, `CHANGELOG.md`, `labs/TASKS.md`
