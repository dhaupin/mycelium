# T181 - PostgreSQL `pg_catalog` compatibility views

> **Update 2026-12-16:** AC13 moved the SQL modules to
> `mycelium_ext/adapters/sql/`; the paths below are historical. T230 later
> closes the shared SQL grammar gaps, and the corpora now pass PostgreSQL
> 87/87, MySQL 85/85, and SQLite 55/55.

Status: done
Date: 2026-12-12
Branch: `hypha/sql-catalog`
Base: `11d41fc` (`staging` and `main`)

## Scope

T181 adds the first PostgreSQL catalog surface that clients inspect at
connection time. The views are derived from the local `Catalog`; no second
metadata store is introduced.

- `pg_catalog.pg_namespace`
- `pg_catalog.pg_class`
- `pg_catalog.pg_attribute`
- `pg_catalog.pg_type`
- `pg_catalog.pg_tables`

The unqualified names (`pg_class`, `pg_attribute`, and so on) resolve to the
same views. `pg_catalog` is a read-only relation namespace; a write still fails
with `42P01`.

## OID contract

- The public namespace is OID `2200`.
- Table OIDs start at `16384` and are assigned in table-name order.
- Column numbers start at `1` in catalog order.
- Type OIDs are the PostgreSQL OIDs already used on the wire: `bool` 16,
  `int8` 20, `int4` 23, `text` 25, `json` 114, and `float8` 701.
- `pg_attribute.atttypid` uses the same mapping as `ResultColumn.oid`.
- `pg_class.relowner` and `pg_namespace.nspowner` use owner OID `10`, and
  `pg_get_userbyid` returns `mycelium`.

The shared mapping lives in `mycelium/sql/types.py`; the executor and catalog
both import it instead of keeping duplicate constants.

## Helpers

- `pg_table_is_visible(oid)` returns true for a table OID in the local catalog.
- `pg_get_userbyid(oid)` returns `mycelium`.
- `format_type(oid, typmod)` returns the short type name.
- `has_table_privilege(...)` returns true for the local single-writer store.
- `current_schemas(...)` returns `["public"]`.

## Evidence

```bash
python -m experiments.sql_corpus
# postgres corpus: 67/67 passed, 0 failed

python -m pytest -q
# 1033 passed, 22 warnings

python scripts/check_docs.py
# checked 176 markdown files; local links: 0 missing; release-version drift: 0

python scripts/check_release.py
# release versions agree: 0.3.0
```

New coverage:

- `tests/test_sql_catalog.py` covers every view, stable OIDs, joins between
  catalog views, the helpers, unqualified names, `describe`, and read-only
  rejection.
- `tests/test_pgwire_pg8000.py` queries `pg_class` and `pg_attribute` through a
  real `pg8000` connection.
- Eight corpus cases: `catalog-pg-namespace`, `catalog-pg-class`,
  `catalog-pg-attribute`, `catalog-pg-type`, `catalog-join`,
  `catalog-functions`, `catalog-explain`, and `error-catalog-write`.

## Limits

This is a compatibility view, not the full PostgreSQL system catalog. At T181,
`pg_index`, `pg_constraint`, and index metadata were not exposed; T182 later
adds `pg_index`, `pg_constraint`, and `pg_indexes`. Still open:

- `pg_enum`, `pg_proc`, `pg_depend`, and the rest of the catalog
- default, identity, and generated-column metadata
- persisted OIDs; table OIDs are deterministic for a given catalog but shift
  when the set of table names changes
- parts of `pg_attribute`; `attnotnull` follows the inferred nullable flag,
  and there are no `attidentity`/`attgenerated` values

C7 dialect adapters later landed in T184/T186/T187, and T230 closed the shared
SQL grammar gaps. The 24-hour soak gate is T228 (in progress).
