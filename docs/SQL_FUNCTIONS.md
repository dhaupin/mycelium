---
permalink: sql-functions
layout: default
title: "SQL functions"
description: "Complete scalar, aggregate, window, JSON, table, and set-returning function lists for the PostgreSQL, MySQL, and SQLite SQL dialects."
---

# SQL functions

This is the function list for the shared SQL engine. The `Dialect.functions` allowlists below are the authoritative sets: a call outside a dialect's list fails closed as an unknown function (`42883`). The shared engine implements the names; the [SQL grammar](/mycelium/sql-grammar) page covers the syntax around them.

## Function allowlists

- PostgreSQL: `abs`, `age`, `array`, `array_agg`, `array_length`, `array_to_json`, `btrim`, `ceil`, `ceiling`, `char_length`, `character_length`, `clock_timestamp`, `coalesce`, `concat`, `concat_ws`, `current_database`, `current_date`, `current_schema`, `current_schemas`, `current_setting`, `current_time`, `current_timestamp`, `date_part`, `date_trunc`, `decode`, `encode`, `extract`, `floor`, `format`, `format_type`, `gen_random_uuid`, `greatest`, `has_table_privilege`, `initcap`, `interval`, `json_agg`, `json_build_array`, `json_build_object`, `json_extract_path`, `json_extract_path_text`, `json_object`, `json_to_record`, `json_to_recordset`, `jsonb_agg`, `jsonb_array_length`, `jsonb_build_array`, `jsonb_build_object`, `jsonb_extract_path`, `jsonb_extract_path_text`, `jsonb_object`, `jsonb_to_record`, `jsonb_to_recordset`, `jsonb_typeof`, `jsonb_valid`, `least`, `left`, `length`, `localtime`, `localtimestamp`, `lower`, `lpad`, `ltrim`, `md5`, `mod`, `now`, `nullif`, `octet_length`, `pg_backend_pid`, `pg_get_userbyid`, `pg_is_in_recovery`, `pg_postmaster_start_time`, `pg_table_is_visible`, `pg_typeof`, `pg_version`, `pow`, `power`, `quote_ident`, `quote_literal`, `regexp_replace`, `repeat`, `replace`, `reverse`, `right`, `round`, `row_to_json`, `rpad`, `rtrim`, `set_config`, `sign`, `split_part`, `sqrt`, `string_agg`, `string_to_array`, `strpos`, `substr`, `substring`, `to_char`, `to_date`, `to_hex`, `to_json`, `to_jsonb`, `to_timestamp`, `translate`, `trim`, `upper`, `vector_distance`, `version`
- MySQL: `abs`, `adddate`, `ascii`, `bin`, `bit_length`, `ceil`, `ceiling`, `char`, `char_length`, `character_length`, `coalesce`, `concat`, `concat_ws`, `connection_id`, `conv`, `curdate`, `current_database`, `current_date`, `current_time`, `current_timestamp`, `current_user`, `curtime`, `database`, `date_add`, `date_format`, `date_sub`, `datediff`, `day`, `dayofmonth`, `dayofweek`, `dayofyear`, `elt`, `extract`, `field`, `find_in_set`, `floor`, `format`, `from_base64`, `from_unixtime`, `greatest`, `group_concat`, `hex`, `hour`, `if`, `ifnull`, `instr`, `isnull`, `json_array`, `json_array_length`, `json_extract`, `json_keys`, `json_length`, `json_object`, `json_remove`, `json_set`, `json_type`, `json_unquote`, `json_valid`, `last_day`, `least`, `left`, `length`, `locate`, `lower`, `lpad`, `ltrim`, `md5`, `minute`, `mod`, `month`, `now`, `nullif`, `octet_length`, `pow`, `power`, `printf`, `quote`, `regexp_replace`, `repeat`, `replace`, `reverse`, `right`, `round`, `rpad`, `rtrim`, `second`, `sha1`, `sha2`, `sign`, `space`, `sqrt`, `str_to_date`, `subdate`, `substr`, `substring`, `substring_index`, `sysdate`, `timestampdiff`, `to_base64`, `trim`, `truncate`, `unhex`, `unix_timestamp`, `upper`, `user`, `vector_distance`, `version`, `year`
- SQLite: `abs`, `ceil`, `ceiling`, `changes`, `char`, `coalesce`, `concat`, `concat_ws`, `current_date`, `current_time`, `current_timestamp`, `date`, `datetime`, `floor`, `format`, `group_concat`, `hex`, `ifnull`, `iif`, `instr`, `json_array`, `json_array_length`, `json_extract`, `json_group_array`, `json_group_object`, `json_object`, `json_quote`, `json_type`, `json_valid`, `julianday`, `last_insert_rowid`, `length`, `likely`, `lower`, `ltrim`, `mod`, `nullif`, `octet_length`, `pow`, `power`, `printf`, `quote`, `replace`, `round`, `rtrim`, `sign`, `sqlite_version`, `sqrt`, `strftime`, `substr`, `substring`, `time`, `trim`, `typeof`, `unhex`, `unicode`, `unixepoch`, `unlikely`, `upper`, `vector_distance`, `zeroblob`

