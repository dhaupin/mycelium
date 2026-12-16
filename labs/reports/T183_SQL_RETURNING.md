# T183 - PostgreSQL `RETURNING`

Status: done
Date: 2026-12-12
Branch: `hypha/sql-returning`
Base: `a886d01` (`staging` and `main`)

## Scope

T183 adds `RETURNING` to the single-table write slice:

- `INSERT ... RETURNING ...`
- `UPDATE ... RETURNING ...`
- `DELETE ... RETURNING ...`

The returned rows are the inserted, updated, or deleted rows. The command tag is
unchanged: `INSERT 0 N`, `UPDATE N`, or `DELETE N`. An empty match keeps the
projected columns and returns no rows, which is what a driver needs to build a
description before `fetchall()`.

Supported projections:

- `*` and `table.*`
- column references, including qualified names
- expressions and function calls
- aliases with `AS`

## Semantics

- `INSERT` builds and validates every input row before the first `db.put`.
  Duplicate keys within the statement and against the store fail first, so a
  duplicate does not leave an earlier row behind.
- `UPDATE` builds every replacement row first, then projects `RETURNING`, then
  writes. The returned payload and vector are the post-update values.
- `DELETE` projects the matched rows before deleting them. The tag uses the
  actual delete count.
- Returning expressions are validated before writes. An unknown returning
  column raises SQLSTATE `42703` and leaves the store unchanged.
- pgwire `Describe` returns the returning columns. The HTTP `/v1/query` response
  carries the same columns, rows, and tag.

## Evidence

```bash
python -m experiments.sql_corpus
# postgres corpus: 75/75 passed, 0 failed

python -m pytest -q
# 1037 passed, 22 warnings

python scripts/check_docs.py
# checked 179 markdown files; local links: 0 missing; release-version drift: 0

python scripts/check_release.py
# release versions agree: 0.3.0
```

Coverage:

- `tests/test_sql_engine.py` covers insert/update/delete returning, qualified
  star, expressions and aliases, empty results, and validation before writes.
- `tests/test_pgwire_pg8000.py` reads `RETURNING` rows and `cursor.description`
  through a real `pg8000` connection.
- `tests/test_http_api.py` checks the JSON columns and rows from `/v1/query`.
- Corpus cases: `insert-returning`, `update-returning`, `delete-returning`,
  `returning-empty`, and `error-returning-unknown-column`.

## Limits

Still open:

- `RETURNING` on DDL, which the engine does not support
- `OLD`/`NEW` row references and transition tables
- `RETURNING` inside recursive CTEs or writable CTE bodies
- statement-level rollback after a `db.put` failure partway through a multi-row
  write; returning validation and duplicate checks happen before writes, but
  the WAL append itself is not wrapped in a statement transaction

> **Update 2026-12-16:** T197 and T230 later add `ON CONFLICT`/upserts and
> `INSERT ... SELECT` across the three dialects. C7 dialect adapters landed in
> T184/T186/T187; the 24-hour soak gate is T228 (in progress).
