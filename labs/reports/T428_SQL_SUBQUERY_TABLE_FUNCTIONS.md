# T428-SQL (table functions in a derived table, and derived column lists)

Two gaps sat on the same seam: a subquery or CTE could not use a table function
in its `FROM`, and a derived table could not name its columns.

## Table functions in a subquery or CTE

`_source_columns` had no `TableFunctionRef` branch, so any subquery whose `FROM`
was a table function failed while the identical query at the top level worked:

```
SELECT (SELECT count(*) FROM generate_series(1, 3))   -- was 42601
WITH t AS (SELECT * FROM json_each('{"a": 1}')) SELECT ... FROM t   -- was 42601
```

The result shape cannot be computed from the arguments there, because a
subquery's arguments may reference outer rows. `TABLE_FUNCTION_SCHEMA` therefore
holds the column names and OIDs of every table function, and `_table_function_source_columns`
applies `WITH ORDINALITY`, the alias column list, and the arity check `42601`.
`generate_series` is the one function whose OID depends on its arguments
(float8 for a fractional step); the static entry is the integer shape, and the
evaluated path still overrides it.

## A derived table names its columns

`SubqueryRef` carries an optional column list, parsed by `_parse_alias_columns`.
`_rows_from_result` and `_source_columns` apply the names, and a mismatch is
`42P10` with PostgreSQL's wording:

```
SELECT * FROM (SELECT 1, 2) s(a, b)                     -- columns a, b
SELECT sum(n) FROM (SELECT * FROM generate_series(1, 3)) g(n)   -- 6
SELECT * FROM (SELECT 1) s(a, b)                        -- 42P10
```

The form is accepted in all three dialects. It was a parse error before, so it
cannot change the meaning of an existing query; that is the same reason implicit
cross joins are shared grammar.

## Gates

PostgreSQL corpus 104/104 (`postgres-derived-table-columns`);
`tests/test_sql_table_functions.py` is 34 tests. `sql/corpus/postgres/unsupported.json`
keeps its existing entries: this task closed a gap rather than adding one, so no
manifest entry was needed for either form.
