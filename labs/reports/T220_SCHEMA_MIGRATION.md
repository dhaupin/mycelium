# T220 schema-migration parity

Date: 2026-12-16

## Result

PostgreSQL, MySQL, and SQLite now share three migration paths:

- `ALTER TABLE ... RENAME TO` and `ALTER TABLE ... RENAME [COLUMN] old TO new`
  work on all three dialects and persist in `<database>.schema.json`.
- `DROP INDEX [IF EXISTS] [ON table]` removes a declared index. The implicit
  `<table>_pkey` index is refused with `2BP01`.
- `ALTER TABLE ... DROP [COLUMN] [IF EXISTS]` removes a payload column from
  the catalog and from every stored row in one bounded write batch.

`DROP COLUMN` fails closed when the column is the primary key, the vector
column, referenced by an index or foreign key, or referenced by a view or
trigger. The dependency check tokenizes SQL instead of matching substrings.

## Evidence

```bash
python -m pytest -q tests/test_sql_migration.py
python -m experiments.sql_corpus
python -m experiments.sql_corpus --dialect mysql
python -m experiments.sql_corpus --dialect sqlite
```

- `tests/test_sql_migration.py`: 13 passed.
- PostgreSQL corpus: 84/84.
- MySQL corpus: 22/22.
- SQLite corpus: 51/51, 151 steps.

> **Update 2026-12-16:** T221 expands the MySQL corpus, and T230 later brings the
> current counts to PostgreSQL 87/87, MySQL 85/85, and SQLite 55/55. The numbers
> above are the T220 evidence snapshot.

## Limits

- `DROP COLUMN` rewrites payloads through `put`, so a very large table costs
  one full scan and one bounded write batch. It is not a metadata-only
  operation.
- SQLite accepts `DROP COLUMN IF EXISTS`; the other dialects also accept it
  through the shared grammar. The behavior is the same on all three.
- `DROP INDEX` does not support `CASCADE`. Dependent views and triggers must
  be dropped first.
