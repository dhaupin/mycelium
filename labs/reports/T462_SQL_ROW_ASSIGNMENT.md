# T462-SQL-KGDAX: multiple-column assignment

`UPDATE t SET (a, b) = ...` is the last row-value shape that still answered
`42601 expected an identifier, found (`. PostgreSQL fills several columns from
one row-valued source; MySQL and SQLite do not have the form.

## What changed

- `Dialect.row_assignment` (default `False`, `POSTGRES` `True`) is the dialect
  decision, alongside `row_subquery`.
- `parser._parse_row_assignment()` parses `(a, b) = <expression>` and rewrites
  it into one `RowField(source, index, width, column)` per column, so
  `UpdateStatement.assignments` keeps its `(name, expression)` shape and the
  whole assignment path is unchanged: primary-key renames, vector coercion,
  `NOT NULL`, duplicate-target detection, and `RETURNING`.
- `INSERT ... ON CONFLICT ... DO UPDATE SET (a, b) = ...` takes the same shape.
- `executor._eval` evaluates `RowField`: a non-row source is `42601` (`source
  for a multiple-column UPDATE item must be a sub-SELECT or ROW() expression`)
  and a width mismatch is `42601` (`number of columns does not match number of
  values`).

The point-update fast path declines a `RowField` operand, so a row assignment
runs on the general path and behaves exactly like the equivalent list of plain
assignments.

## Evidence

`tests/test_sql_row_assignment.py` (27 tests) covers:

- the three source shapes: multi-column subquery, `ROW(...)`, bare `(1, 2)`;
- `RETURNING`, a correlated subquery, mixed plain plus row assignment,
  primary-key rename, duplicate-key `23505`, vector column, `NULL` fields,
  `NOT NULL` `23502`, and a reopen after flush;
- refusals: scalar source, one-column subquery, one- and three-column width
  mismatch, duplicate target `42701`, unknown target, `DEFAULT` inside a row;
- MySQL and SQLite `42601` for the shape with the plain assignment still
  working, and the same output as a pair of plain updates.

Corpora: new `postgres-row-assignment` (8 steps) → PostgreSQL 119/119; new
`mysql-row-assignment` → 105/105; new `sqlite-row-assignment` → 67/67 (197
steps). Shared conformance stays 15/15.

Nothing is stored differently: a row assignment writes the same fields a plain
assignment writes, so no snapshot, WAL, payload-index, schema, or `MYCS3`/`MYCS4`
byte changed.

## Divergences

- A one-column subquery source, `SET (a, b) = (SELECT 1)`, is `42601` with the
  "must be a sub-SELECT or ROW() expression" text where PostgreSQL says
  `subquery has too few columns`; the subquery cannot see the expected width.
- `DEFAULT` inside a row source is `42601` (`DEFAULT is not allowed in this
  context`). PostgreSQL accepts `ROW(1, DEFAULT)`.
- The source expression is evaluated once per assigned column, so a two-column
  subquery runs twice. It is a read, so the answer cannot differ; a future pass
  could memoise the row per statement row.

## Repro

```bash
python -m pytest -q tests/test_sql_row_assignment.py
python -m experiments.sql_corpus
python -m experiments.sql_corpus --dialect mysql
python -m experiments.sql_corpus --dialect sqlite
```
