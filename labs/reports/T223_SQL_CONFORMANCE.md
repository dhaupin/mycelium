# T223 SQL conformance and unsupported manifests

Date: 2026-12-16

## Result

Each implemented SQL dialect has an explicit `unsupported.json` manifest.
Update 2026-12-16: after T230 the manifests are:

- `sql/corpus/postgres/unsupported.json`: 15 features, 10 never and 5 later.
- `sql/corpus/mysql/unsupported.json`: 15 features, 14 never and 1 later.
- `sql/corpus/sqlite/unsupported.json`: 5 features, all never.

`experiments/sql_conformance.py` validates those manifests and runs 15 shared
cases against the same fixture on PostgreSQL, MySQL, and SQLite. The shared
cases cover projection, `AND`/`IN`/`BETWEEN`/`IS NULL`/`LIKE` filters,
`DISTINCT`, aggregates, joins, CTEs, vector order, windows, `CASE`, scalar
functions, and `count(*)`.

The script also records scan and vector `EXPLAIN` snapshots. All three dialects
agree on `strategy=scan`, `strategy=vector_search`, `table=documents`, `k=2`,
and `metric=l2`. PostgreSQL and SQLite push the scan predicate; MySQL records
`where_not_pushable` because its case-insensitive text collation cannot use the
byte-ordered payload index.

## Evidence

```bash
python -m experiments.sql_conformance
python -m experiments.sql_conformance --write
python -m pytest -q tests/test_sql_conformance.py
```

- Shared cases: PostgreSQL 15/15, MySQL 15/15, SQLite 15/15.
- Tests: 4 passed.
- Receipt: `labs/data/sql_conformance.json`.

## Limits

- The shared cases intentionally exclude dialect-only features such as
  `ILIKE`, `DISTINCT ON`, `ON CONFLICT`, `ON DUPLICATE KEY UPDATE`, and SQLite
  `PRAGMA`. Those stay covered by the per-dialect corpora.
- The manifests record non-goals; they do not promise a delivery date for
  `later` items.
- `EXPLAIN` snapshots compare the plan fields the three dialects share. The
  full plan object is stored in the receipt, not normalized across dialects.
