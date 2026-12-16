# T179 - PostgreSQL dialect corpus and real-client certification

**Date:** 2026-12-14
**Status:** done
**Scope:** C7 corpus portion of `labs/PRD_COMPATIBILITY.md`; R3 corpus portion
of `labs/PRD_REPO.md`.

## What shipped

- `sql/corpus/postgres/corpus.json` is the committed PostgreSQL corpus. It has
  36 cases over one deterministic three-row fixture with a 4D vector column.
- `experiments/sql_corpus.py` loads, validates, and runs the corpus. Each case
  gets a fresh database, so a DML or transaction case cannot leak state into
  the next case. The runner writes `labs/data/sql_corpus_receipt.json`.
- The dev extra now includes `pg8000`, and `tests/test_pgwire_pg8000.py`
  certifies a real Python Postgres driver over pgwire.

## Coverage

| Area | Cases |
| --- | --- |
| Projection and constants | `select-projection`, `select-constants`, `show-server-version` |
| Filters | equality, `IN`, `LIKE`, `BETWEEN`, `IS NULL`, `IS NOT NULL`, `AND`/`OR`/`NOT` |
| Ordering and shape | `ORDER BY`, `LIMIT`, `OFFSET`, `DISTINCT` |
| Vector | L2 `<->`, cosine `vector_distance`, vector order with a payload filter |
| Aggregates | `count`, `sum`, `avg`, `min`, `max`, `GROUP BY`, `HAVING` |
| Writes | `INSERT`, `UPDATE`, `DELETE`, each with a read-back |
| Transactions | rollback, commit, savepoint recovery, abort state |
| Plans | `EXPLAIN` scan, `EXPLAIN` vector search, `EXPLAIN ANALYZE` |
| Unsupported SQL | unknown table/column, vector width, primary-key update, savepoint outside a block, join, CTE, `RETURNING` |

The corpus checks command tags, column names, row values, JSON plan subsets, and
SQLSTATE codes. It is data-only; the runner does not execute corpus-provided
code.

## Real client

`pg8000` connects to `PgServer` and passes:

- startup and `SHOW server_version`;
- column descriptions and ordered result rows;
- explicit `BEGIN`, `SAVEPOINT`, `ROLLBACK TO SAVEPOINT`, `COMMIT`;
- implicit DBAPI transaction handling with `connection.commit()` and
  `connection.rollback()`;
- duplicate-key error `23505`, then aborted-state error `25P02`, then
  `ROLLBACK`;
- `count(*)` and cosine vector ordering.

This is a Python driver certification, not a claim that every Postgres client
or ORM works.

## Bug found and fixed

The corpus found that `Engine.execute` did not abort a transaction when a
statement raised directly. Pgwire marked the transaction failed in its error
path, but a direct engine caller could catch an error and continue. PostgreSQL
aborts the block on error. `Engine.execute` now marks the transaction failed on
any statement error except a nested `BEGIN`, which stays a non-fatal protocol
error. `ROLLBACK TO SAVEPOINT` still recovers. The engine test now proves the
direct path without calling `fail_transaction()`.

## Evidence

```text
$ python -m experiments.sql_corpus
postgres corpus: 36/36 passed, 0 failed

$ python -m pytest -q tests/test_sql_corpus.py tests/test_pgwire_pg8000.py
4 passed
```

The receipt records the corpus SHA-256, per-case results, and any failures.

## Limits and next

- The corpus is single-table PostgreSQL-style SQL. It does not claim joins,
  subqueries, CTEs, additional dialects, or full PostgreSQL compatibility.
- Unsupported cases are deliberate; adding a feature means adding a passing
  case and keeping a clear failure case for the remaining gap.
- Next at T179: C4 joins/subqueries/CTEs, then the `mycelium-sql` crate part
  of R3.

> **Update 2026-12-16:** T180 and later SQL work add joins, subqueries, CTEs,
> schema migration, set operations, recursive CTEs, `INSERT ... SELECT`, and
> read-only views across PostgreSQL, MySQL, and SQLite. T231 tunes the shared
> executor without changing the dialect surface. The corpora now pass
> PostgreSQL 87/87, MySQL 85/85, and SQLite 55/55 (see `labs/TASKS.md` and
> `docs/SQL.md`); the `mycelium-sql` crate remains a deferred structural item,
> not a SQL feature gap.
