# T483-SQL-26F4A: JSON record functions and array `json_object`

## What was deferred

T481 closed the JSON constructor and aggregate half of the SQLite/PostgreSQL
JSON surface and left two items open on purpose:

1. `json_to_record`/`json_to_recordset` need a *column definition* clause in the
   FROM item, which the alias parser did not accept.
2. PostgreSQL `json_object` takes its pairs as arrays; the engine only had the
   variadic MySQL/SQLite form.

Both are common in real PostgreSQL clients, so they are now implemented.

## Grammar

`mycelium_ext/adapters/sql/parser.py`

- `FunctionColumn` is one `name type` pair. `TableFunctionRef` and `RowsFromRef`
  carry `definitions`, so `AS x(a int, b text)` reaches the executor.
- `parse_table_function_alias` distinguishes a plain column alias list
  (`AS x(a, b)`) from a typed definition list (`AS x(a int, b text)`) by peeking
  past the first identifier. Both return `(alias, columns, definitions)`.
- `parse_alias_column_list` is the one decision point for an alias list: a
  plain name list names columns, a typed list defines them. A `ROWS FROM` entry
  carries its own list (`ROWS FROM (json_to_recordset(...) AS (n int))`), so it
  uses the same helper.
- `parse_function_column` reuses the existing `parse_type_name` and then
  consumes `[]` suffixes, so `text[]`, `int[]`, and `numeric(10,2)` all work.
- `parse_type_name` now also consumes `character varying`, `bit varying`, and
  `timestamp`/`time [with|without] time zone` after any precision modifier.
  That is the standard spelling PostgreSQL clients emit, and it is also what
  `CREATE TABLE` needed; `time with time zone` and `timestamp with time zone`
  join the text storage family in `base.py`.

`WITH ORDINALITY` keeps PostgreSQL's order: it comes before the alias, so
`json_to_recordset(...) WITH ORDINALITY AS x(a int)` yields `a` then
`ordinality`.

## Execution

`mycelium_ext/adapters/sql/executor.py`

- `JSON_RECORD_SRFS` names the four functions. `_json_record_rows` builds rows
  from JSON objects: a missing key and a JSON `null` are SQL `NULL`, keys
  outside the list are ignored, and `json_to_record` answers exactly one row.
- Each declared type maps to a converter through `_record_type_spec`: integer
  types with range checks, float types, text types, `boolean`, `json`/`jsonb`,
  temporal types as text, `uuid`, and `T[]` arrays. A JSON string converts
  through the target type, so `"7"` fits `int`.
- `_table_function_source_columns` names the output columns from the definition
  list, so `SELECT *`, `x.a`, joins, `WHERE`, and `ORDER BY` all work. The
  function is evaluated per outer row when it appears after `LATERAL`, so
  `CROSS JOIN LATERAL json_to_recordset(json_build_array(...))` reads left-row
  columns.
- `_postgres_json_object` implements both array forms. `Dialect.json_object_form`
  is `array` on PostgreSQL and `variadic` elsewhere, so the executor reads a
  field instead of naming a dialect.
- A record function called in a projection raises `42601` (a column definition
  list is required) rather than `42883`, matching PostgreSQL.

`mycelium_ext/adapters/sql/dialect.py` allowlists `json_object`, `json_object`
arrays, and the four record functions on PostgreSQL only.

## Measured behavior

The rules were checked against PostgreSQL semantics; the table records what this
engine answers.

