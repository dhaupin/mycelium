---
permalink: sql-corpus
layout: default
title: "SQL compatibility corpus and tests"
description: "Compatibility corpus counts and runners, shared conformance cases, wire tests, and the PostgREST-style stage-2 HTTP slice."
---

# SQL compatibility corpus and tests

## Compatibility corpus

Each case may carry a `lane` tag. `semantics` (the default) means every engine lane must answer
identically: same rows, columns, error code, and message. `execution` marks a case that pins a plan,
scan shape, or cost, which another engine may choose differently; today those are the `EXPLAIN`
cases. The loader rejects any other value, and the receipt reports both counts, so a future
engine-lane matrix can require semantic parity and tolerate plan differences.

The committed PostgreSQL corpus is `sql/corpus/postgres/corpus.json`. It has 127 cases over one
deterministic fixture plus a second `tenants` table: projection, constants, `SHOW`, filters,
`IN`, `LIKE`, `BETWEEN`, `IS NULL`, boolean logic, ordering, `LIMIT`/`OFFSET`, standard paging,
`DISTINCT`, vector L2 and cosine order, aggregates, ordered-set aggregates, `GROUP BY`/`HAVING`,
grouping sets, `ROLLUP`, `CUBE`, inner/left/right/full/cross/self/`USING` joins, derived tables,
`LATERAL`, table functions, `ROWS FROM`, scalar and correlated subqueries, `IN`/`EXISTS`
subqueries, `ANY`/`ALL` subqueries, CTEs, `RETURNING`, `pg_catalog` views and helpers, writes,
transactions, savepoints, abort state, `EXPLAIN`, `EXPLAIN ANALYZE`, `ILIKE`, `DISTINCT ON`, `ON
CONFLICT`, `INSERT ... SELECT`, `VALUES` rows and expressions, `DEFAULT` in inserts, temporary
tables, locking clauses, views, set operations, recursive CTEs, DDL, index and column metadata,
window functions and named windows, aggregate `FILTER`, JSON operators, PostgreSQL arrays and
casts, interval arithmetic, and expected SQLSTATE failures.

`sql/corpus/mysql/corpus.json` holds 107 cases over the same fixture: backtick identifiers, `LIMIT
offset, count`, `?` parameters in reads and writes, `#` comments, backslash strings,
`CONCAT`/`IFNULL`, `SHOW TABLES`/`COLUMNS`/`VARIABLES`, `@@version_comment`, joins, subqueries,
CTEs, grouping, transactions and savepoints, `EXPLAIN`, JSON `->`/`->>`, windows and named windows,
`VALUES ROW(...)`, temporary tables, locking clauses, DDL, `ON DUPLICATE KEY UPDATE`, `REPLACE
INTO`, `INSERT IGNORE`, `AUTO_INCREMENT`, `INSERT ... SELECT`, `DEFAULT` in inserts, views, set
operations, recursive CTEs, `ANY`/`ALL` over subqueries, and explicit rejections for `RETURNING`,
`ILIKE`, `ON CONFLICT`, grouping sets, standard paging, and ordered-set aggregates.

`sql/corpus/sqlite/corpus.json` holds 70 cases over the same fixture: SQLite affinity,
`AUTOINCREMENT`, `WITHOUT ROWID`, `PRAGMA`, JSON1 operators, `GLOB`, `ON CONFLICT`, window
functions, `VALUES` rows and expressions, temporary tables, `DEFAULT` in inserts, DDL, transactions
and savepoints, and explicit rejections for unsupported PostgreSQL and MySQL forms, including
standard paging and ordered-set aggregates.

```bash
python -m experiments.sql_corpus
# postgres corpus: 127/127 passed, 0 failed
python -m experiments.sql_corpus --dialect mysql
# mysql corpus: 107/107 passed, 0 failed
python -m experiments.sql_corpus --dialect sqlite
# sqlite corpus: 70/70 passed, 0 failed
```

The count comes from the `cases` list in each `sql/corpus/<dialect>/corpus.json`. The commands above
run the files and write the three `labs/data/sql_corpus_*_receipt.json` receipts; copy totals from
those receipts when the corpus changes. `scripts/check_docs.py` reads the corpus files and fails
when an active Markdown page states a different total.

The runner writes `labs/data/sql_corpus_receipt.json`, `labs/data/sql_corpus_mysql_receipt.json`,
and `labs/data/sql_corpus_sqlite_receipt.json` with the corpus SHA-256, per-case results, and
failures. `sql/corpus/{postgres,mysql,sqlite}/unsupported.json` records explicit non-goals and later
features (`row-values` is one: row values, `ROW_TO_JSON`, and target-list set-returning functions
are PostgreSQL-only; see
[../labs/PRD_SQL_ROW_VALUES.md](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_SQL_ROW_VALUES.md)).
`experiments/sql_conformance.py` validates those manifests, runs 15 shared cases on all three
dialects, and captures scan/vector `EXPLAIN` snapshots:

```bash
python -m experiments.sql_conformance
# postgres: 15/15 shared cases passed
# mysql: 15/15 shared cases passed
# sqlite: 15/15 shared cases passed
```

The same shared suite also ran live on PostgreSQL 17.12, MariaDB 11.8.9, and SQLite, and all 15
checks passed. The dev extra includes `pg8000` and `pymysql`; `tests/test_pgwire_pg8000.py`
certifies a real Python Postgres driver over pgwire: connection startup, column descriptions,
`SHOW`, transactions, savepoints, rollback, error abort status, aggregates, and vector ordering.
`tests/test_mysql_pymysql.py` certifies PyMySQL over the MySQL wire, and `python -m
experiments.mysql_wire_receipt` writes `labs/data/mysql_wire_receipt.json` (9/9 cases). Unsupported
SQL is part of the corpus, so a new grammar feature must add a passing case and a clear failure
case.

## Tests

```bash
python -m pytest -q tests/test_sql_engine.py tests/test_sql_c4.py tests/test_sql_corpus.py tests/test_sql_dialects.py tests/test_sql_migration.py tests/test_sql_pgwire.py tests/test_sql_planner.py tests/test_sql_vector_join.py tests/test_mysql_wire.py tests/test_mysql_pymysql.py
```

Wire tests drive startup, SSL refusal, simple reads/writes, extended queries with portal suspension,
MySQL packet sequencing, text result sets, error packets, and multi-statement status flags over raw
bytes. A local `psycopg` 3.3 smoke (not a dependency) also returned typed rows for simple and
parameterized queries; PyMySQL is the real MySQL client in the dev test lane.

## Stage 2

Stage 2 is a **PostgREST-style HTTP read slice**. `GET /rest/v1/{table}` uses the same `Engine`,
`Catalog`, and result types as SQL, with `select`, `eq`/`neq`/`gt`/`gte`/`lt`/`lte`/`like`/`ilike`
filters, `in.(...)`, `is.null|true|false`, `not.`, `order`, `limit` (at most 1000), and `offset`;
errors use the PostgREST envelope. Contract and limits are in [POSTGREST.md](/mycelium/postgrest).
Supabase Auth, RLS, Realtime, Storage, and client library parity remain deferred.
[HTTP_API.md](/mycelium/http-api) is a separate surface, not the PostgREST contract. Do not add a
second SQL parser or storage path for HTTP: dialect adapters in
`mycelium_ext/adapters/sql/dialect.py` configure the shared tokenizer and parser without forking the
engine.
