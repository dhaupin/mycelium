# T221 MySQL corpus expansion

Date: 2026-12-16

## Result

The MySQL grammar corpus grows from 22 cases to 81 cases and 124 steps. The
new cases cover:

- filters: equality, `IN`, `LIKE`, `BETWEEN`, `IS NULL`, `IS NOT NULL`, and
  mixed `AND`/`OR`/`NOT`;
- ordering, `DISTINCT`, aggregates, `HAVING`, `CASE`, and `DISTINCT`
  aggregates;
- vector order and `vector_distance`;
- inner, left, right, cross, `USING`, and self joins;
- derived tables, scalar/correlated/`IN`/`EXISTS`/`NOT EXISTS` subqueries;
- single and multiple CTEs, including column aliases;
- `BEGIN`/`COMMIT`/`ROLLBACK` and savepoints;
- `EXPLAIN` scan and vector plans;
- MySQL `SHOW VARIABLES`, `SHOW COLUMNS`, `@@version_comment`, JSON `->` and
  `->>`, multi-row insert, and window partitioning;
- DDL: create table, create/drop index, add/drop column, drop table;
- explicit rejections for `RETURNING`, `ILIKE`, and `ON CONFLICT`, which are
  PostgreSQL/SQLite features that MySQL does not accept.

The PostgreSQL and SQLite corpora are unchanged.

## Evidence

```bash
python -m experiments.sql_corpus --dialect mysql
python -m experiments.sql_corpus
python -m experiments.sql_corpus --dialect sqlite
```

- PostgreSQL: 84/84.
- MySQL: 81/81.
- SQLite: 51/51.

## Limits

- This is grammar and engine coverage. It does not prove MySQL protocol
  parity; the separate wire and prepared-statement receipts do that.
- `FULL JOIN` remains a shared-grammar feature and is not claimed as MySQL
  server behavior.
- `RETURNING`, `ILIKE`, and `ON CONFLICT` are intentionally rejected by the
  MySQL adapter; the corpus pins those errors.

> **Update 2026-12-16:** T230 later grows the corpora to PostgreSQL 87/87,
> MySQL 85/85, and SQLite 55/55 and adds `INSERT ... SELECT`, views, set
> operations, recursive CTEs, and related grammar. See `labs/TASKS.md` and
> `docs/SQL.md`.
