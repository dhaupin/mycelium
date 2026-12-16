# C8 - SQL dialect completion

Date: 2026-12-12

Status: done. PostgreSQL, MySQL, and SQLite now share the completed in-scope
grammar and DDL surface. Stage 2 (Supabase/PostgREST HTTP) is still not
started.

## Scope

C8 closes the grammar and DDL gaps listed in
[`labs/PRD_COMPATIBILITY.md`](../PRD_COMPATIBILITY.md):

- PostgreSQL: `INSERT ... ON CONFLICT`, `ILIKE`, `SELECT DISTINCT ON`,
  JSON1 operators, window functions, aggregate `FILTER`, `CREATE TABLE`,
  `DROP TABLE`, `CREATE INDEX ... USING mycelium`, `ALTER TABLE ADD COLUMN`,
  and `TRUNCATE`.
- MySQL: `INSERT ... ON DUPLICATE KEY UPDATE`, `REPLACE INTO`,
  `INSERT IGNORE`, `AUTO_INCREMENT`, `CREATE TABLE`, `DROP TABLE`,
  `CREATE INDEX`, `ALTER TABLE ADD COLUMN`, `TRUNCATE`, JSON1 operators, and
  window functions.
- SQLite: JSON1 `->` and `->>`, `json_extract`, `json_type`, `json_valid`,
  `json_array_length`, `json_quote`, `json_object`, `json_array`,
  `WITHOUT ROWID`, `AUTOINCREMENT`, window functions, aggregate `FILTER`,
  savepoints, `CREATE INDEX`, `ALTER TABLE ADD COLUMN`, and the documented
  read-only `PRAGMA` set.

DDL is shared by the three dialects. It writes the same
`<database>.schema.json` sidecar, adopts an inferred schema, persists indexes,
and fails with SQLSTATE `0A000` inside a transaction. A read-only database
rejects DDL with SQLSTATE `25006`. `CREATE INDEX` indexes appear in
`pg_class`, `pg_attribute`, `pg_index`, and `pg_indexes`; the primary-key index
keeps its existing OID range.

## Evidence

```bash
python -m experiments.sql_corpus
# postgres corpus: 83/83 passed, 0 failed

python -m experiments.sql_corpus --dialect mysql
# mysql corpus: 21/21 passed, 0 failed

python -m experiments.sql_corpus --dialect sqlite
# sqlite corpus: 46/46 passed, 0 failed

python -m experiments.sqlite_corpus
# sqlite SQ0: 46 cases, 115 steps, 0 planned, 6 implemented, 8 unsupported
```

Committed receipts:

- `labs/data/sql_corpus_receipt.json`
- `labs/data/sql_corpus_mysql_receipt.json`
- `labs/data/sql_corpus_sqlite_receipt.json`
- `labs/data/sqlite_corpus_plan.json`
- `labs/data/sqlite_corpus_plan.json` points at
  `sql/corpus/sqlite/implemented.json` for the 6 completed later features.

Tests:

- `tests/test_sql_completion.py` covers the new grammar, DDL, upserts, JSON1,
  windows, savepoints, `PRAGMA`, cross-dialect rejection, read-only rejection,
  and DDL-in-transaction rejection.
- `tests/test_sql_corpus.py`, `tests/test_sqlite_corpus.py`,
  `tests/test_sqlite_ddl.py`, `tests/test_sqlite_sq3.py`,
  `tests/test_sqlite_dialect.py`, `tests/test_sql_dialects.py`,
  `tests/test_sql_engine.py`, `tests/test_sql_catalog.py`, and
  `tests/test_sql_planner.py` stay green.

## Remaining unsupported

The SQLite unsupported list is now only `never` items: SQLite file format,
`ATTACH DATABASE`, FTS3/4/5, R-Tree, loadable extensions, triggers, views, and
virtual tables. Across dialects, `UNION`/`INTERSECT`/`EXCEPT`, recursive CTEs,
`LATERAL`, `NATURAL` joins, `INSERT ... SELECT`, triggers, views, and full-text
search remain out of scope. Stage 2 is not started.
