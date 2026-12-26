# T422-SQL (SL9b): row values, and the gate that D1 promised

## What shipped

`ROW(a, b)` and `(a, b)` parse to a `RowExpr`, evaluate to a `RowValue`, and
compare lexicographically through the single `_compare3` funnel, so every
comparison path (`=`, `<>`, `<`, `<=`, `>`, `>=`, `IN`, `BETWEEN` operands,
`ORDER BY`, `DISTINCT`) gained rows at once. Field access reads `f1`, `f2`, ...
from an anonymous row. `::text` renders PostgreSQL record text, `(1,a)`.

## D1 was the interesting part

The PRD's decision D1 says a row is never a column type. Writing the tests first
made that concrete: the gate is not "the type system refuses it", it is "every
route that reaches storage refuses it". Three routes let a row through before
the fix, and each was silent:

1. **Payload columns.** `UPDATE documents SET t = ROW(1,2)` stored the record
   text `(1,2)` in the payload. Payload values are untyped, so nothing coerced
   them. A guard at the three payload-assembly points now raises `42804`.
2. **The primary key.** `INSERT INTO pairs VALUES (ROW(1,2), ...)` stored the
   key `"(1,2)"`. Keys are not coerced either. `_storage_key` now refuses a row
   on every route, read or write.
3. **Integer columns.** `UPDATE pairs SET a = ROW(1,2)` produced `22P02`
   "invalid integer value" because assignment coercion calls `coerce_value`,
   not `cast_value`. Both now reject with `42804`, which is the error a user can
   act on.

That third finding is the argument for the gate in the PRD: an engine that
silently stringifies a row is worse than one that has no row support, because
the damage is already in the snapshot by the time anyone notices.

## Two representation choices

- `RowValue` is not a tuple or a list. Arrays are lists in this engine, so a
  sequence-shaped row would be quietly accepted by `ARRAY_LENGTH`, `unnest`,
  and `ARRAY_AGG`. `ARRAY[ROW(1,2)]` is refused with `42804` instead.
- `RowValue` is a `str` subclass holding the record text, the same trick
  `Temporal` uses. The engine has no record type, so a row that reaches the
  output boundary has to leave as something; PostgreSQL's own text output for a
  record is `(1,a)`, so `SELECT ROW(1,'a')` and the HTTP API agree with
  PostgreSQL without a second output conversion layer.

Storage coercion rejects rows even for `text` columns; only an explicit
`::text` cast renders the text. That split is deliberate: an explicit cast is
the user asking for text, and a column assignment is not.

## What stayed out

`ROW_TO_JSON`, `json_build_object`, and `json_agg` are SL9c. Bare `(d).col`
stays invalid, as recorded in the PRD: without a row type it is
indistinguishable from a parenthesised nesting, and paren-wrapped joins depend
on that parse.

## Gates

PostgreSQL corpus 98 -> 99 (`postgres-row-values`). MySQL 97, SQLite 60, shared
conformance 15/15. `tests/test_sql_row_values.py` adds 11 tests, including six
storage statements that must all fail with `42804` and leave the row count
unchanged.
