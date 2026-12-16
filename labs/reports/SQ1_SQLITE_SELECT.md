# SQ1 - SQLite L0 SELECT and corpus pass

**Status:** done
**Date:** 2026-12-12
**Branch:** `hypha/sqlite-sq1`
**Base:** `staging`
**Related:** SQ0 corpus, `PRD_SQLITE.md`, `docs/SQL.md`
**Note:** SQ2 has since added SQLite DDL; the "not implemented" list below is
the SQ1 snapshot, not the current lane state. See
[SQ2_SQLITE_DDL.md](SQ2_SQLITE_DDL.md).

## Goal

Add the SQLite dialect adapter and make the committed SQ0 corpus pass. The
corpus includes reads plus the write forms needed by its read-back cases, so SQ1
also covers `CASE`, `typeof`, `INSERT OR REPLACE`, `INSERT OR IGNORE`, and
`ON CONFLICT`.

## What shipped

- `mycelium/sql/dialect.py`: `SQLITE` dialect registered in `DIALECTS` and as
  the `sqlite3` alias. It enables `?`/`?NNN` and `:name`/`@name`/`$name`
  parameters, `LIMIT offset, count`, `LIMIT -1` as unlimited, `RETURNING`,
  ASCII case-insensitive `LIKE`, and `NULL`-first ascending ordering, with a
  SQLite function allowlist. The shared tokenizer now accepts `/* ... */`
  block comments.
- `mycelium/sql/parser.py`: `CASE` / `WHEN` / `THEN` / `ELSE` / `END`; SQLite
  `INSERT OR REPLACE`, `INSERT OR IGNORE`, and
  `ON CONFLICT [(columns)] DO NOTHING|DO UPDATE SET ...`. The upsert forms are
  rejected by the PostgreSQL and MySQL dialects.
- `mycelium/sql/executor.py`: `CASE` evaluation (searched and simple forms),
  `typeof()`, `sqlite_version()`, `ifnull()`, and conflict handling with
  `excluded.*` references. `ON CONFLICT` targets must be the primary key.
  `INSERT OR REPLACE` replaces a whole row. `DO NOTHING` skips conflicts and
  reports `INSERT 0 0`; `DO UPDATE` reports `INSERT 0 1` and works with
  `RETURNING`.
- `experiments/sql_corpus.py`: `sqlite` is a runnable dialect, not a planned
  one. `python -m experiments.sql_corpus --dialect sqlite` writes
  `labs/data/sql_corpus_sqlite_receipt.json`.
- `experiments/sqlite_corpus.py`: the SQ0 plan receipt now reports
  `implemented: true` and `next_gate: "SQ2"`.

## Evidence

```bash
python -m experiments.sql_corpus --dialect sqlite
# sqlite corpus: 21/21 passed, 0 failed

python -m experiments.sql_corpus
# postgres corpus: 75/75 passed, 0 failed

python -m experiments.sql_corpus --dialect mysql
# mysql corpus: 15/15 passed, 0 failed

python -m experiments.mysql_wire_receipt
# mysql wire: 9/9 passed, 0 failed

python -m experiments.mysql_prepared_receipt
# mysql prepared: 6/6 passed, 0 failed

python -m experiments.sqlite_corpus
# sqlite SQ0: 21 cases, 29 steps, 14 planned, 15 unsupported

python -m pytest -q
# 1082 passed
```

Receipts:

- `labs/data/sql_corpus_sqlite_receipt.json` - 21/21 corpus pass.
- `labs/data/sqlite_corpus_plan.json` - plan with `implemented: true`.

Tests:

- `tests/test_sqlite_corpus.py` - dialect registration, corpus shape, 21/21
  pass, plan receipt.
- `tests/test_sqlite_dialect.py` - `?`/`?NNN` and named parameters, block
  comments, `LIMIT offset, count`, `LIMIT -1`, `CASE`, `typeof`,
  `sqlite_version`, `ifnull`, case-insensitive `LIKE`, `INSERT OR REPLACE`,
  `INSERT OR IGNORE`, `ON CONFLICT DO UPDATE/NOTHING`, `RETURNING`,
  conflict-target validation, duplicate-key rejection, and rejection by
  PostgreSQL/MySQL.

## What this does not claim

- No `CREATE TABLE` or other DDL. `planned.json` still carries the DDL cases.
- No `sqlite_master`, `rowid`, `last_insert_rowid()`, `changes()`, or `PRAGMA`.
  Those are SQ3.
- No D1-style HTTP surface. That is SQ4.
- No `.sqlite` / `.sqlite3` file format. Mycelium snapshots remain the storage
  format.
- No dynamic type affinity, window functions, FTS, JSON1, triggers, views,
  virtual tables, or extensions.

## Next gate

SQ2: DDL and the remaining write slice. `ON CONFLICT` is already implemented
because the SQ0 corpus needed it. Do not add `sqlite_master`, `rowid`, or
`PRAGMA` before SQ3.

## SQ3 update

SQ2 and SQ3 are now closed. The corpus has grown to 33 cases and 78 steps;
it passes 33/33. `sqlite_master`, `rowid`, `last_insert_rowid()`, `changes()`,
and the small `PRAGMA` set are implemented. See
`labs/reports/SQ3_SQLITE_CATALOG.md`.

## Later updates

SQ4-SQ22 and T230 later complete the SQLite/D1 lane and shared SQL features;
source paths moved to `mycelium_ext/adapters/sql/` (AC13). Current corpora pass
PostgreSQL 87/87, MySQL 85/85, and SQLite 55/55 (161 steps), with 0 planned,
21 implemented, and 5 unsupported SQLite features. The `Next gate` and "not
implemented" list above are the SQ1 snapshot; current state is in `docs/SQL.md`
and `labs/TASKS.md`.
