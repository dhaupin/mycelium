# SQ9 - SQLite triggers

> **Update 2026-12-16:** SQ22 later adds `PRAGMA recursive_triggers`, and T230
> adds shared SQL features; source paths moved to `mycelium_ext/adapters/sql/`.
> Current SQLite corpus: 55/55 (161 steps), 0 planned, 21 implemented, 5
> unsupported. The self-recursion limit below is the SQ9 snapshot.

Status: done.

## What changed

- `CREATE TRIGGER [IF NOT EXISTS] name [BEFORE|AFTER]
  {INSERT|UPDATE|DELETE} ON table [FOR EACH ROW] [WHEN expression] BEGIN
  <one statement>; END` is parsed by the shared parser and accepted by the
  SQLite adapter only.
- `DROP TRIGGER [IF EXISTS] name` removes a trigger.
- Trigger bodies are one `INSERT`, `UPDATE`, `DELETE`, or `SELECT`. Multi-
  statement bodies, `INSTEAD OF`, and `UPDATE OF` are rejected.
- `WHEN` predicates and `NEW`/`OLD` qualified columns resolve through the
  existing expression evaluator.
- Triggers fire for each affected row. `BEFORE` triggers run before the row is
  written or deleted; `AFTER` triggers run after.
- A trigger does not recursively invoke itself. Other triggers can still run,
  with a depth limit as a backstop.
- Definitions persist in `<database>.schema.json` and appear in
  `sqlite_master`/`sqlite_schema` as `type = 'trigger'`.
- `CREATE TEMP TRIGGER` stays in memory and is not persisted.
- `DROP TABLE` removes that table's triggers.
- D1 `/execute` accepts trigger DDL as a single statement and rejects it in a
  batch.

## Evidence

```bash
python -m pytest -q tests/test_sqlite_triggers.py
# 8 passed

python -m experiments.sqlite_corpus
# sqlite SQ0: 46 cases, 115 steps, 2 planned, 9 implemented, 5 unsupported
```

Covered cases:

- `AFTER UPDATE` with `WHEN` and an audit-column update;
- `AFTER INSERT` and `BEFORE DELETE` bodies;
- trigger persistence across close/reopen;
- `sqlite_master` trigger rows;
- duplicate names, missing tables, missing `DROP TRIGGER`, and
  `IF NOT EXISTS`/`IF EXISTS`;
- PostgreSQL rejection and single-statement enforcement;
- self-recursion suppression;
- D1 create/query and batch DDL rejection.

## Scope

Triggers are row-level statements over the shared engine. This does not add
`INSTEAD OF` triggers, `UPDATE OF`, `RAISE()`, multiple body statements,
statement-level triggers, or SQLite file-format support. Trigger bodies write
through the same primary-collection rule as normal SQL writes.
