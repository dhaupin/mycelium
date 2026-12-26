# T423-SQL (SL9c): row JSON, and the two bugs it uncovered

## What shipped

`ROW_TO_JSON` renders a row as an object. An anonymous row uses `f1`, `f2`,
..., and a table alias uses the column names in declared order:

```sql
SELECT ROW_TO_JSON(ROW(1, 'a'));         -- {"f1":1,"f2":"a"}
SELECT ROW_TO_JSON(d) FROM documents d;  -- {"id":"p1", ...}
SELECT d FROM documents d;               -- (p1,...) record text
```

`json_build_object`/`jsonb_build_object` and `json_build_array`/
`jsonb_build_array` build JSON, and `json_agg`/`jsonb_agg` collect values into
an array. `json_agg` keeps `NULL` as JSON `null` (unlike `string_agg`),
supports `DISTINCT`, aggregate `ORDER BY`, `GROUP BY`, and window frames, and
composes with `ROW_TO_JSON` for the idiomatic whole-table export:

```sql
SELECT json_agg(ROW_TO_JSON(d)) FROM documents d;
```

## D3 was harder than it read

The PRD said a table alias used as a value is a row. That one sentence hid a
row-narrowing problem: the planner loads only the columns an expression
mentions, so `SELECT d FROM documents d` loaded a column literally named `d`,
and `ROW_TO_JSON(d)` found nothing to render. Three changes fixed it:

- a bare name that matches a source alias disables column narrowing, because
  the whole row is the value;
- the projection compiles an alias reference into a row of the source's columns
  in declared order, rather than relying on dictionary insertion order (which
  put payload columns before the key);
- the executor keeps the alias column order for the duration of a select, so
  aggregates and `WHERE` see the same row as the projection.

The order matters for output: PostgreSQL emits object keys in table order, and
`{"id":...,"a":...,"t":...}` is the shape a client decoding `ROW_TO_JSON` relies
on.

## Two pre-existing bugs

1. **`UnboundLocalError` in window aggregates.** `array_agg(a) OVER ()` raised
   `UnboundLocalError` rather than returning the frame, because the window path
   assigned `value` only for the aggregates it knew. `json_agg` needed the same
   branch, so both are fixed together and covered by tests.
2. **Nested JSON was double-encoded.** JSON in this engine is text, so
   `json_build_object('nest', json_build_array(1))` quoted the inner text
   instead of nesting it. Built JSON is now a `JsonRaw` string (the `Temporal`
   pattern again) that the serializer emits verbatim.

## Dialect and errors

The new functions are PostgreSQL only: MySQL and SQLite answer `42883`, and the
aggregate dispatch checks the dialect before it treats a name as an aggregate,
because the aggregate branch runs before the function allowlist. Odd argument
counts raise `22023`; a `NULL` object key raises `22004`, matching PostgreSQL.

## Gates

PostgreSQL corpus 99 -> 100 (`postgres-row-json`), MySQL 97, SQLite 60, shared
conformance 15/15. `tests/test_sql_row_values.py` is 21 tests, including the
dialect refusals and the window regressions.
