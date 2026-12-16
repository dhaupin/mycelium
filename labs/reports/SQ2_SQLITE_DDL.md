# SQ2 - SQLite DDL and remaining writes

> Superseded by SQ13-SQ16: SQLite schema v2 stores multiple tables and
> `journal_mode`/`synchronous`/`foreign_keys` are functional. See
> [PRD_SQLITE_PRAGMAS.md](../PRD_SQLITE_PRAGMAS.md).


**Status:** done
**Date:** 2026-12-12
**Branch:** `hypha/sqlite-sq2`
**Base:** `staging`
**Related:** SQ0 corpus, SQ1 dialect, `PRD_SQLITE.md`, `docs/SQL.md`

## Goal

Add the first SQLite DDL slice: `CREATE TABLE [IF NOT EXISTS]` and
`DROP TABLE [IF EXISTS]` over the shared SQL engine. A declared schema must
survive a reopen even when the collection is empty, and the PostgreSQL/MySQL
lanes must stay unchanged.

## What shipped

- `mycelium/sql/parser.py`: SQLite-only `CREATE TABLE` and `DROP TABLE`
  statements. Columns accept `TEXT`, `VARCHAR(n)`, `INTEGER`, `REAL`,
  `NUMERIC`, `BOOLEAN`, `JSON`, and `BLOB`; inline and table-level
  `PRIMARY KEY` plus `NOT NULL` are parsed. Other constraints fail with a clear
  syntax error.
- `mycelium/sql/executor.py`: a table needs one `TEXT PRIMARY KEY` and one
  `BLOB` vector column. Declared `NOT NULL` is enforced on `INSERT` and
  `UPDATE`. `CREATE TABLE` adopts the primary collection's inferred schema;
  a later duplicate without `IF NOT EXISTS` fails with SQLSTATE `42P07`.
  `DROP TABLE` deletes the collection's rows and writes a schema tombstone, so
  the table stays gone after a reopen. DDL is rejected by PostgreSQL/MySQL, by
  a read-only database (`25006`), and inside a transaction (`0A000`).
- `mycelium/sql/catalog.py`: the declared schema is stored in
  `<database>.schema.json` and loaded by `Catalog.from_store()`. The sidecar is
  validated on read and fails closed for a malformed document, a dimension
  mismatch, a missing key/vector, or a table-name mismatch.
- `experiments/sql_corpus.py`: a case can set `"empty": true` to start from an
  empty collection, which is how DDL cases avoid the populated fixture.
- `experiments/sqlite_corpus.py`: the plan receipt now reports `next_gate:
  "SQ3"`; the two SQ2 features moved from `planned.json` into the executable
  corpus.

## Scope boundary

The SQL lane still writes one collection per database. `CREATE TABLE` names the
primary collection; a second table name is rejected with `0A000`. Additional
tables remain read-only joins in a catalog, as before. D1 multi-table DDL is a
later slice, not a claim of this report.

## Evidence

```bash
python -m experiments.sql_corpus --dialect sqlite
# sqlite corpus: 26/26 passed, 0 failed

python -m experiments.sql_corpus
# postgres corpus: 75/75 passed, 0 failed

python -m experiments.sql_corpus --dialect mysql
# mysql corpus: 15/15 passed, 0 failed

python -m experiments.sqlite_corpus
# sqlite SQ0: 26 cases, 46 steps, 12 planned, 15 unsupported

python -m pytest -q
# 1101 passed

PATH="$PWD/.venv/bin:$PATH" node --test tests/*.test.mjs
# 247 passed

npm run check
# 27 gates ran, 10 skipped (tier 3 behind --all), all pass
```

Receipts:

- `labs/data/sql_corpus_sqlite_receipt.json` - 26/26 corpus pass.
- `labs/data/sqlite_corpus_plan.json` - `next_gate: "SQ3"`, 12 remaining
  planned features.

Tests:

- `tests/test_sqlite_ddl.py` - create/insert/select, reopen persistence,
  inferred-schema adoption, duplicate rejection, table-level primary key,
  required key/vector, declared `NOT NULL` on insert and update, drop and
  schema cleanup, SQLite-only rejection, read-only and transaction guards, and
  malformed schema rejection.
- `tests/test_sqlite_corpus.py` - 26-case corpus shape, 26/26 pass, and the
  updated plan receipt.

## What this does not claim

- No `sqlite_master`, `rowid`, `last_insert_rowid()`, `changes()`, or `PRAGMA`.
  Those are SQ3.
- No D1-style HTTP surface. That is SQ4.
- No multiple writable collections from DDL.
- No dynamic type affinity, `AUTOINCREMENT`, `WITHOUT ROWID`, FTS, JSON1,
  triggers, views, virtual tables, or extensions.
- No `.sqlite` / `.sqlite3` file format. Mycelium snapshots remain the storage
  format; the schema sidecar is SQL metadata, not a SQLite file.

## Next gate

SQ3: `sqlite_master`, `rowid`, `last_insert_rowid()`, `changes()`, and the small
`PRAGMA` set. Add corpus cases first. Do not start D1 HTTP before SQ3 closes.

## SQ3 update

SQ3 is now closed. The corpus has grown to 33 cases and 78 steps; it passes
33/33. `sqlite_master`, `rowid`, `last_insert_rowid()`, `changes()`, and the
small `PRAGMA` set are implemented. See
`labs/reports/SQ3_SQLITE_CATALOG.md`.

## Later updates

SQ4-SQ22 and T230 later complete the SQLite/D1 lane and shared SQL features;
source paths moved to `mycelium_ext/adapters/sql/` (AC13). Current corpora pass
PostgreSQL 87/87, MySQL 85/85, and SQLite 55/55 (161 steps), with 0 planned,
21 implemented, and 5 unsupported SQLite features. The paths and limits above
are the SQ2 snapshot; current state is in `docs/SQL.md` and `labs/TASKS.md`.