## Aggregate functions

- Aggregates `count`, `sum`, `avg`, `min`, and `max`; `count(*)` is supported.
  `DISTINCT` is accepted inside an aggregate argument, for example
  `count(DISTINCT tenant)` and `avg(DISTINCT price)`. Aggregate queries cannot
  use vector ordering.
- MySQL and SQLite `group_concat(expr)`. MySQL accepts one or more
  expressions, `group_concat(expr, expr, ...)`, concatenating each row's
  non-null argument values with no separator between arguments, and
  `SEPARATOR 'text'` between rows. SQLite's second argument is the row
  separator, `group_concat(expr, 'text')`. PostgreSQL adds
  `string_agg(expr, 'text')`. All three skip null values, return null when no
  value remains, accept `DISTINCT`, and accept an aggregate-local `ORDER BY`
  with `ASC`/`DESC` and multiple keys, for example
  `string_agg(expr, 'text' ORDER BY expr DESC)` or
  `group_concat(expr ORDER BY expr DESC SEPARATOR 'text')`. PostgreSQL and
  SQLite also accept `NULLS FIRST`/`NULLS LAST` there; MySQL rejects it. The
  result is capped at 1,000,000 characters.
- PostgreSQL ordered-set aggregates: `percentile_cont(fraction)`,
  `percentile_disc(fraction)`, and `mode()` with `WITHIN GROUP (ORDER BY expr
  [ASC|DESC] [NULLS FIRST|NULLS LAST])`. `percentile_cont` interpolates and returns
  a float; `percentile_disc` returns an input value; `mode` returns the most frequent
  value (first in sort order on a tie). Null inputs are ignored; an empty group, null
  fraction, or all-null input answers null. A fraction outside `[0, 1]` raises `22003`;
  an array fraction like `percentile_cont(ARRAY[0.5, 0.9])` answers per element;
  `FILTER (WHERE ...)`, `GROUP BY`, `HAVING`, and `ORDER BY` aliases apply. Missing
  `WITHIN GROUP` raises `42883`, `WITHIN GROUP` on another aggregate `42809`, a column
  direct argument `42803`, `DISTINCT`/`OVER` `0A000`, and several ordering expressions
  `42883`. MySQL and SQLite answer `42601`.

## Scalar functions

- Scalar functions: `abs`, `ceil`/`ceiling`, `floor`, `round`, `sqrt`,
  `power`/`pow`, `mod`, `sign`, `substr`/`substring`, `trim`, `ltrim`, `rtrim`,
  `replace`, `concat`, `concat_ws`, `length`, `octet_length`, `lower`, `upper`.
  PostgreSQL/MySQL add `char_length`, `greatest`/`least`, and `strpos`
  (PostgreSQL) or `instr` (MySQL); MySQL also adds `if`. PostgreSQL adds
  `format`, `split_part`, `regexp_replace`, `translate`, `initcap`, `md5`,
  `to_hex`, `encode`, `decode`, `quote_ident`, `quote_literal`; MySQL adds
  `format`, `printf`, `regexp_replace`, `md5`, `sha1`, `sha2`, `hex`, `unhex`,
  `to_base64`, `from_base64`, `quote`, `locate`, `field`, `elt`; SQLite adds
  `printf`, `format`, `unicode`, `char`, `hex`, `unhex`, `quote`, `zeroblob`,
  `iif`, `likely`, `unlikely`. `length` counts bytes on MySQL and characters on
  PostgreSQL/SQLite; `concat` ignores nulls except MySQL, where a null argument
  yields null. `||` concatenates text on PostgreSQL/SQLite and is logical `OR`
  on MySQL. `IS [NOT] DISTINCT FROM` is PostgreSQL/SQLite; MySQL uses `<=>`.
  `substr` follows each engine's zero/negative offset and negative-length rules;
  `round` is half-up and ignores negative precision on SQLite; `power` overflow
  returns infinity on PostgreSQL/SQLite but raises on MySQL. PostgreSQL rejects
  numeric truth values and boolean/number comparisons; MySQL and SQLite coerce
  them.

`GREATEST` and `LEAST` follow the dialect's null rule:

`GREATEST` and `LEAST` follow the dialect's null rule:

| Dialect | `GREATEST(1, NULL, 3)` | Rule |
| --- | --- | --- |
| `postgres` | `3` | Null arguments are ignored; the result is null only when every argument is null. |
| `mysql` | `NULL` | A null in any argument makes the result null. |
| `sqlite` | `42883` | SQLite has no such function. |