| Form | Result |
| --- | --- |
| `json_to_recordset('[{"a":1},{"a":2}]') AS t(a int)` | `1`, `2` |
| `json_to_recordset('[{"a":1},{"b":2}]') AS t(a int, b text)` | `(1,NULL)`, `(NULL,'2')` |
| `json_to_record('{"n":"7","f":"yes"}') AS t(n int, f boolean)` | `7`, `true` |
| `json_to_record('{"gone":null}') AS t(gone text, missing int)` | `NULL`, `NULL` |
| `json_to_recordset('[{"a":[1,"2"]}]') AS t(a int[])` | `[1, 2]` |
| `json_to_recordset('[{"a":{"b":1}}]') AS t(a text)` | `{"b":1}` |
| `json_to_recordset('[{"n":true}]') AS t(n int)` | `22P02` |
| `json_to_recordset('[{"n":1.5}]') AS t(n int)` | `22P02` |
| `json_to_recordset('[{"n":70000}]') AS t(n smallint)` | `22003` |
| `json_to_recordset('[{"n":1}]') AS t(n nosuchtype)` | `42704` |
| `json_to_recordset('[{"n":1}]') AS t(n int, n text)` | `42701` |
| `json_to_recordset('[{"n":1}]')` | `42601` |
| `ROWS FROM (json_to_recordset('[{"n":1},{"n":2}]') AS (n int), generate_series(1,2))` | `(1,1)`, `(2,2)` |
| `json_to_recordset($1) AS t(n int)` with a bound document | rows of the bound document |
| `json_to_record('[]') AS t(n int)` | `22023` |
| `json_to_recordset('{"n":1}') AS t(n int)` | `22023` |
| `json_to_recordset('[1]') AS t(n int)` | `22023` |
| `json_object(ARRAY['a','1','b','2'])` | `{"a":"1","b":"2"}` |
| `json_object(ARRAY['a','b'], ARRAY['1','2'])` | `{"a":"1","b":"2"}` |
| `json_object(ARRAY['a','1','a','2'])` | `{"a":"2"}` |
| `json_object(ARRAY['a',NULL])` | `{"a":null}` |
| `json_object(ARRAY['a','1','b'])` | `22023` (odd element count) |
| `json_object(ARRAY['a','b'], ARRAY['1'])` | `22023` (mismatched lengths) |
| `json_object(ARRAY[NULL,'1'])` | `22004` |
| `json_object('a','1')` | `42883` (no scalar form on PostgreSQL) |
| `json_object(NULL)` | `NULL` |

Deliberate leniency: a value in the array form renders as a JSON string whatever
its SQL type, because PostgreSQL's signature is `text[]`; `json_object(ARRAY['a',
true])` answers `{"a":"true"}` where PostgreSQL would reject the array type.

## Gates

- `tests/test_sql_json_record.py` (new, 35 cases): typed reads, missing keys,
  conversions, ordinality, joins, `LATERAL`, a `ROWS FROM` definition list, a
  bound parameter, the refusals above, the array `json_object` forms, and the
  MySQL/SQLite variadic controls.
- `tests/test_sql_function_coverage.py`: `json_object`/`jsonb_object` join
  `ROW_ARGUMENT` because a scalar call is genuinely absent on PostgreSQL; the
  record functions answer `42601` from a projection, so they need no entry.
- `tests/test_sql_dialect_census.py`: the executor dialect-site count stays at
  33 because the array form is a `Dialect` field, not a new branch.
- Corpora: PostgreSQL 127/127 (new: `postgres-json-to-recordset`,
  `postgres-json-to-record`, `postgres-json-object-arrays`,
  `postgres-json-record-refusals`), MySQL 107/107, SQLite 70/70; shared
  conformance 15/15.
- `sql/corpus/postgres/unsupported.json` records `json-populate-record` as a
  `later` item: `json_to_record[set]` read into a column definition list, while
  `json_populate_record[set]` would need a named composite or table type as its
  target. The manifest is now 11 later / 11 never.
- `python scripts/check_docs.py`: 512 files, 0 link, anchor, release, corpus, or
  site-claim drift.
- Full Python suite: see the pull request.

## Left open

- `json_to_recordset` with `WITH ORDINALITY` after the alias is a syntax error,
  as it is in PostgreSQL's grammar.
- The record functions are PostgreSQL only; MySQL and SQLite reject them.
- `json_populate_record`/`json_populate_recordset` are not implemented and are
  recorded in the unsupported manifest.
- `json_object` does not infer array element types, so every value renders as a
  JSON string.
