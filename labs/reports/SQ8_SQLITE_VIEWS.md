# SQ8 - SQLite views

Status: done.

> **Update 2026-12-16:** T230 later adds read-only views to PostgreSQL and
> MySQL; the SQLite-only scope and counts below are the SQ8 snapshot. See
> `docs/SQL.md` and `labs/TASKS.md`.

## What changed

- `CREATE VIEW [IF NOT EXISTS] name [(column, ...)] AS SELECT ...` and
  `DROP VIEW [IF EXISTS] name` are parsed by the shared parser and accepted by
  the SQLite adapter only.
- Views are read-only. `INSERT`, `UPDATE`, and `DELETE` still resolve only real
  tables, so a view cannot be a write target.
- A view may reference another view. A circular reference fails with
  `relation ... is circular` instead of recursing.
- Optional column lists rename the projected columns. A star projection with a
  column list is rejected because the output arity is not known at parse time.
- `sqlite_master` and `sqlite_schema` return `type = 'view'` rows with the
  original `CREATE VIEW` SQL.
- View definitions are stored in `<database>.schema.json` and reload on reopen.
  `CREATE TEMP VIEW` stays in memory and is not persisted.
- D1 `/execute` accepts view DDL as a single statement. A batch containing view
  DDL fails with `0A000`, like the other DDL statements.

## Evidence

```bash
python -m pytest -q tests/test_sqlite_views.py
# 7 passed

python -m experiments.sqlite_corpus
# sqlite SQ0: 46 cases, 115 steps, 3 planned, 8 implemented, 5 unsupported
```

Covered cases:

- create, query, and catalog a view;
- persist a view across close/reopen, then drop it;
- column aliases and nested views;
- `IF NOT EXISTS`, duplicate names, missing `DROP VIEW`, and table/view name
  collisions;
- circular views;
- PostgreSQL rejects `CREATE VIEW`;
- D1 create/query and batch DDL rejection.

## Scope

Views are query aliases over the shared engine. This does not add materialized
views, view indexes, writable views, or SQLite file-format support.
