# T334-SQL-W4BJG: non-numeric `sum`/`avg` name the type in PostgreSQL

## What was wrong

`SELECT sum(title) FROM documents` on a text column answered `'alphabeta'` under
the PostgreSQL dialect, because `_fast_group_aggregate` accumulates a sum as
`current + number` and Python adds two strings by concatenating them. The row
path's `avg(title)` raised `SQLError(..., "22023")` carrying a Python message,
`could not convert string to float: 'alpha'`, which is not a PostgreSQL answer
either.

## The fix

- `Engine._refuses_non_numeric_aggregate()` names the dialects that have no
  `sum(text)`: PostgreSQL. MySQL and SQLite coerce text to a number and keep
  their results.
- `_fast_group_aggregate` now declines a `sum`/`avg` spec whose argument's
  declared type is not numeric, so the statement falls through to the row path
  instead of reducing strings.
- `_aggregate` and the window-aggregate path call
  `_require_numeric_aggregate()` before reducing, which raises
  `42883 function sum(text) does not exist` (and `avg(text)`, `sum(boolean)`,
  `sum(bytea)`).

`count`, `min`, and `max` over text are unchanged: all three are valid in
PostgreSQL.

## Evidence

`tests/test_sql_dialects.py::test_postgres_rejects_sum_and_avg_of_text` covers
the ungrouped, grouped, and `OVER ()` forms, and keeps a MySQL and a SQLite
control for the same query. SQL-related suites: 1,858 passed, 8 skipped.
