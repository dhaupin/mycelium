# T481-SQL-JK19X: JSON constructor and aggregate functions

## What was missing

The SL10 probe on SQLite 3.46.1 and PostgreSQL found four gaps in the JSON
surface:

1. `to_json`/`to_jsonb` did not exist, so a scalar, a `ROW(...)`, an array, or a
   whole-table row could not be rendered as JSON text without a constructor.
2. SQLite `json_group_array`/`json_group_object` did not exist, so a JSON array
   or object could not be aggregated per group.
3. `ROWS FROM (f(...), g(...))` rejected two functions of one name even when the
   alias column list renamed the columns, which PostgreSQL allows.
4. `SELECT * FROM ROWS FROM (...)` without an alias list still has to reject a
   duplicate column name; that stays a `42702`.

## Changes

`mycelium_ext/adapters/sql/executor.py`

- `to_json`/`to_jsonb` render one value as JSON text: a scalar, `NULL` as JSON
  `null`, an array, a `ROW(...)` value, a column, or a table alias. A wrong
  argument count raises `42883`.
- `json_group_array` collects values into an array, keeps `NULL` elements, and
  answers an empty array for an empty group. It accepts `DISTINCT`, `FILTER`,
  aggregate `ORDER BY`, `GROUP BY`, and window frames.
- `json_group_object` pairs keys with values, renders a `NULL` key as the empty
  string, and answers an empty object for an empty group. `DISTINCT` keys the
  whole pair. It is not a window function here and answers `0A000` there.
- `_rows_from_source_columns` and the materialized `ROWS FROM` path apply the
  alias column list before the duplicate-name check, so a renamed list is legal
  and an unaliased duplicate still raises `42702`.

`mycelium_ext/adapters/sql/parser.py` accepts aggregate `ORDER BY` inside
`json_group_array`/`json_group_object`.

`mycelium_ext/adapters/sql/dialect.py` adds `to_json`/`to_jsonb` to PostgreSQL
and the two group aggregates to SQLite only. MySQL and SQLite answer `42883`
for `to_json`, and PostgreSQL and MySQL answer `42883` for the group
aggregates.

## Measured behavior

The expected answers were measured on SQLite 3.46.1, except the object key
repeat rule. SQLite's text output repeats a repeated key; this engine returns a
JSON value, so a repeated key keeps the last value. That is documented in
`docs/SQL_FUNCTIONS.md`.

| Form | Result |
| --- | --- |
| `to_json(1)` / `to_json('a')` / `to_json(NULL)` | `1` / `"a"` / `null` |
| `to_json(ROW(1, 'a'))` | `{"f1":1,"f2":"a"}` |
| `to_json(ARRAY[1,2])` | `[1,2]` |
| `to_json(t)` on a table alias | object with every column, primary key first |
| `json_group_array(x)` over `(1, NULL, 2)` | `[1, null, 2]` |
| `json_group_array(x)` over an empty group | `[]` |
| `json_group_object(k, v)` with a `NULL` key | `{"": ...}` |
| `json_group_object(k, v)` over an empty group | `{}` |
| `json_group_object('a',1), ('a',2)` | `{"a": 2}` |

## Gates

- `tests/test_sql_to_json.py` (new), `tests/test_sqlite_json_group.py` (new),
  `tests/test_sql_table_functions.py`, `tests/test_sql_docs.py`,
  `tests/test_sql_function_coverage.py`.
- Corpora: PostgreSQL 123/123, MySQL 107/107, SQLite 70/70; shared conformance
  15/15. New cases: `postgres-to-json`, `postgres-rows-from-duplicate-alias`,
  `sqlite-json-group`.
- `python scripts/check_docs.py`: 509 files, 0 link, anchor, release, corpus,
  or site-claim drift.

## Search-perf baseline re-anchor

`scale-gate` failed on `staging` before this branch. T479 re-pinned
`labs/data/search_perf_baseline_20k.json` on its branch commit `814eabfc`; the
PR was squash-merged as `7ea02a81`, so the recorded commit was no longer an
ancestor of `staging` and the gate refused the baseline.

The fingerprinted source (`source.sha256 61735a5b...`) is identical at
`814eabfc`, `7ea02a81`, and `7d8cbdcc`, so the measurement applies to the same
tree. The receipt now records `git_commit` `7ea02a81` (and `code_version`
`0.5.1+7ea02a81`), the mainline commit that carries that tree. Re-checked with
a fresh 20k candidate built the way CI builds it (`MYCELIUM_NATIVE=off`,
`--matrix quick`, pinned plan): every check passed, exit 0.

## Left open

- `json_to_record`/`json_to_recordset` typed column lists are still unsupported;
  they need a column-definition clause in the FROM item.
- PostgreSQL `json_object('k', 'v')` (two-argument) and the variadic
  `json_object('k','v','k2','v2')` are not implemented; PostgreSQL rejects the
  one-argument form this engine accepts for SQLite.
