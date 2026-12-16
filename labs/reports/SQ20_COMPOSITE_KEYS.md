# SQ20 - SQLite composite primary and foreign keys

> **Update 2026-12-16:** SQ21/SQ22 and T230 later add REPLACE actions, rename,
> recursive triggers, and shared SQL features. Current SQLite corpus: 55/55
> (161 steps), 0 planned, 21 implemented, 5 unsupported. The 1271-test count and
> limits below are the SQ20 snapshot; see `docs/SQL.md`.

Status: done. Tests: `tests/test_sqlite_composite_keys.py` (7 cases). Full
Python suite: 1271 passed. Docs: `docs/SQL.md`, ADR-62,
`labs/PRD_SQLITE.md`, `labs/PRD_SQLITE_PRAGMAS.md`.

## Problem

`PRIMARY KEY (a, b)` was rejected, and a foreign key could name only one
column. The next compatibility gap was a composite key that is a real storage
key, not a delimiter-joined string that can collide.

## Storage key

- `Table.key_columns` is the ordered primary key. `Table.primary_key()` returns
  it, or `(key,)` for existing single-key tables.
- A composite row is stored under `\x1e` plus a compact JSON array of typed
  components:
  - `["s", "text"]`
  - `["i", "123"]`
  - `["f", "1.5"]`
  - `["b", 1]`
  - `["x", "<base64>"]`
  - `["n"]`
- A single-column key keeps the old `str(value)` storage key byte-for-byte.
- Primary-key columns are rebuilt from the key on read; the stored payload
  omits them. `rowid` displays the first component.

The type tags keep `"1"` (text) distinct from `1` (integer), and JSON escaping
means a value containing `\x1f` cannot collide with a table prefix.

## Schema and migration

- `SCHEMA_VERSION = 3`; `_table_spec` writes `key_columns`.
- Version 1 and 2 schemas load with `key_columns = [key]`. Their storage keys
  do not move.
- A missing, duplicate, or non-column `key_columns` entry fails closed.
- Existing single-key tables are readable and writable after the version bump.
  The sidecar is upgraded to version 3 on the next schema write; no row or key
  rewrite is required.

## Semantics

- `PRIMARY KEY (a, b)` and `CONSTRAINT pk PRIMARY KEY (a, b)` parse.
- `FOREIGN KEY (a, b) REFERENCES parent(a, b)` parses and persists.
- DDL rejects a foreign key whose column count differs from the parent primary
  key, or whose parent columns do not name the parent primary key in order.
- `INSERT`, `UPDATE`, `DELETE`, `ON CONFLICT`, `INSERT OR REPLACE`,
  `RETURNING`, and `rowid` use the composite key.
- `NO ACTION`, `RESTRICT`, `CASCADE`, `SET NULL`, and `SET DEFAULT` apply on
  delete and update. `CASCADE` delete recurses through self-references.
- `DEFERRABLE INITIALLY DEFERRED` still checks at `COMMIT`.
- `PRAGMA table_info`/`table_xinfo` report the primary-key ordinal.
  `PRAGMA foreign_key_list` reports one row per key column with the matching
  `seq`. `PRAGMA foreign_key_check` reports orphan composite rows.
- `MATCH` remains parsed and ignored, matching SQLite.

## Known limits

- Self-referential `ON UPDATE` actions still fail closed.
- `INSERT OR REPLACE` parent-side delete actions were closed in SQ21; this
  report records the SQ20 limit.
- Attached databases do not participate in primary-database FK action plans,
  matching the SQ19 limit.
- `ON UPDATE CASCADE` does not change a child primary key when the foreign-key
  columns are part of that child primary key.

## Verification

```bash
.venv/bin/python -m pytest -q tests/test_sqlite_composite_keys.py
.venv/bin/python -m pytest -q tests/test_sqlite_foreign_keys.py \
  tests/test_sqlite_ddl.py tests/test_sqlite_attach.py \
  tests/test_sql_engine.py tests/test_sql_c4.py
.venv/bin/python -m pytest -q
```

The focused run passed 97 SQL tests, including all 7 composite cases. The
full run passed 1271 tests.