## Window functions

- Window functions (`row_number`, `rank`, `dense_rank`, `first_value`,
  `last_value`, `nth_value`, `lag`, `lead`, and aggregate windows) in all three
  dialects, and aggregate `FILTER (WHERE ...)` in PostgreSQL and SQLite; MySQL
  rejects `FILTER` with `42601`.

## JSON and row functions

- SQLite JSON1 `->` and `->>` operators plus `json_extract`, `json_type`,
  `json_valid`, `json_array_length`, `json_quote`, `json_object`, `json_array`,
  `json_group_array`, and `json_group_object`. `json_group_array` keeps `NULL`
  elements instead of dropping them and answers an empty array for an empty
  group; `json_group_object` pairs keys with values, renders a `NULL` key as the
  empty string, and answers an empty object for an empty group. Both accept
  `DISTINCT`, `FILTER`, and aggregate `ORDER BY`. A repeated key keeps the last
  value here, where SQLite's own text output repeats the pair.

- PostgreSQL row JSON. `ROW_TO_JSON(row)` renders a row as an object: an
  anonymous row uses `f1`, `f2`, ..., and a table alias such as `ROW_TO_JSON(d)`
  uses the column names in declared order, including the primary key. A bare
  alias (`SELECT d`) is the same row. `json_build_object`/`jsonb_build_object`
  and `json_build_array`/`jsonb_build_array` build JSON, and nesting is real
  JSON rather than a quoted string. `json_agg`/`jsonb_agg` collect values into
  an array, keep `NULL` as JSON `null`, and support `DISTINCT`, aggregate
  `ORDER BY`, `GROUP BY`, and window frames. `to_json`/`to_jsonb` render one
  value as JSON text: a scalar, a `NULL` as JSON `null`, an array, a `ROW(...)`
  value, a table alias, or a column. Odd argument counts raise `22023` and a
  `NULL` object key raises `22004`. These functions are PostgreSQL only; MySQL
  and SQLite answer `42883`.

- PostgreSQL `json_object`/`jsonb_object` take their pairs as arrays:
  `json_object(ARRAY['a','1'])` is `{"a":"1"}` and
  `json_object(ARRAY['a','b'], ARRAY['1','2'])` is `{"a":"1","b":"2"}`. Values
  render as JSON strings, because the declared element type is `text`; a `NULL`
  value is JSON `null`, a `NULL` key raises `22004`, an odd alternating array
  raises `22023` (`array must have even number of elements`), and two arrays of
  different lengths raise `22023` (`mismatched array lengths`). A repeated key
  keeps the last value. There is no scalar key/value form in PostgreSQL, so
  `json_object('a', '1')` answers `42883`; MySQL `JSON_OBJECT(k, v, ...)` and
  SQLite `json_object(k, v, ...)` keep the variadic form.

- PostgreSQL `json_to_record`/`jsonb_to_record` and
  `json_to_recordset`/`jsonb_to_recordset` read JSON objects into a record that
  a column definition list types:
  `SELECT * FROM json_to_recordset('[{"a":1,"b":"x"}]') AS t(a int, b text)`.
  A missing key and a JSON `null` both answer SQL `NULL`; keys outside the list
  are ignored; `json_to_record` returns exactly one row and `json_to_recordset`
  one row per array element. Declared types are `int`/`integer`/`smallint`/
  `bigint` (with range checks), `real`/`double precision`/`numeric` (as float8),
  `text`/`varchar`/`char`, `boolean`, `json`/`jsonb`, `date`/`timestamp`/`time`/
  `interval` (as text), `uuid`, and `type[]` arrays. A JSON string converts
  through the target type (`"7"` fits `int`), a JSON boolean does not fit an
  integer (`22P02`), a fractional number does not fit an integer (`22P02`), an
  out-of-range value raises `22003`, and an unknown type name raises `42704`.
  The list is required: without it the call raises `42601`, and naming a column
  twice raises `42701`. `json_to_record` on an array, `json_to_recordset` on a
  non-array, and a non-object element all raise `22023`. `WITH ORDINALITY` comes
  before the alias, as it does for every table function. The same list works
  inside `ROWS FROM` (`ROWS FROM (json_to_recordset(...) AS (n int))`), the
  document can arrive as a bound parameter (`json_to_recordset($1)`), and after
  `LATERAL` the document may be built from the left row.

