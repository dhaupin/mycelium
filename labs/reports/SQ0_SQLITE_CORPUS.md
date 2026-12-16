# SQ0 - SQLite/D1 corpus and unsupported list

**Status:** done
**Date:** 2026-12-12
**Branch:** `hypha/mysql-c7b`
**Base:** `staging`
**Related:** T187 MySQL wire hardening, ADR-57, `PRD_SQLITE.md`
**Later:** SQ1 registered the SQLite dialect and made the corpus pass 21/21;
SQ2 added DDL and grew the corpus to 26/26. See
`labs/reports/SQ1_SQLITE_SELECT.md` and `labs/reports/SQ2_SQLITE_DDL.md`.

## Goal

Collect the SQLite/D1 query corpus and the unsupported-feature list before any
SQLite dialect code exists. SQ0 is evidence collection, not execution.

## What shipped

- `sql/corpus/sqlite/corpus.json`: 21 executable cases, 29 steps, over the same
  deterministic `documents` / `tenants` fixture used by the other SQL corpora.
- `sql/corpus/sqlite/planned.json`: 14 features with an owning gate.
- `sql/corpus/sqlite/unsupported.json`: 15 features marked `later` or `never`.
- `experiments/sqlite_corpus.py`: validates all three files and writes
  `labs/data/sqlite_corpus_plan.json`.
- `tests/test_sqlite_corpus.py`: proves the corpus shape, the planned gate
  counts, and that the SQLite dialect is still refused by the shared runner.

## Corpus coverage

Executable cases cover:

- `SELECT`, `WHERE`, `ORDER BY`, `LIMIT`, `LIMIT ... OFFSET`, and `?`
  parameters;
- `COALESCE`, `typeof`, `CASE`, `LIKE`, `IN`, `BETWEEN`, `IS NULL`, and
  `DISTINCT`;
- `GROUP BY` with `COUNT` and `SUM`, joins, a non-recursive CTE, and a scalar
  subquery;
- `INSERT`, `UPDATE`, `DELETE`, and read-back;
- `ON CONFLICT(id) DO UPDATE`, `ON CONFLICT(id) DO NOTHING`, and
  `INSERT OR REPLACE`.

`rowid` is not in the executable corpus. SQ3 maps `rowid` to the primary key, so
a case would encode the Mycelium contract rather than a hidden SQLite integer.
`CREATE TABLE`, `sqlite_master`, `rowid`, `last_insert_rowid()`, `changes()`,
the three planned `PRAGMA`s, and the D1 endpoints are in `planned.json`.

## Unsupported list

`never`:

- `.sqlite` / `.sqlite3` file format;
- `ATTACH DATABASE`;
- FTS3/FTS4/FTS5;
- R-Tree;
- loadable extensions;
- triggers;
- views;
- virtual tables.

`later`:

- JSON1 path operators;
- `AUTOINCREMENT`;
- `WITHOUT ROWID`;
- dynamic type affinity;
- window functions;
- SQLite savepoint parity;
- full `PRAGMA` parity.

## Evidence

```bash
python -m experiments.sqlite_corpus
# sqlite SQ0: 21 cases, 29 steps, 14 planned, 15 unsupported
python -m pytest -q tests/test_sqlite_corpus.py
```

Receipt: `labs/data/sqlite_corpus_plan.json`. It records the SHA-256 of each
input, the case and step counts, the planned features by gate, and the
unsupported features by status.

## What this does not claim

- The SQLite dialect is not implemented. `experiments/sql_corpus.py` still
  refuses `sqlite` as a planned dialect, and `DIALECTS` does not contain it.
- No `.sqlite` file is read or written.
- No SQLite query has been executed by Mycelium. SQ1 adds the dialect and runs
  this corpus.
- D1 is a planned HTTP shape, not a live endpoint.

## Next gate

SQ1: add the SQLite dialect adapter for L0 `SELECT` and make the executable
corpus pass. Do not start SQ1 features that are still in `planned.json` without
moving them into the corpus first.

## SQ3 update

SQ1-SQ3 are now closed. The corpus has grown to 33 cases and 78 steps; it
passes 33/33. See `labs/reports/SQ3_SQLITE_CATALOG.md`.

## Later updates

SQ4 adds the D1 HTTP endpoints; SQ5-SQ22 complete the SQLite/D1 lane
(dynamic affinity, query plans, views, triggers, embedded connector,
`ATTACH DATABASE`, durable PRAGMAs, schema v3 composite and deferred foreign
keys, and attached DML/DDL). T230 adds shared `INSERT ... SELECT`, set
operations, recursive CTEs, and PostgreSQL/MySQL views. The "What this does not
claim" section and the SQ1 next gate are the SQ0 snapshot; current state is in
`docs/SQL.md` and `labs/TASKS.md`.
