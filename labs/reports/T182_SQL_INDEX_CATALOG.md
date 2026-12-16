# T182 - PostgreSQL index and constraint catalogs

Status: done
Date: 2026-12-12
Branch: `hypha/sql-index-catalog`
Base: `01073db` (`staging` and `main`)

## Scope

T182 exposes the implicit primary-key index that every Mycelium SQL table
already enforces. The rows are derived from the local `Catalog`; no new
metadata store or secondary index is added.

New compatibility views:

- `pg_catalog.pg_index`
- `pg_catalog.pg_constraint`
- `pg_catalog.pg_indexes`

Updated compatibility views:

- `pg_class` now lists the table and its index relation.
- `pg_attribute` now lists the index key attribute.
- `pg_tables.hasindexes` is true, and `pg_class.relhasindex` is true for tables.

The unqualified names (`pg_index`, `pg_constraint`, and `pg_indexes`) resolve to
the same views. `pg_catalog` remains read-only.

## OID and row contract

- Each table has a primary-key index named `<table>_pkey` on its key column.
- Index OIDs start at `20000` in table-name order.
- Constraint OIDs start at `21000` in table-name order.
- The index access method is btree, OID `403`.
- `pg_class` index rows use `relkind = 'i'`, `relam = 403`, and `relnatts = 1`.
- `pg_attribute` index rows use the key column name, type OID, `attnum = 1`,
  and `attnotnull = true`.
- `pg_index` reports one unique, primary, valid, ready, live index per table
  with `indnatts = indnkeyatts = 1` and `indkey = '1'`.
- `pg_constraint` reports one `contype = 'p'` row per table, linked to the table
  OID and index OID with `conkey = '1'`.
- `pg_indexes` reports the schema, table, index name, and a synthetic
  `CREATE UNIQUE INDEX ... USING btree (...)` definition.

The index is the primary-key index only. There are no secondary, expression,
partial, or non-btree indexes to report yet.

## Evidence

```bash
python -m experiments.sql_corpus
# postgres corpus: 71/71 passed, 0 failed

python -m pytest -q
# 1034 passed, 22 warnings

python scripts/check_docs.py
# checked 178 markdown files; local links: 0 missing; release-version drift: 0

python scripts/check_release.py
# release versions agree: 0.3.0
```

New coverage:

- `tests/test_sql_catalog.py` covers the three new views, the primary-key index
  row, the constraint row, the index relation in `pg_class`, the index key in
  `pg_attribute`, `pg_tables.hasindexes`, joins, unqualified names, and
  read-only rejection.
- `tests/test_pgwire_pg8000.py` reads `pg_class` and `pg_indexes` through a real
  `pg8000` connection.
- Four corpus cases: `catalog-pg-index`, `catalog-pg-constraint`,
  `catalog-pg-indexes`, and `catalog-index-join`.

## Limits

Still open at T182:

- secondary indexes, unique constraints beyond the key, foreign keys, checks,
  and exclusion constraints
- index expression, predicate, collation, and operator-class metadata;
  `indclass`/`indcollation`/`indoption` are placeholder `0` values
- persisted OIDs; index and constraint OIDs are deterministic for a given set
  of table names but shift when that set changes
- non-btree access methods and index storage metadata
- `conbin`, `conpfeqop`, `conppeqop`, and `conffeqop` are null

> **Update 2026-12-16:** T197 later adds `CREATE INDEX` and declared-index
> metadata in `pg_class`, and C7 dialect adapters landed in T184/T186/T187.
> T230 closes the shared SQL grammar gaps; the 24-hour soak gate is T228 (in
> progress). See `docs/SQL.md` for the current catalog surface.
