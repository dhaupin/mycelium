# C8 - SQL dialect completion

Date: 2026-12-12

Status: done. PostgreSQL, MySQL, and SQLite now share the completed in-scope
grammar and DDL surface. Stage 2 (Supabase/PostgREST HTTP) had not started at
C8; T222 later adds a read-only PostgREST-style slice
(`T222_POSTGREST_READ.md`).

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
# postgres corpus: 87/87 passed, 0 failed

python -m experiments.sql_corpus --dialect mysql
# mysql corpus: 85/85 passed, 0 failed

python -m experiments.sql_corpus --dialect sqlite
# sqlite corpus: 55/55 passed, 0 failed

python -m experiments.sqlite_corpus
# sqlite SQ0: 55 cases, 161 steps, 0 planned, 21 implemented, 5 unsupported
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
- `tests/test_sql_insert_select.py`, `tests/test_sql_set_ops.py`, and
  `tests/test_sql_recursive_cte.py` cover T230.
- `tests/test_sql_corpus.py`, `tests/test_sqlite_corpus.py`,
  `tests/test_sqlite_ddl.py`, `tests/test_sqlite_sq3.py`,
  `tests/test_sqlite_dialect.py`, `tests/test_sql_dialects.py`,
  `tests/test_sql_engine.py`, `tests/test_sql_catalog.py`, and
  `tests/test_sql_planner.py` stay green.

## Performance

A 5,000-row local table, nine timed runs, median latency:

| Dialect | Filter | Union | Recursive CTE |
| --- | --- | --- | --- |
| PostgreSQL | 10.3 ms | 26.3 ms | 1.1 ms |
| MySQL | 10.4 ms | 26.6 ms | 1.1 ms |
| SQLite | 10.9 ms | 28.0 ms | 1.1 ms |

SQLite comparisons take a same-type fast path before affinity conversion.
The remaining gap is storage-class dispatch, not the new grammar.

## Remaining unsupported

The SQLite unsupported list is now only five `never` items: SQLite file
format, FTS3/4/5, R-Tree, loadable extensions, and virtual tables. At C8,
`UNION`/`INTERSECT`/`EXCEPT`, recursive CTEs, `INSERT ... SELECT`, and
PostgreSQL/MySQL views were out of scope. T230 adds those and keeps `LATERAL`,
`NATURAL` joins, PostgreSQL/MySQL triggers, and full-text search out of scope.
Stage 2 had not started at C8; T222 later adds the read-only PostgREST-style
slice.