- MySQL `JSON_TABLE(expr, path COLUMNS (...))` with typed `PATH` columns,
  `FOR ORDINALITY`, `EXISTS PATH`, and recursive `NESTED [PATH] ... COLUMNS`.
  Paths support `$`, `$.key`, `$[n]`, `$[*]`, and combinations like
  `$.items[*]`. `NULL`, `ERROR`, and `DEFAULT` actions work for `ON EMPTY` and
  `ON ERROR`. A `JSON_TABLE` joined to a table is implicitly lateral, so
  `JOIN JSON_TABLE(t.doc, '$.tags[*]' COLUMNS (...))` can read `t.doc`. MySQL
  only; PostgreSQL and SQLite reject it. Results cap at 1,000,000 rows.

## Table functions and set-returning functions

- PostgreSQL table functions `generate_series`, `unnest`,
  `json[b]_array_elements[_text]`, `json[b]_each[_text]`, `json[b]_object_keys`,
  `json[b]_to_record[set]`, and `regexp_split_to_table`, with optional
  `WITH ORDINALITY` and column aliases such as `AS g(n)`. `json_each` returns
  `key`/`value` pairs; `json_each_text` stringifies non-string values. A table
  function after `LATERAL` reads left-row columns, e.g.
  `CROSS JOIN LATERAL jsonb_array_elements_text(a.tags) AS x(value)`; it
  evaluates per outer row, so correlated arguments also work in a plain comma
  join without `LATERAL` (a deliberate superset over PostgreSQL). `unnest` accepts
  arrays or JSON array text; `unnest(a, b)` zips and pads shorter with `NULL`.
  `generate_series` also steps calendar values:
  `generate_series(timestamp '2024-01-01', timestamp '2024-02-01', interval '1 day')`
  clamps month ends, follows negative steps, yields only in the step direction, and
  rejects a zero step with `22023`. `date` arguments step from midnight as
  timestamps; there is no zone model, so `timestamptz` renders naive. `now()` and
  timestamp arithmetic work as arguments. Table functions are PostgreSQL-only,
  return at most 1,000,000 rows, and work in derived tables or CTEs, so `SELECT
  (SELECT count(*) FROM generate_series(1, 3))` and `WITH t AS (SELECT * FROM
  json_each(...)) SELECT ... FROM t` are valid. Result shapes come from
  `TABLE_FUNCTION_SCHEMA`, not arguments, because subquery arguments may reference
  outer rows. Arrays support 1-based access and slicing: `arr[1]` is `NULL` out of
  range, `arr[2][1]` nests, and `arr[1:2]`, `arr[:2]`, `arr[2:]`, `arr[:]` clamp
  bounds; subscripting a non-array is `42804`. PostgreSQL `x op ANY|ALL (array)`
  (`SOME` is `ANY`) uses three-valued logic: `= ANY` is `NULL` when no element
  matches but one is `NULL`; `= ALL` is `NULL` only when every element matches or is
  `NULL`. An empty set decides the fold (`NULL = ANY (empty)` is `FALSE`, `NULL =
  ALL (empty)` is `TRUE`). Quantified subqueries `x op ANY|ALL (SELECT ...)` fold
  one column with outer scope and share the `IN (SELECT ...)` column check, so a
  multi-column subquery is `42601`; they execute once per candidate row, not as a
  join. `||` concatenates arrays on either side (`ARRAY[1] || 2` is `{1,2}`), and a
  payload JSON array reads as an array column, so `WHERE 'y' = ANY(tags)` works.
  `ROWS FROM (f(...) AS (a), g(...) AS (b))` zips, pads shorter with `NULL`, and
  accepts `WITH ORDINALITY` and an outer alias column list; two same-name functions
  raise `42702`, so label them with `AS (name)`.

- Target-list set-returning functions: `SELECT generate_series(1, 3)` and family
  expand one input row into several, so `SELECT id, unnest(tags) FROM documents`
  yields one row per element. Several SRFs expand in lockstep: longest wins, shorter
  results pad with `NULL` (`SELECT generate_series(1, 2), generate_series(1, 3)` is
  three rows); an input row disappears only when every SRF is empty. `LIMIT` and
  `OFFSET` count expanded rows, so `LIMIT 5` over a million-element series costs
  five rows. `DISTINCT` deduplicates expanded rows; `*` mixes with an SRF; expansion
  runs after windows. The family caps at 1,000,000 rows with `54000` and is
  PostgreSQL-only (`select_srf`); MySQL and SQLite answer `42883`. These stay
  `0A000`: an SRF in `WHERE`, `GROUP BY`, `HAVING`, `ORDER BY`, or nested in another
  expression; beside an aggregate in one target list; `DISTINCT ON` or vector
  ordering with an SRF; ordering by an expanded alias. A multi-column SRF such as
  `json_each` stays in `FROM`; an SRF inside an aggregate argument raises `42803`.

See [SQL grammar](/mycelium/sql-grammar) for named windows, grouping sets, JSON operators, row values, and field access. See [SQL dialects](/mycelium/sql-dialects) for date/time functions and casts.
