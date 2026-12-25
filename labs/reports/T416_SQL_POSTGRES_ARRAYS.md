# T416-SQL-NQ02W (SL8, first slice): PostgreSQL arrays and date scalars

## In this slice

| name | form |
| --- | --- |
| `POSITION(x IN y)` | grammar, lowered to the existing `strpos`; 1-based, 0 when absent |
| `ARRAY[...]` | expression grammar; the value is a Python list |
| `STRING_TO_ARRAY` | two and three arguments, the third being the NULL string |
| `ARRAY_LENGTH` | dimension 1 only, `42804` for a non-array |
| `ARRAY_TO_JSON` | identity over the list representation |
| `ARRAY_AGG` | aggregate with `DISTINCT`, `ORDER BY`, and `FILTER` |
| `TO_DATE` | inverse of the documented `TO_CHAR` subset |
| `AGE` | PostgreSQL interval text, `1 year 2 mons 14 days` |

## Decisions worth review

The lexer had no bracket punctuation, so `ARRAY[1, 2]` died with "unexpected
character '['". Adding `[` and `]` to `PUNCTUATION` is the whole grammar change;
the array is lowered to a function node rather than a new AST type, so no
consumer needed to learn about arrays.

`ARRAY_AGG` keeps NULL elements. Every other aggregate filters NULLs before it
accumulates, and reusing that path would have silently dropped them, so the
array branch runs before the filter. `ARRAY_AGG(NULL)` over two rows is
`[None, None]`, not `NULL`.

`POSITION` needed two fixes. The needle parsed with the full expression parser,
which consumed `IN` as an `IN (...)` predicate and then complained about the
haystack; it now parses as a primary expression. And because `POSITION` is
grammar rather than a function, the coverage test gained a third category,
`SYNTAX_ONLY`: those names must raise a syntax error on a plain call, and must
not be counted as absent functions.

`ARRAY_AGG(x ORDER BY ...)` needed the parser gate that admits `ORDER BY` inside
a call to include `array_agg`; the sort reuses `_sort_key` so NULLs order last
instead of raising a comparison error.

## Still absent, with the reason

| name | blocker |
| --- | --- |
| `interval '1 day'` | a typed literal plus date arithmetic operators (`ts + interval`), which is a parser and operator change |
| `ROW_TO_JSON` | needs a row value type; the engine has no composite value |
| `GENERATE_SERIES` | set-returning in `FROM`; needs the row-shape decision the PRD defers |

`'{1,2}'::text[]` array casts are also absent: the cast parser does not accept a
`[]` suffix yet, so arrays arrive through `ARRAY[...]` or `STRING_TO_ARRAY`.

## Gates

PostgreSQL corpus 94 -> 95 (`postgres-arrays-and-dates`, six steps). MySQL 97
and SQLite 60 unchanged. `tests/test_sql_postgres_arrays.py` adds 10 tests.
