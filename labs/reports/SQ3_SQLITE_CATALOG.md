# SQ3 - SQLite catalog and connection state

> **Update 2026-12-16:** SQ4-SQ22 and T230 later complete the SQLite/D1 lane and
> shared SQL features; source paths moved to `mycelium_ext/adapters/sql/`. Current
> corpora pass PostgreSQL 87/87, MySQL 85/85, and SQLite 55/55 (161 steps); the
> SQLite plan has 0 planned, 21 implemented, and 5 unsupported. The 33/33 counts
> below are the SQ3 snapshot. See `docs/SQL.md` and `labs/TASKS.md`.

> Superseded by SQ13-SQ16: SQLite schema v2 stores multiple tables and
> `journal_mode`/`synchronous`/`foreign_keys` are functional. See
> [PRD_SQLITE_PRAGMAS.md](../PRD_SQLITE_PRAGMAS.md).


Date: 2026-12-12

Status: complete. SQLite exposes `sqlite_master` / `sqlite_schema`, maps
`rowid` to the primary key, tracks `last_insert_rowid()` and `changes()` per
connection, and supports the small `PRAGMA` set. The SQLite corpus is 33 cases
and 78 steps; it passes 33/33. PostgreSQL stays 75/75 and MySQL stays 15/15.

## Scope

Implemented:

- `sqlite_master` and `sqlite_schema` as read-only catalog relations over the
  primary collection.
- `rowid` as an alias for the primary key in explicit SQLite column
  references.
- `last_insert_rowid()` and `changes()`.
- `PRAGMA table_info(table)`, `PRAGMA index_list(table)`, and
  `PRAGMA database_list`.
- `PRAGMA name = table` as an alternative to `PRAGMA name(table)`.
- SQLite-only gating. PostgreSQL and MySQL reject `PRAGMA`, `sqlite_master`,
  and `rowid`.

Not implemented:

- D1-style HTTP endpoints (SQ4).
- Dynamic type affinity and later SQLite features (SQ5).
- `AUTOINCREMENT`, `WITHOUT ROWID`, FTS, JSON1, triggers, views, virtual
  tables, extensions, or a `.sqlite` file format.
- Writable `sqlite_master`; it is a read-only view.

## Behavior

`sqlite_master` has the SQLite columns `type`, `name`, `tbl_name`, `rootpage`,
and `sql`. It lists the primary collection as a `table` row and its implicit
`<table>_pkey` index as an `index` row. Extra read-only collections in the
catalog are not part of the main database, so they are not listed. The `sql`
column is reconstructed from the catalog, including declared column types and
`NOT NULL`.

`rowid` resolves to the stored primary key for SQLite queries, including
qualified references such as `documents.rowid` and predicates such as
`WHERE rowid = 'b'`. It is deliberately hidden from `SELECT *`, and an
`UPDATE` does not write a `rowid` field into the payload.

`last_insert_rowid()` starts at `0` and returns the last key written by an
`INSERT` on that engine connection. An `INSERT OR IGNORE` that inserts nothing
leaves the previous value in place. `changes()` starts at `0` and reports the
affected-row count of the last `INSERT`, `UPDATE`, or `DELETE`; conflict
updates count as one changed row and ignored conflicts count as zero.

`PRAGMA table_info(table)` returns `cid`, `name`, `type`, `notnull`,
`dflt_value`, and `pk`. `PRAGMA index_list(table)` returns `seq`, `name`,
`unique`, `origin`, and `partial` for the implicit primary-key index.
`PRAGMA database_list` returns one `main` row with the snapshot path. Missing
tables return no rows for `table_info` and `index_list`; an unknown `PRAGMA`
name fails with SQLSTATE `0A000`.

## Corpus

`sql/corpus/sqlite/corpus.json` grows from 26 to 33 cases and from 46 to 78
steps. New cases:

- `sqlite-master`
- `rowid`
- `last-insert-rowid`
- `changes`
- `pragma-table-info`
- `pragma-index-list`
- `pragma-database-list`

The remaining planned features are two SQ4 features and three SQ5 features.
`python -m experiments.sqlite_corpus` reports 33 cases, 78 steps, 5 planned,
and 15 unsupported.

## Verification

```bash
python -m experiments.sql_corpus --dialect sqlite   # 33/33
python -m experiments.sql_corpus                    # 75/75
python -m experiments.sql_corpus --dialect mysql    # 15/15
python -m experiments.sqlite_corpus                 # 33 cases, 78 steps
python -m pytest -q tests/test_sqlite_sq3.py \
  tests/test_sqlite_corpus.py tests/test_sqlite_ddl.py
```

Results:

- Python: 1,111 passed.
- Node: 247 passed.
- PostgreSQL corpus: 75/75.
- MySQL corpus: 15/15.
- SQLite corpus: 33/33.
- `python -m experiments.sqlite_corpus`: 33 cases, 78 steps, 5 planned, 15
  unsupported.
- `npm run check`: every coreforge gate passed.
- `python scripts/check_docs.py` and `python scripts/check_release.py` passed.

## Files

- `mycelium/sql/parser.py`: `PRAGMA` statement and target parsing.
- `mycelium/sql/executor.py`: catalog view, `rowid`, connection state,
  `PRAGMA` execution, and SQLite type rendering.
- `mycelium/sql/dialect.py`: SQLite function allowlist.
- `tests/test_sqlite_sq3.py`: catalog, `rowid`, state, `PRAGMA`, and
  dialect-boundary tests.
- `tests/test_sqlite_corpus.py`: corpus counts and plan receipt.
- `sql/corpus/sqlite/corpus.json`: seven new cases.
- `sql/corpus/sqlite/planned.json`: SQ3 features removed.
- `labs/data/sql_corpus_sqlite_receipt.json`,
  `labs/data/sqlite_corpus_plan.json`: regenerated receipts.

## Risks

- `rowid` is a string key here, not a hidden integer. The documented contract
  says this explicitly; SQLite code that expects an integer rowid needs a
  different lane.
- `sqlite_master` is a catalog view, not a writable SQLite schema table.
- `PRAGMA` is a small read-only set. Unsupported pragmas fail closed rather
  than pretending to be a full SQLite configuration surface.
- The schema sidecar remains outside the snapshot; copy it with the database
  when moving a SQLite-schema database.

## Next gate

SQ4: D1-style `POST /query` and `POST /execute` over the same executor. Add
HTTP corpus cases first. Do not add SQ5 dynamic-affinity features before SQ4
closes.
