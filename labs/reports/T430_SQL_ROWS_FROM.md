# T430-SQL (`ROWS FROM`)

`ROWS FROM (f(...), g(...))` is PostgreSQL's lockstep multi-function `FROM`
form: it is the same zip the target list does for two set-returning functions,
one level down.

## The change

`RowsFromRef` carries the function entries, an optional outer alias, an optional
column list, and `WITH ORDINALITY`. Three pieces:

- the parser reads each entry as a table function with an optional
  `AS (a, b)` column list, which is the only label form PostgreSQL accepts
  inside `ROWS FROM`;
- `_rows_from_function_rows` evaluates each function, keeps its own block of
  rows, and walks the longest, so a shorter function is padded with `NULL`;
- `_rows_from_source_columns` answers the shape before any row exists, reusing
  `TABLE_FUNCTION_SCHEMA` from T428.

`Dialect.rows_from` is `True` only for PostgreSQL, which keeps the parser's
dialect-check budget at 48 instead of gating on `dialect.name`.

## Behaviour

| query | result |
| --- | --- |
| `ROWS FROM (generate_series(1, 2), unnest(ARRAY[9, 8, 7]))` | `(1,9)`, `(2,8)`, `(NULL,7)` |
| `ROWS FROM (f(1,2) AS (a), g(1,3) AS (b))` | `(1,1)`, `(2,2)`, `(NULL,3)` |
| `ROWS FROM (generate_series(1,2)) WITH ORDINALITY AS t(n, i)` | columns `n`, `i` |
| `ROWS FROM (json_each(...) AS (k1,v1), json_each(...) AS (k2,v2))` | four columns |
| `ROWS FROM (generate_series(1,2), generate_series(1,3))` | `42702` |
| MySQL, SQLite | `42601` |

The duplicate-name case is the one place this is deliberately stricter than
PostgreSQL, which disambiguates the two columns by position. A row here is a
dict keyed by name, so the second value would silently replace the first; an
ambiguity error naming the fix (`AS (generate_series)`) is the honest answer.

## Gates

PostgreSQL corpus 105/105 (`postgres-rows-from`);
`tests/test_sql_table_functions.py` is 38 tests. Full suite green.
