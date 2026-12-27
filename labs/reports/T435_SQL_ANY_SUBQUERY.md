# T435: ANY/ALL over a subquery

## What shipped

`x op ANY (SELECT ...)`, `x op ALL (SELECT ...)`, and the `SOME` alias parse in
the PostgreSQL dialect and evaluate the way `IN (SELECT ...)` already did:

- `parser.py` parses a `SELECT`/`WITH` after `ANY (`/`ALL (` into
  `AnyAll(kind, SubqueryExpr(select))`, so the node shape matches the array form
  and no new expression type was needed. The parser budget is unchanged.
- `executor.py` factors the `IN (SELECT ...)` body into
  `_subquery_column(subquery, row, params, purpose)`: it runs the subquery with
  `outer_row=row` in the current CTE scope, checks for exactly one column, and
  returns the column values. `IN` and `ANY`/`ALL` share it, so both raise
  `42601 subquery has too many columns for <purpose>`.
- `_any_all3()` folds the values with the existing `_compare3()` three-valued
  logic, so the truth table is the array form's: `= ANY` is `NULL` when nothing
  matches but one element is `NULL`; `= ALL` is `NULL` only when every element
  matches or is `NULL`.

## One correctness change

The empty set now decides before the scalar's `NULL` is tested. Before T435,
`3 = ANY (ARRAY[]::int[])` was already `FALSE`, but `NULL = ANY (ARRAY[])` fell
through to the `left is None` branch and returned `NULL`. The standard fold has
no element to compare, so it never consults the scalar: `ANY` over an empty set
is `FALSE` and `ALL` is `TRUE`, which is also what `IN (empty)` already did in
`_in3()`. The subquery form inherits the same rule, and both directions are
pinned by tests.

## Cost

The subquery runs once per candidate row. An uncorrelated
`x = ANY (SELECT ...)` over `n` scanned rows therefore costs `n` subquery runs,
not one. The executor has no `InitPlan`/`SubPlan` cache, so this is a
correctness-and-shape slice, not a join rewrite: a large uncorrelated subquery
belongs in a `FROM`/`JOIN` clause. `docs/SQL.md` says so.

## Evidence

- `sql/corpus/postgres/corpus.json`: new `postgres-any-subquery` case (7 steps:
  the fold, a filtered `ANY`, an `ALL` that only the last row clears, the
  correlated form, an empty set including the `NULL` scalar, a projected
  quantified comparison, and the two-column `42601`). PostgreSQL corpus
  108/108.
- `sql/corpus/postgres/unsupported.json`: `array-any-subquery` is removed, so
  the PostgreSQL limits are now 4 `later` / 11 `never`; the shared conformance
  gate records that count (`tests/test_sql_conformance.py`).
- `tests/test_sql_postgres_arrays.py`: four tests replace
  `test_any_over_a_subquery_stays_out` — the fold, three-valued logic (including
  the empty set), correlation/composition in the select list and `WHERE`, and
  the one-column check for both `ANY` and `IN`.
- `docs/SQL.md` and `labs/PRD_SQL_ROW_VALUES.md` (SL9f) describe the form and the
  per-row cost.
