---
permalink: sql
layout: default
title: "SQL surface (PostgreSQL, MySQL, and SQLite)"
description: "The SQL surface: PostgreSQL wire, MySQL wire, the SQLite dialect, joins, subqueries, recursive CTEs, set operations, views, RETURNING, and dialect adapters."
---

# SQL surface (PostgreSQL, MySQL, and SQLite)

Status: L2 read slice, L1 write slice, aggregates, planner v1, PostgreSQL, MySQL, and SQLite
grammar adapters, a hardened MySQL wire server with prepared statements, and SQLite/D1 support
with in-process `sql.embedded` and writable `ATTACH DATABASE`. The server speaks PostgreSQL
protocol v3 and MySQL protocol 4.1 and runs a bounded SELECT surface: joins, derived tables,
recursive CTEs, set operations, views, and scalar/IN/EXISTS subqueries. Writes target one table
per statement; SQLite snapshots hold multiple tables. It is not a general PostgreSQL or MySQL
server and claims no compatibility beyond the messages, grammar, and queries listed here.

The decision record is
[labs/PRD_COMPATIBILITY.md](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_COMPATIBILITY.md):
PostgreSQL plus `pgwire` is stage 1; a read-only PostgREST-style HTTP slice is stage 2; Supabase
parity is deferred; SQLite/D1 is an active lane with no file-format compatibility claim. All
three corpora run in one CI pipeline.

## Run it

```bash
python -m mycelium_ext.connectors.sql \
  --db ./vectors.npz \
  --table documents \
  --key id \
  --vector embedding \
  --host 127.0.0.1 \
  --port 5432 \
  --wire postgres \
  --budget '{"max_candidates":256,"latency_budget_ms":25}'

python -m mycelium_ext.connectors.sql \
  --db ./vectors.npz \
  --host 127.0.0.1 \
  --port 3306 \
  --wire mysql
```

The database must already exist. The server opens it writable by default; pass `--read-only` to
reject writes. `--wire` selects the protocol door and `--dialect` defaults to that wire; `--wire
mysql` uses the MySQL grammar (see [Dialect adapters](#dialect-adapters) and [MySQL
wire](#mysql-wire)). It maps `id` to the Mycelium key, `embedding` to the stored vector, and
every other payload field to a SQL column.

Connect with a PostgreSQL client or the certified PyMySQL client:

```bash
psql "host=127.0.0.1 port=5432 user=test dbname=test"
```

```python
import pymysql

connection = pymysql.connect(host="127.0.0.1", port=3306, user="test", database="mycelium")
```

```sql
SELECT id, title
FROM documents
WHERE tenant = 'acme'
ORDER BY embedding <-> '[0.1, 0.2, 0.3, 0.4]'
LIMIT 10;
```

The `'[...]'` form is a JSON array. A client that binds a vector parameter can send the same
JSON text through `$1`.

## Supported grammar

- `SELECT [DISTINCT]` from one or more relations, with `*`, `alias.*`, or a
  column/expression list. `DISTINCT` deduplicates projected rows before
  `LIMIT`/`OFFSET`; it is rejected with vector ordering.
- `FROM` table aliases, derived tables (`FROM (SELECT ...) AS name`), and
  `INNER`, `LEFT`, `RIGHT`, `FULL`, and `CROSS` joins. Non-cross joins require
  `ON` or `USING`.
- `WITH` CTEs, including multiple CTEs, optional column aliases
  (`WITH t(k, v) AS (...)`), and references from later CTEs or subqueries.
  `WITH RECURSIVE` supports a base term plus one `UNION`/`UNION ALL` recursive
  term, with a 1,000-iteration and 100,000-row guard.
- `UNION [ALL]`, `INTERSECT [ALL]`, and `EXCEPT [ALL]`, with optional
  parentheses around a right operand and a final `ORDER BY`/`LIMIT`/`OFFSET`.
  `INTERSECT` binds tighter than `UNION` and `EXCEPT`; `ALL` keeps duplicates.
  A leading parenthesized `SELECT` is not accepted.
- Scalar subqueries, `IN (SELECT ...)`, and `EXISTS (SELECT ...)` /
  `NOT EXISTS (SELECT ...)`. Correlated references to the outer row are
  supported.
- `WHERE` with `=`, `!=`, `<>`, `<`, `<=`, `>`, `>=`, `AND`, `OR`, `NOT`,
  parentheses, `IN`, `LIKE`, `BETWEEN`, `IS NULL`, and `IS NOT NULL`.
- `CASE` expressions, both searched (`CASE WHEN ... THEN ... ELSE ... END`)
  and simple (`CASE value WHEN ... THEN ... END`).
- `GROUP BY` one or more expressions or select-list positions and `HAVING` over
  grouped rows. `HAVING` can refer to a select alias; SQLite and MySQL also
  accept select aliases in `GROUP BY`.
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
  `percentile_disc(fraction)`, and `mode()`, each with
  `WITHIN GROUP (ORDER BY expr [ASC|DESC] [NULLS FIRST|NULLS LAST])`.
  `percentile_cont` interpolates between neighbouring values and returns a
  float; `percentile_disc` returns an input value; `mode` returns the most
  frequent value and the first one in sort order on a tie. Null inputs are
  ignored and an empty group, a null fraction, or an all-null input answers
  null. A fraction outside `[0, 1]` raises `22003`, an array fraction such as
  `percentile_cont(ARRAY[0.5, 0.9])` answers one value per element, and
  aggregate `FILTER (WHERE ...)`, `GROUP BY`, `HAVING`, and `ORDER BY` aliases
  all apply. Calling one of the three without `WITHIN GROUP` raises `42883`,
  `WITHIN GROUP` on any other aggregate raises `42809`, a column in the direct
  argument raises `42803`, `DISTINCT` raises `0A000`, more than one ordering
  expression raises `42883`, and a window frame (`OVER`) raises `0A000`. MySQL
  and SQLite answer `42601` for the whole shape.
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
- `ORDER BY` one or more expressions or select-list positions, `ASC`/`DESC`,
  and `NULLS FIRST`/`NULLS LAST` (PostgreSQL and SQLite; MySQL rejects them);
  select aliases are usable in `ORDER BY`. Without an explicit `NULLS` clause,
  PostgreSQL sorts `NULL` last ascending and first descending, while MySQL and
  SQLite sort `NULL` first ascending and last descending.
- Vector order: `ORDER BY embedding <-> $1` or
  `ORDER BY vector_distance(embedding, $1, 'l2'|'cosine')`.
- A `LIMIT` page ordered by one indexed column, optionally tie-broken by the
  primary key, reads the payload index's sorted `(value, key)` list and fetches
  only page rows; the shape compiles once per statement so repeats skip generic
  plan and projection work. Ties follow the declared direction, with integer
  keys numeric and text keys in key order. With no null value in the ordering
  column there is no null group to walk for. An undeclared tie group returns in
  storage-key text order (not numeric for an integer key); add the tiebreak
  (`ORDER BY col DESC, id DESC`) when tie order matters. A predicate of only
  ordering-column bounds reads from the SQL tree rather than translating a
  filter and reading bounds back; anything else uses the translated candidate
  path. Ordered pages select tie runs from sort keys the index precomputes once
  per state, so a low-cardinality `ORDER BY` does not decorate every key per
  execution. A text operand takes its column's affinity: a declared column
  outranks an untyped implicit `documents` column, so `WHERE id = '2'` on an
  INTEGER key compares numbers, not text.
- `LIMIT` and `OFFSET`, plus the PostgreSQL spellings `LIMIT ALL`,
  `OFFSET n [ROW|ROWS]`, and `FETCH FIRST|NEXT [n|ALL] ROW|ROWS ONLY`. The
  `OFFSET` unit is optional, so `OFFSET 1` and `OFFSET 1 ROWS` agree, and
  `OFFSET` may come before `LIMIT` as PostgreSQL allows. MySQL's
  `LIMIT offset, count` stays MySQL-only. `FETCH ... WITH TIES` is `0A000`:
  the tie extension needs the last returned row's sort key in every plan, which
  the set-operation and vector paths do not carry. `Dialect.limit_all` and
  `Dialect.fetch_clause` gate the two new shapes, so MySQL and SQLite answer
  `42601`; the words `FETCH`, `FIRST`, `NEXT`, `ONLY`, and `TIES` are not
  reserved, so they stay usable as identifiers and never close a table
  reference as an implicit alias.
- `SELECT` without `FROM` for constants and `version()`.
- `SHOW` for a small set of PostgreSQL settings, and MySQL `SHOW VARIABLES
  [LIKE ...]`, `SHOW COLUMNS|FIELDS FROM table [LIKE ...]`, and `SHOW
  WARNINGS|ERRORS`.
- MySQL `@@variable` and `@@session.variable` reads for the documented
  variable set.
- `SET` and `DISCARD` as no-ops so client startup probes do not fail, including
  `SET NAMES ... COLLATE ...`, `SET @@session.variable`, and
  `SET SESSION TRANSACTION ISOLATION LEVEL ...`.
- `BEGIN`/`START TRANSACTION`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`,
  `RELEASE`, and `ROLLBACK TO SAVEPOINT` on a PostgreSQL or MySQL wire
  connection.
- `information_schema.tables`, `information_schema.columns`, and
  `information_schema.schemata`.
- Compatibility views `pg_catalog.pg_namespace`, `pg_catalog.pg_class`,
  `pg_catalog.pg_attribute`, `pg_catalog.pg_type`, `pg_catalog.pg_tables`,
  `pg_catalog.pg_index`, `pg_catalog.pg_constraint`, and
  `pg_catalog.pg_indexes`. The public namespace OID is `2200`; table OIDs start
  at `16384` in table-name order.
- Every table has an implicit primary-key index named `<table>_pkey` on its key
  column. Index OIDs start at `20000`, constraint OIDs start at `21000`, and
  `pg_class` lists the table (`relkind = 'r'`) plus its primary-key index and
  every `CREATE INDEX` index (`relkind = 'i'`; btree is `403`, hash is `405`,
  and the Mycelium method is `0`). `pg_attribute` and `pg_index` describe those
  index columns, and
  `pg_indexes` carries their definitions.
- Catalog helpers `pg_table_is_visible`, `pg_get_userbyid`, `format_type`,
  `has_table_privilege`, and `current_schemas`.
- `INSERT INTO table (columns) VALUES (...), (...)` with expressions and
  parameters; the key column must be unique and the vector column must match
  the collection dimension.
- `INSERT INTO table (columns) SELECT ...`, including CTEs, set operations,
  conflict clauses, and `RETURNING` where the dialect supports it.
- `INSERT ... ON CONFLICT [(columns)] DO NOTHING|DO UPDATE SET ...` with
  `excluded.*` for PostgreSQL and SQLite; `ON CONFLICT` targets must be the
  primary key. MySQL rejects it.
- MySQL `INSERT ... ON DUPLICATE KEY UPDATE`, `REPLACE INTO`, and
  `INSERT IGNORE`; SQLite also accepts `INSERT OR REPLACE` and
  `INSERT OR IGNORE`.
- `UPDATE table SET column = expression [, ...] [FROM source [, ...]] [WHERE ...]`
  and `DELETE FROM table [USING source [, ...]] [WHERE ...]`; primary-key
  updates are rejected, vector and payload columns are allowed. A source row
  can supply assignment values or filter the target. No `WHERE` on `DELETE`
  deletes every row.
- `CREATE TABLE [IF NOT EXISTS]`, `DROP TABLE [IF EXISTS]`,
  `CREATE INDEX [IF NOT EXISTS]`, `DROP INDEX [IF EXISTS] [ON table]`,
  `ALTER TABLE ... ADD COLUMN`, `ALTER TABLE ... DROP [COLUMN] [IF EXISTS]`,
  `ALTER TABLE ... RENAME TO new_table`, `ALTER TABLE ... RENAME [COLUMN]
  old TO new`, `CREATE VIEW [IF NOT EXISTS] name [(column, ...)] AS SELECT ...`,
  and `DROP VIEW [IF EXISTS] name`; `TRUNCATE` is PostgreSQL and MySQL only
  (SQLite has no native `TRUNCATE`). Views are read-only and cannot be write
  targets; SQLite also accepts `CREATE TEMP VIEW`. DDL declares a table schema
  and persists it in
  `<database>.schema.json`; DDL inside a transaction fails with `0A000`.
- `CREATE TEMPORARY TABLE` (`CREATE TEMP TABLE`). A temporary table is a normal
  table for the life of the session that created it: it is listed in the
  catalog, accepts reads and writes, and `DROP [TEMPORARY] TABLE` removes it
  early. It is never written to `<database>.schema.json`, and closing the
  session deletes its rows and its catalog entry, so a reopen does not see it.
  `DROP TEMPORARY TABLE` is the MySQL spelling; PostgreSQL and SQLite reject it
  the way they reject the statement today. A temporary table cannot be created
  inside a transaction, because DDL there is `0A000`; that is recorded in
  `sql/corpus/postgres/unsupported.json` as `temp-table-in-transaction`. A
  table needs one or more text or integer primary-key columns; composite
  primary keys are supported. A vector column is optional. SQLite schema
  version 3 can hold multiple tables in one snapshot, each with an isolated
  key prefix. `DROP COLUMN` migrates payload rows and refuses the primary key,
  vector column, indexed columns, foreign-key columns, and columns referenced
  by a view or trigger. `DROP INDEX` refuses the implicit `<table>_pkey` index.
- SQLite `sqlite_master` / `sqlite_schema`, `rowid` mapped to the primary key,
  `last_insert_rowid()`, `changes()`, `WITHOUT ROWID`, `AUTOINCREMENT`, and
  `PRAGMA table_info`, `table_xinfo`, `index_list`, `database_list`,
  `foreign_key_list`, `foreign_key_check`, `foreign_keys`, `journal_mode`, and
  the documented read-only scalar set.
- SQLite JSON1 `->` and `->>` operators plus `json_extract`, `json_type`,
  `json_valid`, `json_array_length`, `json_quote`, `json_object`, and
  `json_array`.
- Window functions (`row_number`, `rank`, `dense_rank`, `first_value`,
  `last_value`, `nth_value`, `lag`, `lead`, and aggregate windows) in all three
  dialects, and aggregate `FILTER (WHERE ...)` in PostgreSQL and SQLite; MySQL
  rejects `FILTER` with `42601`.
- Named windows. `WINDOW name AS (spec) [, ...]` defines a window that
  `OVER name` reuses, and a definition may build on an earlier name with
  `name AS (base ORDER BY ... frame)`. The derived window inherits the base
  partition and cannot specify its own `PARTITION BY`; it may add `ORDER BY` or
  a frame only when the base lacks that clause and cannot override one the base
  already has. An unknown, forward, or self name is `42P20`, a duplicate name is
  `42710`, and an unused definition is accepted, as PostgreSQL accepts it. Named
  windows work in every dialect that has window functions.
- Grouping sets. `GROUP BY GROUPING SETS ((a, b), (a), ())`, `ROLLUP (a, b)`,
  and `CUBE (a, b)` expand to one grouped pass per set; a column that is not in
  the current set reads as `NULL`, and `GROUPING(column)` returns 1 for such a
  row and 0 otherwise. MySQL keeps `GROUP BY ... WITH ROLLUP` and rejects the
  grouping constructs (`GROUPING SETS`, `ROLLUP (...)`, `CUBE (...)`, and
  `GROUPING()`) with `42601`; SQLite rejects all of them with `42601`. Both
  record `grouping-sets` in their `unsupported.json`. `HAVING`, `ORDER BY`, and
  aggregates see the expanded rows exactly as they see a plain `GROUP BY`.
- Locking clauses. `SELECT ... FOR UPDATE`, `FOR NO KEY UPDATE`, `FOR SHARE`,
  and `FOR KEY SHARE` parse and are accepted after `ORDER BY`/`LIMIT`, with
  `NOWAIT`, `SKIP LOCKED`, and PostgreSQL `OF table`. The engine has one writer
  per path and no row locks, so the clause is accepted and does not lock
  anything; that is the documented reason it is parsed rather than rejected.
  PostgreSQL accepts all four forms plus `OF`; MySQL accepts `FOR UPDATE` and
  `FOR SHARE` and rejects the other forms with `42601`. SQLite rejects every
  locking clause with `42601`. A locking clause on a set operation is refused
  in every dialect (`0A000` in PostgreSQL and MySQL, after `42601` in SQLite).
- PostgreSQL `EXTRACT(field FROM value)` and `DATE_PART('field', value)`.
- PostgreSQL and MySQL JSON operators `->`, `->>`, `@>`, `<@`, `#>`, `#>>`,
  `?`, `?&`, and `?|` over JSON text values. `@>` and `<@` test containment;
  `?` tests a top-level key or array string; `?&` and `?|` test all or any of
  an array of keys. `#>` and `#>>` take a JSON path array.
- PostgreSQL and MySQL `CROSS|INNER|LEFT JOIN LATERAL (SELECT ...) alias`.
  The derived table is evaluated once per left row and can reference left-row
  columns; SQLite rejects `LATERAL`.
- `VALUES` rows. `VALUES (1, 'a'), (2, 'b')` is a targetless query answering
  rows directly; columns are `column1`, `column2` in PostgreSQL/SQLite and
  `column_0`, `column_1` in MySQL. It accepts `ORDER BY`, `LIMIT`, `OFFSET`, and
  set operations (`VALUES (1) UNION ALL VALUES (2)`). Positional `ORDER BY 1`
  resolves against generated columns on the list and on a set operation whose
  leftmost operand is a `VALUES` list, so `VALUES (1), (2) ORDER BY 1 DESC`
  answers `2, 1`; a position past row width is `42P10`. MySQL spells rows as
  `ROW(...)`: `VALUES ROW(1, 'a')` is valid, bare `(1, 'a')` is `42601`. A
  `VALUES` list works as a table via `FROM (VALUES ...) AS t(a, b)`, including
  `WHERE`, `JOIN`, a CTE body, and an `INSERT ... SELECT` source; without an
  alias column list, derived columns keep generated names. Different widths
  raise `42601`, an empty row is `42601`, and more alias columns than values is
  `42P10`. `EXPLAIN` reports `strategy: "values"`.
- `VALUES` as an expression. `SELECT (VALUES (1))` is a scalar subquery answering
  its single value and runs once per outer row when correlated; more than one
  row raises `21000`. `(a, b) IN (VALUES (1, 2))` compares whole rows with SQL
  null semantics: a `NULL` member leaves the answer unknown, an empty list is
  false, and width mismatch is `42601`. A one-column list keeps scalar
  membership. MySQL spells both with `ROW(...)` (`(VALUES ROW(1))`); SQLite
  accepts the scalar form but rejects row membership (`row-values` in its
  `unsupported.json`). One divergence remains: SQLite accepts a `VALUES` set
  operation here where a real SQLite rejects one.
- PostgreSQL row values. `ROW(a, b)` and `(a, b)` build a transient row value;
  `(expr).f1` reads a field, and anonymous fields are named `f1`, `f2`, and so
  on. Comparison is lexicographic with SQL null semantics, `IN` accepts rows,
  `ORDER BY (a, b)` and `DISTINCT` on a row work, and `::text` renders
  PostgreSQL record text such as `(1,a)`. A row is never a column type:
  inserting, updating, using one as a key, or placing one in an `ARRAY[...]`
  fails with `42804`. MySQL and SQLite reject the syntax. Contract:
  `labs/PRD_SQL_ROW_VALUES.md`.
- A multi-column subquery is a row value. `(a, b) = (SELECT x, y ...)` compares
  whole rows and keeps every scalar-subquery rule: at most one row (`21000`), an
  empty result compares as unknown, and the column count must match the left
  operand (`42601`). It works in `WHERE`, in a `JOIN ... ON`, in `IS [NOT]
  DISTINCT FROM`, and inside `ROW_TO_JSON`; `x op ANY|ALL (SELECT ...)` takes
  the same row shape, so `(a, b) = ANY (SELECT x, y ...)` compares row by row.
  `SELECT (SELECT 1, 2)` answers the record text `(1,2)`. MySQL and SQLite stay
  scalar-only (`Dialect.row_subquery`), so they keep `42601`. Two divergences:
  `(a, b) = (SELECT x)` raises `42804` where PostgreSQL says `42601 subquery has
  too few columns`, since the subquery cannot see the expected width; and
  `((SELECT 1, 2)).f2` stops at parse time with `42601`, like the other
  parenthesised-expression cases. `pg_typeof(ROW(...))` reports `record`.
- `ROW(...) IS NULL` is true when every field is null and `IS NOT NULL` is true
  when every field is non-null, so `ROW(1, NULL)` answers false to both, as
  PostgreSQL does. `row_to_json` keeps duplicate field names: an anonymous
  subquery row renders `{"?column?":1,"?column?":2}`.
- Multiple-column assignment. `UPDATE t SET (a, b) = <row>` fills several
  columns from one row-valued source: a multi-column subquery, `ROW(...)`, or a
  bare `(1, 2)` list. The parser rewrites the source into one field per column,
  so the ordinary assignment path still handles primary-key changes, vector
  columns, `NOT NULL` (`23502`), duplicate targets (`42701`), and `RETURNING`;
  `INSERT ... ON CONFLICT ... DO UPDATE SET (a, b) = ...` takes the same shape.
  A source that is not a row is `42601` (`source for a multiple-column UPDATE
  item must be a sub-SELECT or ROW() expression`), and a column-count mismatch
  is `42601 (number of columns does not match number of values)`. The source
  expression is evaluated once per assigned column, which costs a second scalar
  lookup for a two-column subquery but cannot change the answer. `DEFAULT`
  inside a row source is `42601`. MySQL and SQLite reject the shape with
  `42601` (`Dialect.row_assignment`); `SET (a) = ROW(...)` is accepted the same
  way, so a one-column list is not special. Contract:
  `labs/PRD_SQL_ROW_VALUES.md`.
- Field access. `(expr).name` reads a field of a row: `(ROW(1, 'a')).f2` is
  `a`, and a table row works the same way, so `(d).id` reads the primary key and
  the result column is named `id`. A scalar operand raises `42809`
  (`column notation .f1 applied to type integer, which is not a composite
  type`), and an unknown field raises `42703`. `(expr).*` expands a row
  constructor into its fields, so `SELECT (ROW(1, 'a')).*` gives `f1`/`f2`, and
  a parenthesised table row behaves like `d.*` (`SELECT (p).*` is
  `SELECT p.*`); a scalar operand raises `42809` and an unknown name `42P01`.
  `AS` cannot rename an expansion. One divergence remains: `(1 + 1).f1` and
  `(1 + 1).*` stop at parse time with `42601` where PostgreSQL answers `42809`.
- PostgreSQL row JSON. `ROW_TO_JSON(row)` renders a row as an object: an
  anonymous row uses `f1`, `f2`, ..., and a table alias such as `ROW_TO_JSON(d)`
  uses the column names in declared order, including the primary key. A bare
  alias (`SELECT d`) is the same row. `json_build_object`/`jsonb_build_object`
  and `json_build_array`/`jsonb_build_array` build JSON, and nesting is real
  JSON rather than a quoted string. `json_agg`/`jsonb_agg` collect values into
  an array, keep `NULL` as JSON `null`, and support `DISTINCT`, aggregate
  `ORDER BY`, `GROUP BY`, and window frames. Odd argument counts raise `22023`
  and a `NULL` object key raises `22004`. These functions are PostgreSQL only;
  MySQL and SQLite answer `42883`.
- Implicit cross joins in the `FROM` list: `FROM a, b` and longer chains join
  every item in order, so `FROM documents d, generate_series(1, 2) AS g(n)`
  works in all three dialects. An explicit `CROSS JOIN` is equivalent.
- PostgreSQL table functions `generate_series`, `unnest`,
  `json[b]_array_elements[_text]`, `json[b]_each[_text]`, `json[b]_object_keys`,
  and `regexp_split_to_table`, with optional `WITH ORDINALITY` and column
  aliases such as `AS g(n)`. `json_each` returns `key`/`value` pairs;
  `json_each_text` stringifies non-string values. A table function can follow
  `LATERAL` and read left-row columns, e.g.
  `CROSS JOIN LATERAL jsonb_array_elements_text(a.tags) AS x(value)`. It is
  always evaluated per outer row, so correlated arguments also work in a plain
  comma join without `LATERAL`, where PostgreSQL requires it. That superset is
  deliberate, not parity: porting to PostgreSQL may need `LATERAL` added.
  `unnest` accepts an array value or JSON array text; `unnest(a, b)` zips
  arrays and pads the shorter with `NULL`. `generate_series` also walks
  calendar values: `generate_series(timestamp '2024-01-01', timestamp
  '2024-02-01', interval '1 day')` steps by interval, clamps month ends like
  PostgreSQL, follows a negative step downwards, returns rows only in the step
  direction, and rejects a zero step with `22023`. `date` arguments step from
  midnight and render as timestamps, as in PostgreSQL; there is no zone model,
  so `timestamptz` renders as a naive timestamp. `now()` and timestamp
  arithmetic work as arguments. Table functions are PostgreSQL-only, return at
  most 1,000,000 rows, and work in a derived table or CTE, so `SELECT (SELECT
  count(*) FROM generate_series(1, 3))` and `WITH t AS (SELECT * FROM
  json_each(...)) SELECT ... FROM t` are valid. Their result shape comes from
  `TABLE_FUNCTION_SCHEMA`, not arguments, because subquery arguments may
  reference outer rows.
  Array values support 1-based element access and slicing: `arr[1]` returns
  `NULL` past either end, `arr[2][1]` walks a nested array, and `arr[1:2]`,
  `arr[:2]`, `arr[2:]`, `arr[:]` return sub-arrays with clamped bounds;
  subscripting a non-array is `42804`. PostgreSQL `x op ANY (array)` and
  `x op ALL (array)` (`SOME` is `ANY`) use three-valued logic: `= ANY` is
  `NULL` when no element matches but one is `NULL`; `= ALL` is `NULL` only when
  every element matches or is `NULL`. An empty set decides the fold, so
  `NULL = ANY (empty)` is `FALSE` and `NULL = ALL (empty)` is `TRUE`. Quantified
  subqueries `x op ANY (SELECT ...)` and `x op ALL (SELECT ...)` run with the
  outer row in scope, fold one column, and share the `IN (SELECT ...)` column
  check, so a multi-column subquery is `42601`; they execute once per candidate
  row, so a large uncorrelated subquery costs per row, not as a join. `||`
  concatenates arrays on either side (`ARRAY[1] || 2` is `{1,2}`), and a
  payload JSON array reads as an array column, so `WHERE 'y' = ANY(tags)`
  works. `ROWS FROM (f(...) AS (a), g(...) AS (b))` zips functions row by row,
  pads the shorter with `NULL`, and accepts `WITH ORDINALITY` and an outer alias
  column list. Two same-name functions in one `ROWS FROM` raise `42702` because
  rows are read by name; label them with `AS (name)`.
- A derived table may name columns: `FROM (SELECT 1, 2) s(a, b)` renames
  them; a mismatch is `42P10` (`table s has 2 columns available but 1 columns
  specified`). Names work with `SELECT *`, qualification (`s.a`), `WHERE`,
  aggregates, and nesting. All three dialects accept this shared grammar because
  it cannot change the meaning of a query that parsed before.
- Target-list set-returning functions: `SELECT generate_series(1, 3)` and the
  same family expand one input row into several rows, so
  `SELECT id, unnest(tags) FROM documents` yields one row per element. Several
  SRFs in a target list expand in lockstep: the longest wins and shorter results
  pad with `NULL` (`SELECT generate_series(1, 2), generate_series(1, 3)` is
  three rows); an input row disappears only when every SRF is empty. `LIMIT`
  and `OFFSET` count expanded rows, so `LIMIT 5` over a million-element series
  costs five rows. `DISTINCT` deduplicates expanded rows and `*` mixes with an
  SRF; expansion runs after windows. The family caps at 1,000,000 rows with
  `54000` and is PostgreSQL-only (`select_srf`): MySQL and SQLite answer
  `42883`. These stay `0A000`: an SRF in `WHERE`, `GROUP BY`, `HAVING`,
  `ORDER BY`, or nested inside another expression; an SRF beside an aggregate in
  one target list; `DISTINCT ON` or vector ordering with an SRF; and ordering by
  an expanded alias, because sorting runs on input rows. A multi-column SRF such
  as `json_each` stays in `FROM`; an SRF inside an aggregate argument raises
  `42803`.
- MySQL `JSON_TABLE(expr, path COLUMNS (...))` with typed `PATH` columns,
  `FOR ORDINALITY`, `EXISTS PATH`, and recursive `NESTED [PATH] ... COLUMNS`.
  Paths support `$`, `$.key`, `$[n]`, `$[*]`, and combinations like
  `$.items[*]`. `NULL`, `ERROR`, and `DEFAULT` actions work for `ON EMPTY` and
  `ON ERROR`. A `JSON_TABLE` joined to a table is implicitly lateral, so
  `JOIN JSON_TABLE(t.doc, '$.tags[*]' COLUMNS (...))` can read `t.doc`. MySQL
  only; PostgreSQL and SQLite reject it. Results cap at 1,000,000 rows.
- PostgreSQL `ILIKE` and `SELECT DISTINCT ON (...)`.
- `RETURNING` on `INSERT`, `UPDATE`, and `DELETE`, including `*`,
  `table.*`, expressions, and aliases. The returned rows are the inserted,
  updated, or deleted rows; an empty match returns columns with no rows.
- `EXPLAIN [ANALYZE] [VERBOSE] [ ( FORMAT JSON ) ] SELECT ...`; the result is
  one `QUERY PLAN` JSON column. `ANALYZE` executes the query and adds row,
  latency, tag, and search-explain fields.

Every other statement fails with a SQLSTATE error. `NATURAL` joins, multi-statement triggers,
`INSTEAD OF` triggers, `UPDATE OF` triggers, and full-text search are not supported. Read-only
views exist in all three dialects; single-statement triggers remain SQLite-only. Writes
autocommit outside a transaction block.

A single-column equality or `USING` join key uses hash buckets; other join conditions, cross
joins, and multi-column `USING` use nested loops. For an inner join, a filtered side with no
pushed predicate on the other side probes it with distinct join keys before materialization. A
single-column primary-key join column is probed by storage key (the key is not in the payload);
other join columns use the payload index as an `$in` candidate filter in chunks of at most 4,096
distinct key tuples, and composite keys use a per-tuple `$or` of equality parts. The probe
covers at most 262,144 distinct key tuples and keeps the same alias predicates on both sides.
Left joins prune only the right side and right joins only the left, so unmatched preserved rows
stay. Vector keys, text under a non-binary collation, CTEs, views, full joins, and larger key
sets fall back to the full side; a chunked probe over a target of at most 10,000 rows keeps the
single indexed scan. Materialized joins run in memory and fail with SQLSTATE `54000` above an
estimated 1,000,000 pairs; add a selective `WHERE` or smaller relation. Statement text caps at
4,000,000 characters; string and blob results at 1,000,000 units; regex patterns at 4,096
characters and regex inputs at 1,000,000 characters; JSON containment depth at 100; JSON paths
at 256 components or 4,096 characters. These limits fail with SQLSTATE `54000` or `22023` rather
than allocating without bound. An inner equi-join `COUNT(*)` answers from hash buckets without
materializing rows, and a limited query with pushable predicates can stop once it has enough
rows. Tables in the primary database and attached SQLite schemas are writable; attached writes
are rejected inside a transaction and do not share an atomic commit with the primary database. A
catalog may also expose additional tables backed by separate read-only stores, as in the
corpus's cross-collection join.

PostgreSQL and MySQL grouped selects must put every non-aggregate column in `GROUP BY`;
otherwise the query fails with SQLSTATE `42803`. SQLite allows a bare column and reads it from
an arbitrary row in the group. An empty aggregate input returns `count = 0` and `NULL` for
`sum`, `avg`, `min`, and `max`.

A derived table needs an alias. Qualified columns (`d.id`, `t.name`) resolve across joins, as do
CTE joins. Unqualified duplicate names across joined relations are ambiguous (SQLSTATE `42702`);
use the table alias. `USING` hides the duplicate right-hand column from an unqualified `SELECT
*`, but `right_alias.column` remains available.

## Dialect adapters

A dialect is a `Dialect` record plus a `SqlAdapter` subclass. Decisions two execution lanes must
agree on belong to the record: identifier quoting, parameter style, collation flags, null
ordering, function allowlists, error maps, and the T405 rules - `length_counts_bytes`,
`greatest_nulls`, `ceil_floor_returns_integer`, `concat_nulls_propagate`, `pipe_operator`,
`pipe_requires_text`. The executor reads the field, not the dialect name.
`tests/test_sql_dialect_census.py` pins remaining name branches as an exact ratchet (executor
33, parser 48), so a new branch is a visible decision, not drift. Behaviour that legitimately
differs per engine, such as join order, chunk sizes, or scan shape, stays a branch.

A dialect changes grammar, not storage. `Engine(dialect=...)`, the `python -m
mycelium_ext.connectors.sql --dialect` flag, and `mycelium serve-http --sql-dialect` select one.
The default is `postgres`.

| Dialect | Grammar |
| --- | --- |
| `postgres` | The grammar above. `$1` parameters, `"quoted"` identifiers, `--` and `/* */` comments, `LIMIT n OFFSET m`, `LIMIT ALL`, `OFFSET n [ROW|ROWS]`, and `FETCH FIRST|NEXT [n|ALL] ROW|ROWS ONLY`; `TO_CHAR`/`TO_TIMESTAMP`, `PG_TYPEOF`, `CLOCK_TIMESTAMP`, `GEN_RANDOM_UUID`, `JSONB_EXTRACT_PATH`/`JSONB_EXTRACT_PATH_TEXT`, `TO_DATE`, `AGE`, `POSITION(x IN y)`, `ARRAY[...]` values with `ARRAY_LENGTH`/`ARRAY_TO_JSON`/`STRING_TO_ARRAY`, `ARRAY_AGG` (ordered and `DISTINCT`), `INTERVAL` literals (`'1 day'`, `'1' DAY`, `'1-2'`, signed components such as `'1 day -2 hours'`, which normalizes to `22:00:00`; a bare number is seconds, so `'90'` is `00:01:30` and `'1 day 3'` is `1 day 00:00:03`), `date`/`timestamp` `+`/`-` interval arithmetic with month-end clamping, typed literals (`DATE '...'`, `TIMESTAMP '...'`), `::` casts to `date`/`timestamp`/`int`/`boolean`/`json[b]`, array casts (`'{1,2}'::int[]`, `ARRAY[...]::text[]`), and `date`/`timestamp` subtraction to an interval. |
| `mysql` | Backtick or ANSI double-quoted identifiers, `?` parameters, `#` comments, backslash string escapes, `LIMIT offset, count`, `SHOW TABLES`, `CONCAT`, `IFNULL`, `NULLIF`, `ON DUPLICATE KEY UPDATE`, `REPLACE INTO`, `INSERT IGNORE`, `GROUP_CONCAT`, `CAST(... AS SIGNED|UNSIGNED)`, `DATE_FORMAT`, `STR_TO_DATE`, `DATEDIFF`, `TIMESTAMPDIFF`, `UNIX_TIMESTAMP`, `FROM_UNIXTIME`, `YEAR`/`MONTH`/`DAY`/`HOUR`/`MINUTE`/`SECOND` extractors, and the `SUBSTRING_INDEX`, `FIND_IN_SET`, `ISNULL`, `TRUNCATE`, `BIN`, and `CONV` string helpers, plus `DATE_ADD`/`DATE_SUB`/`ADDDATE`/`SUBDATE` with `INTERVAL <expr> <unit>` (month arithmetic clamps to the month end), and the `JSON_SET`/`JSON_REMOVE`/`JSON_KEYS` mutators on one shared path walker. String comparison, grouping, `DISTINCT`, set operations, joins, `IN`, `BETWEEN`, `min`/`max`, and ordering use a case- and accent-insensitive PAD SPACE collation; `LIKE` folds case and accents but keeps trailing spaces significant. Ascending order puts NULL first and descending order puts NULL last; `NULLS FIRST`/`NULLS LAST` is rejected. |
| `sqlite` | `?`, `?NNN`, `:name`, `@name`, and `$name` parameters; ANSI or backtick identifiers; `--` and `/* */` comments; `LIMIT offset, count`; ASCII case-insensitive `LIKE`; case-sensitive `GLOB` with `*`, `?`, and `[...]` classes; `CASE`; `typeof`; `INSERT OR REPLACE`/`IGNORE`; `ON CONFLICT`; JSON1 operators; `WITHOUT ROWID`; `AUTOINCREMENT`; savepoints; window functions; and the documented `PRAGMA` set. |

`GREATEST` and `LEAST` follow the dialect's null rule:

| Dialect | `GREATEST(1, NULL, 3)` | Rule |
| --- | --- | --- |
| `postgres` | `3` | Null arguments are ignored; the result is null only when every argument is null. |
| `mysql` | `NULL` | A null in any argument makes the result null. |
| `sqlite` | `42883` | SQLite has no such function. |

```bash
python -m mycelium_ext.connectors.sql --db ./vectors.npz --dialect mysql
```

```sql
SELECT `id`, CONCAT(`title`, '-', `id`) AS label
FROM `documents`
WHERE `tenant` = ?
ORDER BY `id`
LIMIT 1, 2;
```

The MySQL grammar adapter is SQL-text compatibility. It can run over either wire door, but only
`--wire mysql` speaks the MySQL protocol. `ON DUPLICATE KEY UPDATE`, `REPLACE INTO`, and `INSERT
IGNORE` are implemented. `INSERT ... SELECT`, recursive CTEs, and set operations are implemented
through the shared engine. MySQL-specific vector functions remain unsupported; use the native
API or the shared `ORDER BY embedding <-> ...` / `vector_distance(...)` vector ordering.

## MySQL wire

`--wire mysql` starts `mycelium_ext/connectors/sql/mysql_wire_server.py` on port 3306 with MySQL
protocol 4.1, `mysql_native_password`, and trust authentication: any username/password is
accepted; keep the connection on localhost or a trusted network. The door does not advertise or
terminate TLS; use a trusted TLS proxy or a TLS-disabled client on a trusted network. A
`CLIENT_SSL` request fails closed with SQLSTATE `08S01`.

The wire implements:

- handshake v10 and auth switch; `COM_QUERY` text result sets, column
  definitions, EOF, and OK packets; `COM_FIELD_LIST` with `%`/`_` wildcards.
- `COM_STMT_PREPARE`, `COM_STMT_EXECUTE`, `COM_STMT_CLOSE`, `COM_STMT_RESET` with
  typed integer, float, decimal, string, blob, bit, and null parameters and
  binary result rows.
- `COM_PING`, `COM_INIT_DB`, `COM_STATISTICS`, `COM_RESET_CONNECTION`,
  `COM_SET_OPTION`, `COM_QUIT`; multi-statement queries with
  `SERVER_MORE_RESULTS_EXISTS`; MySQL error numbers for shared SQLSTATEs (e.g.
  `42703` -> `1054`).
- `SET NAMES ... [COLLATE ...]`, `SET CHARACTER SET`, `SET @@session.variable`,
  `SET SESSION TRANSACTION ...`, and `SET SESSION/GLOBAL` no-ops for client
  startup probes.
- `SHOW VARIABLES [LIKE ...]`, `SHOW COLUMNS|FIELDS FROM table [LIKE ...]`,
  `SHOW WARNINGS|ERRORS`, `@@variable` reads, `information_schema.schemata`.

```bash
python -m mycelium_ext.connectors.sql --db ./vectors.npz --wire mysql --port 3306
python -m experiments.mysql_wire_receipt
# mysql wire: 9/9 passed, 0 failed
python -m experiments.mysql_prepared_receipt
# mysql prepared: 6/6 passed, 0 failed
```

`tests/test_mysql_pymysql.py` certifies the real PyMySQL client: startup, `SELECT VERSION()`,
parameterized reads and writes, `SHOW TABLES`, transactions, `ping()`, and the unknown-column
error code. `tests/test_mysql_connector.py` certifies MySQL Connector/Python with
`prepared=True`: prepared reads, writes, metadata, and system variables.
`tests/test_mysql_wire.py` checks the raw packet sequence, field list, prepared packets, binary
rows, error packets, and `RETURNING` rejection.

Still not implemented: compression, cursors (`COM_STMT_FETCH`), `COM_STMT_SEND_LONG_DATA`, full
`information_schema` / `SHOW VARIABLES` compatibility, and the `mysql` CLI startup probe. Those
are not required for the documented subset. Prepared statements are certified by MySQL
Connector/Python; PyMySQL does not use them.

## Transactions

Transactions are per wire connection. `BEGIN` (`START TRANSACTION`) opens one; `COMMIT` applies
each staged write as one `write_batch` WAL frame; `ROLLBACK` discards it. Reads on the same
connection see staged writes, including `INSERT`, `UPDATE`, `DELETE`, aggregates, and vector
ordering. Vector search in a transaction scans exact staged vectors, not an approximate lane.

`SAVEPOINT name`, `RELEASE [SAVEPOINT] name`, and `ROLLBACK TO [SAVEPOINT] name` savepoints work
inside the block. An error aborts; later statements fail with SQLSTATE `25P02` until `ROLLBACK`
or `ROLLBACK TO SAVEPOINT` recovers. `COMMIT` in an aborted transaction rolls back and returns
`ROLLBACK`.

HTTP `/v1/query` is stateless and rejects transaction statements with 400. Use
`/v1/collections/{name}/transaction` for one bounded write batch, or pgwire for multi-statement
transactions.

## Compatibility corpus

Each case may carry a `lane` tag. `semantics` (the default) means every engine lane must answer
identically: same rows, columns, error code, and message. `execution` marks a case that pins a
plan, scan shape, or cost, which another engine may choose differently; today those are the
`EXPLAIN` cases. The loader rejects any other value, and the receipt reports both counts, so a
future engine-lane matrix can require semantic parity and tolerate plan differences.

The committed PostgreSQL corpus is `sql/corpus/postgres/corpus.json`. It has 121 cases over one
deterministic fixture plus a second `tenants` table: projection, constants, `SHOW`, filters,
`IN`, `LIKE`, `BETWEEN`, `IS NULL`, boolean logic, ordering, `LIMIT`/`OFFSET`, standard paging,
`DISTINCT`, vector L2 and cosine order, aggregates, ordered-set aggregates, `GROUP BY`/`HAVING`,
grouping sets, `ROLLUP`, `CUBE`, inner/left/right/full/cross/self/`USING` joins, derived tables,
`LATERAL`, table functions, `ROWS FROM`, scalar and correlated subqueries, `IN`/`EXISTS`
subqueries, `ANY`/`ALL` subqueries, CTEs, `RETURNING`, `pg_catalog` views and helpers, writes,
transactions, savepoints, abort state, `EXPLAIN`, `EXPLAIN ANALYZE`, `ILIKE`, `DISTINCT ON`, `ON
CONFLICT`, `INSERT ... SELECT`, `VALUES` rows and expressions, `DEFAULT` in inserts, temporary
tables, locking clauses, views, set operations, recursive CTEs, DDL, index and column metadata,
window functions and named windows, aggregate `FILTER`, JSON operators, PostgreSQL arrays and
casts, interval arithmetic, and expected SQLSTATE failures.

`sql/corpus/mysql/corpus.json` holds 107 cases over the same fixture: backtick identifiers,
`LIMIT offset, count`, `?` parameters in reads and writes, `#` comments, backslash strings,
`CONCAT`/`IFNULL`, `SHOW TABLES`/`COLUMNS`/`VARIABLES`, `@@version_comment`, joins, subqueries,
CTEs, grouping, transactions and savepoints, `EXPLAIN`, JSON `->`/`->>`, windows and named
windows, `VALUES ROW(...)`, temporary tables, locking clauses, DDL, `ON DUPLICATE KEY UPDATE`,
`REPLACE INTO`, `INSERT IGNORE`, `AUTO_INCREMENT`, `INSERT ... SELECT`, `DEFAULT` in inserts,
views, set operations, recursive CTEs, `ANY`/`ALL` over subqueries, and explicit rejections for
`RETURNING`, `ILIKE`, `ON CONFLICT`, grouping sets, standard paging, and ordered-set aggregates.

`sql/corpus/sqlite/corpus.json` holds 69 cases over the same fixture: SQLite affinity,
`AUTOINCREMENT`, `WITHOUT ROWID`, `PRAGMA`, JSON1 operators, `GLOB`, `ON CONFLICT`, window
functions, `VALUES` rows and expressions, temporary tables, `DEFAULT` in inserts, DDL,
transactions and savepoints, and explicit rejections for unsupported PostgreSQL and MySQL forms,
including standard paging and ordered-set aggregates.

```bash
python -m experiments.sql_corpus
# postgres corpus: 121/121 passed, 0 failed
python -m experiments.sql_corpus --dialect mysql
# mysql corpus: 107/107 passed, 0 failed
python -m experiments.sql_corpus --dialect sqlite
# sqlite corpus: 69/69 passed, 0 failed
```

The count comes from the `cases` list in each `sql/corpus/<dialect>/corpus.json`. The commands
above run the files and write the three `labs/data/sql_corpus_*_receipt.json` receipts; copy
totals from those receipts when the corpus changes. `scripts/check_docs.py` reads the corpus
files and fails when an active Markdown page states a different total.

The runner writes `labs/data/sql_corpus_receipt.json`,
`labs/data/sql_corpus_mysql_receipt.json`, and `labs/data/sql_corpus_sqlite_receipt.json` with
the corpus SHA-256, per-case results, and failures.
`sql/corpus/{postgres,mysql,sqlite}/unsupported.json` records explicit non-goals and later
features (`row-values` is one: row values, `ROW_TO_JSON`, and target-list set-returning
functions are PostgreSQL-only; see
[../labs/PRD_SQL_ROW_VALUES.md](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_SQL_ROW_VALUES.md)).
`experiments/sql_conformance.py` validates those manifests, runs 15 shared cases on all three
dialects, and captures scan/vector `EXPLAIN` snapshots:

```bash
python -m experiments.sql_conformance
# postgres: 15/15 shared cases passed
# mysql: 15/15 shared cases passed
# sqlite: 15/15 shared cases passed
```

The same shared suite also ran live on PostgreSQL 17.12, MariaDB 11.8.9, and SQLite, and all 15 checks passed.
The dev extra includes `pg8000` and `pymysql`; `tests/test_pgwire_pg8000.py` certifies a real
Python Postgres driver over pgwire: connection startup, column descriptions, `SHOW`,
transactions, savepoints, rollback, error abort status, aggregates, and vector ordering.
`tests/test_mysql_pymysql.py` certifies PyMySQL over the MySQL wire, and `python -m
experiments.mysql_wire_receipt` writes `labs/data/mysql_wire_receipt.json` (9/9 cases).
Unsupported SQL is part of the corpus, so a new grammar feature must add a passing case and a
clear failure case.

## Filter fidelity

The executor pushes a `WHERE` conjunct into the payload index as a JSON filter so a scan visits
fewer keys, and exact and count shortcuts read that filtered key set directly. These paths are
sound only while the JSON filter answers exactly what the SQL predicate answers, so translation
stays exact, not merely narrow:

| SQL | Filter |
| --- | --- |
| `x = 1` | `{"x": 1}` |
| `x <> 1` | `{"$and": [{"x": {"$ne": null}}, {"x": {"$ne": 1}}]}` |
| `x IN (1, null)` | `{"x": {"$in": [1]}}` |
| `x IS NULL` | `{"$or": [{"x": null}, {"x": {"$exists": false}}]}` |
| `x IS NOT NULL` | `{"x": {"$ne": null}}` |
| `x = null`, `x <> null` | no pushdown |

Two rules follow from SQL three-valued logic. A comparison with `NULL` matches nothing, so it is
never pushed. A payload that never carried a field reads as `NULL`, while filter equality needs
the field present, so `IS NULL` matches both present-null and absent shapes. Anything the
translation cannot express exactly returns no filter and the row path answers instead.

`python -m experiments.sql_path_fuzz` generates statements over a table with nulls, absent
fields, and duplicates, runs each with every shortcut on and on the plain row path, and reports
disagreements; `tests/test_sql_path_fuzz.py` runs a bounded version in CI.

## Wire behavior

`mycelium_ext/connectors/sql/pgwire_server.py` implements:

- startup, `SSLRequest` refusal (`N`), trust authentication, parameter status,
  backend key data, and `ReadyForQuery`;
- simple query (`Q`);
- extended query: `Parse`, `Bind`, `Describe`, `Execute`, `Close`, `Sync`,
  `Flush`, `Terminate`;
- text-format parameters and results; binary formats fail closed;
- `RowDescription`, `DataRow`, `CommandComplete`, `EmptyQueryResponse`,
  `PortalSuspended`, `ParseComplete`, `BindComplete`, `CloseComplete`,
  `ParameterDescription`, `NoData`, and `ErrorResponse`.

`Execute` with a positive row limit returns `PortalSuspended` and resumes on the next `Execute`,
so a client can page a portal.

## Catalog and types

The key is `text`; the vector column is reported as `vector` in `information_schema` and sent as
JSON text on the wire. Payload scalars map to `boolean`, `bigint`, `double precision`, `json`,
and `text`. The catalog is a snapshot of the schema at server start. Without
`<database>.schema.json`, `Catalog.from_store()` samples up to 200 rows and infers payload
column types; add a field and restart to refresh an inferred column. Declared DDL (`CREATE
TABLE`, `ALTER TABLE ... ADD COLUMN`) updates the running catalog and writes
`<database>.schema.json`, read by the next `Catalog.from_store()` even when the collection is
empty. A malformed sidecar or one naming a different table fails closed.

A declared column the payload never carried reads as `NULL`, like explicit `null`, wherever
named: bare, alias-qualified (`x.n`), on a join, in a `DELETE`/`UPDATE` predicate, and in
`RETURNING`. A write stores only the fields the row had plus assignments, so `UPDATE` never
materializes a `NULL` the row never held. An undeclared name still fails with `42703`.

## Safety

- `INSERT`, `UPDATE`, `DELETE`, and DDL are enabled by default; `--read-only`
  rejects them with SQLSTATE `25006`. DDL shares the write guard and fails inside
  a transaction with SQLSTATE `0A000`.
- Writes autocommit under the Mycelium single-writer lock. There is no rollback
  after a multi-row statement starts writing. `SET autocommit` is a no-op; use
  explicit `BEGIN`/`COMMIT`/`ROLLBACK` for session transactions.
- `GLOB` uses the greedy `LIKE` matcher shape: `*`, `?`, `[...]` classes, `^`
  negation, a leading `]` literal, and an unterminated class matching nothing.
  It is case-sensitive and ignores collations.
- `LIKE` uses a wildcard matcher, not a backtracking regex: `%` and `_` are the
  only wildcards. `ESCAPE` is supported; PostgreSQL and MySQL also default to
  backslash. Literal patterns and `%`-only patterns use a string-search fast
  path; `_` and explicit escapes use the general matcher. A PostgreSQL pattern
  ending with the escape character raises SQLSTATE `22025`; SQLite and MySQL
  return false.
- `CAST(... AS BLOB)` and `CAST(... AS BYTEA)` return bytes; text encodes as
  UTF-8 and other values use their text representation.
- Authentication is trust-only; bind to `127.0.0.1` or a trusted network and
  never expose this port to the public internet.
- The server has no TLS; use a local proxy if transport encryption is required.
- The parser rejects unknown syntax instead of guessing; unknown tables,
  columns, functions, and codecs fail closed.

## Planner and performance

`mycelium_ext/adapters/sql/planner.py` chooses one of three strategies:

- **vector_search**: a single `ORDER BY embedding <-> query LIMIT n` runs through
  `MyceliumDB.search_with_budget()` with the configured index, source (`vectors`
  or `codes`), candidate count, and budget. The SQL predicate is translated into
  the payload filter and pushed into the search; a final SQL predicate pass
  guards the result.
- **vector_join**: the same vector order plus a two-table `INNER` or `LEFT` join
  where the left side drives. The driving table returns `OFFSET + LIMIT` rows
  from the vector index and only those rows are joined, so neither side is
  materialized. The right side must be unique on its join keys (whole primary
  key, single or composite), making the first `OFFSET + LIMIT` joined rows a
  prefix of the driving vector order. Rows from another table are dropped because
  every declared table shares one store; a store-wide search deepens until the
  table's top-k is complete. The right side is probed by the driving rows' join
  keys, not materialized: a primary-key join column reads storage keys, other
  columns use a chunked `$in`/`$or` payload filter, and a right side of at most
  10,000 rows still uses one indexed scan. The search deepens in doubling steps
  when the right side has no match, so a `LEFT` join can drop rows without
  starving the result. Driving-side predicates push into the search, other-side
  predicates stay on the right-side probe, and a predicate spanning both sides
  falls back to the scan join. Descending order, non-L2 metrics, joins over
  subqueries or CTEs, right and full joins, join keys covering only part of a
  composite primary key, and non-unique right sides also fall back to the exact
  scan join.
- **scan**: everything else uses `MyceliumDB.scan()`. A supported predicate is
  pushed into the payload index; otherwise the exact SQL predicate runs after
  the scan. Payload and multi-key ordering stay on this path. The scan reads
  vector payloads only when the select list, predicate, grouping, or ordering
  references the vector column.

A primary key is the storage key, so an `=` or `IN` predicate on it reads named keys instead of
scanning; the key is not in the payload and the payload index cannot serve it. A composite key
works the same way once every key column is constrained by an equality or `IN` list; the product
of those lists is the key set read. A `NULL` candidate contributes no key, and a predicate
constraining only part of a composite key still scans. A constant `IN` list is folded once per
statement, so a 1,000-value list is a set lookup per row, not 1,000 comparisons. Folding
adapters such as the MySQL collation keep the per-candidate comparison so case-insensitive
matches stay correct.

A predicate that constrains only the *leading* key columns reads a key range. The storage key is
the encoded key array, so a constrained leading prefix is contiguous: `WHERE sku = ?` on `(sku,
region)` seeks the range and leaves `region` to the exact predicate. A folding adapter keeps the
scan when a leading column is text because the range compares bytes (MySQL text keys fall back;
integer keys still probe).

A `LIMIT` reaches the scan only when one scanned row is one output row. When `DISTINCT`, `GROUP
BY`, `HAVING`, a window frame, a set operation, or an aggregate can change the count, the scan
reads every match and counts afterwards. A plain projection stops after `offset + limit`
matches. An `ORDER BY` on the single primary-key column is scan order in either direction, so
the page walks from the start or end without a sort; a multi-column, expression, or `NULLS
FIRST/LAST` order reads every match and sorts.

`SELECT DISTINCT` also stops at `offset + limit` distinct projections when there is no grouping,
aggregate, window, set operation, or `DISTINCT ON`, the scan applies the whole predicate, and
the order is absent or key order. It reads in growing pages of 256 rows; an unpushable predicate
or projected-column sort still reads every match.

A case-sensitive `LIKE 'literal%'` on a text key column is the same range, and a wildcard-free
pattern is an exact key. Only a literal head can be a range: `'%literal'`, `'literal%d'`, `_`,
an `ESCAPE` clause, and every folding dialect (SQLite, MySQL) keep the scan. Since a pattern has
no width bound, the executor counts each range with a key bisect and keeps the scan once ranges
cover more than half the table.

SQLite's case-sensitive `GLOB 'literal*'` is the same range on a dialect whose `LIKE` folds, and
a wildcard-free `GLOB` is an exact key. `?`, `[`, or `*` before the end keeps the scan. `GLOB`
is SQLite-only; PostgreSQL and MySQL reject it as a syntax error.

A comparison on a *one-column* text key is also a range, and the one case where a range bound is
exact. The storage key is the value's own bytes, so value order is storage order: `WHERE id >
'k500'`, `>=`, `<`, `<=`, and `BETWEEN` seek the range, an exclusive bound is the value followed
by NUL, and two bounds on the same column intersect. A composite key encodes a typed JSON array
and any other key type is coerced to text, so neither keeps value order and both scan; thus
`WHERE sku > 's5'` on `(sku, region)` and `WHERE n > 10` on an integer key are scans. A folding
adapter also keeps the scan because it compares text case-insensitively. A range read walks
returned rows and declines past a quarter of the table (`MAX_KEY_RANGE_FRACTION`), where paging
costs more than one scan pass.

`ORDER BY <key> LIMIT n` on that range reads only the page: the first `OFFSET + LIMIT` rows of
the range, or the same page from the other end for `DESC`. `GROUP BY`, `DISTINCT`, an aggregate,
or a different order reads the whole range first. A bounded read is not subject to the
quarter-table limit.

The rest of the predicate over that range pushes into the read when it translates to a payload
filter. `_split_key_bounds` separates bounds from residual conjuncts, and the residual becomes
one JSON filter for `db.scan(where=...)`, so `LIMIT` counts matches rather than keys. A residual
that cannot be expressed exactly (`LIKE`, a pattern, a folding dialect's text, a SQLite ordered
comparison) reads the whole range, and the exact SQL predicate still runs over returned rows.

`SELECT count(*)` never needs rows. Two shortcuts cover it when the statement is one `count`
with no `GROUP BY`, `HAVING`, `DISTINCT`, `ORDER BY`, `LIMIT`, `OFFSET`, CTE, or set operation,
and the argument is `*`, literal `1`, or a primary-key column. Bounds on the one key column
count the key range directly (the quarter-table limit does not apply because the range is never
walked); a payload predicate counts the index's match set when that plan is exact. Both count
only the queried table's keys. Both shortcuts decline inside a transaction so `count(*)` sees
staged rows.

A count over a key range also carries the residual: bounds become the range and the rest becomes
the payload filter; an untranslatable residual keeps the range read. A `BETWEEN` count on a
payload column answers from the ordered payload index's cached sorted window list by bisection;
any index mutation drops the cache. Report: `labs/reports/T349_SQL_WRITE_COUNT_FLOOR.md`.

A single-row `INSERT` listing every column once and binding only positional parameters skips the
general row loop: `_insert_fast_plan()` pre-binds the key slot, vector slot, coercers, and NOT
NULL names per statement shape, and `_insert_fast()` builds the payload from `params` before one
`put()`. A defaulted column, conflict clause, `RETURNING`, trigger, foreign key, composite key,
literal, or `NULL` key on an autoincrement table keeps the general path. Report:
`labs/reports/T350_SQL_INSERT_ROW_PLAN.md`.

Write throughput uses `auto_flush=False` (the SQL engine's WAL journal sets that mode); default
`auto_flush=True` writes a full snapshot after every statement. At 20,000 rows and `fsync=True`,
a point insert costs about 1,069 us instead of about 75 us with WAL on and no flush. That
durability model is unchanged. For throughput, open with `auto_flush=False`, keep WAL enabled,
or use an explicit transaction and accept that a crash before commit loses uncommitted work.
Point delete marks its dense row position dead in O(1); dense reads, index builds, and snapshots
compact dead rows once in original row order.

The key probe chunks at `MAX_IN_KEY_VALUES` (10,000) keys, and the exact SQL predicate still
runs over returned rows. Above 1,000 values the executor compares key count with table row count
and stops probing past a quarter of it (`MAX_KEY_PROBE_FRACTION`). A `NOT IN` complement keeps
the scan. An `ORDER BY` on one payload column with `LIMIT` reads its page from the column's
sorted `(value, key)` list; ties keep key order in both directions, `NULL` placement follows the
dialect, and a whole-table page, second order key, expression, folded text column, or inexact
filter keeps the sort. `SELECT DISTINCT col ... ORDER BY col` reads distinct values from the
index; without `ORDER BY`, a multi-column `DISTINCT`, or the key or vector column, it keeps the
scan. The primary key may be the second `ORDER BY` item; an integer key, non-key second item, or
second `NULLS` clause keeps the sort. A range on the ordering column starts the page at its
first match; a comparison on another column, `$or`, `$ne`, `$in`, `$exists`, a bool, or a
wrong-type bound keeps the candidate path. `EXPLAIN` reports `estimated_candidates` as a bound:
the smallest child count for `$and` and the sum for `$or`.

`UPDATE ... FROM` and `DELETE ... USING` match through an equality index: target- source
equality conjuncts bucket the source once, and each target row tests only its bucket while the
exact predicate guards every candidate. Without an equality pair the cartesian path fails fast
above 1,000,000 target x source pairs with `54000`. `UPDATE ... FROM` is PostgreSQL and SQLite;
`DELETE ... USING` is PostgreSQL-only.

Inline literals use a literal-free shape key plus values in order: `literal_shape()` scans once,
and `rebind_literals()` rebuilds the parsed tree per call, so a run of `INSERT ... VALUES`
parses once. A shape caches only when literal order and types agree with the text scan; folded,
reordered, or dropped literals, comments, quoted identifiers, dollar quotes, named parameters,
and backslash escapes keep the exact-text path. Bound parameters were already cached. A payload
index is built once a range needs it, and `build_payload_index()` or `CREATE INDEX` persists it
to skip the build on reopen.

Single-row `INSERT` and `UPDATE` stage through one owned write-batch path that validates,
clones, and type-checks public batches; the plan's zero vector is copied per row. WAL encoding
uses cached `struct` packing for small vectors and a compiled flat-JSON writer that falls back
to `json.dumps` for nesting, non-string keys, and non-finite floats, so the fast lane reproduces
canonical bytes. A repeated multi-row shape reads each row's parameter slice from one descriptor
and still checks every row before writing.

A single-table `SELECT` whose only predicate is `primary_key = <literal|param>` compiles once
per statement shape: replay reads the storage key, builds the row, and projects. Joins, CTEs,
views, aggregates, windows, `DISTINCT`, `ORDER BY`, composite keys, multi-conjunct predicates,
and a non-literal right side stay general; DDL or a moved column list drops the plan. The
predicate is re-checked only when the bound type differs from the declared key type; an exact
type match makes the storage key the predicate, while coercing forms (SQLite affinity, `id = 5`
against a `TEXT` key) still evaluate it. Literals key by value node, so one statement's literal
plan never answers another's. Tests: `tests/test_sql_point_read.py`; report:
`labs/reports/T368_SQL_COMPARATIVE_PASS2.md`.

A point `UPDATE` reuses that rule: `UPDATE t SET ... WHERE primary_key = <literal|param>`
resolves its row from the storage key and uses the exact match as predicate. The fast path needs
an unqualified reference, one equality, one primary-key column, and a literal or bound value
whose Python type is the declared key type; coercing values, floats, nulls, composite keys,
qualified references, and wider trees stay general. Experiments: `python -m
experiments.sql_read_write_floor` and `python -m experiments.sql_point_update`; reports:
`labs/reports/T341_SQL_READ_WRITE_FLOOR.md`, `labs/reports/T394_SQL_POINT_UPDATE.md`; tests:
`tests/test_sql_point_update.py`.

A windowed exact count stays linear in its matches: `count(*) WHERE price BETWEEN ? AND ?` on a
prefixed table filters every entry in the value slice by storage-key prefix. A prefix window
covering the whole store cannot change a count, but deciding coverage needs the store's ordered
key list and a count must not touch it; the fix belongs in a key-sorted view inside
`PayloadIndex`.

## Serving a portable snapshot

`python -m mycelium_ext.connectors.sql --portable --db SNAPSHOT.myc` serves a portable
`MYCS3`/`MYCS4` snapshot in place. `--portable` implies `--read-only`, so writes and DDL answer
`25006`. `mycelium serve-http SNAPSHOT.myc --portable` is the same door over the JSON API, and
`/health` reports `portable: true` (T318-SQL-45K78). `--workers` and `--warm-index` are refused
with `--portable`: the replica cluster needs a writable snapshot, and a portable index is
rebuilt on open.

Both wire doors serve the artifact read-only by construction (T324-SQL-0MMY0). `pg8000` and
`pymysql` run the same checks in `tests/test_sql_portable_wire.py`: `SELECT`, `SHOW`, and the
catalog read the snapshot; a write or DDL is refused; the artifact's SHA-256 is unchanged; and
no `.wal`, `.lock`, or delta file appears beside it. pgwire answers SQLSTATE `25006`; the MySQL
door maps it to `1290` (`ER_OPTION_PREVENTS_STATEMENT`, the code a `--read-only` MySQL server
sends), where it previously fell through to `1105`.

The shared `/srv` fixture `srv/rust/tests/fixtures/corpus.mycs3` is also a SQL oracle:
`tests/test_srv_fixture_sql.py` requires a `WHERE` clause and the JSON filter language the
sidecar `search` takes to select the same keys on those bytes, for `=`, `<>`, `>`, `>=`, `<`,
`<=`, `IN`, `AND`, and `OR` (T319-SQL-S2FQQ).

`ATTACH DATABASE '<path>' AS <schema>` also accepts a portable `MYCS3`/`MYCS4` artifact. The
attached schema is read-only, so a write answers `0A000`, and the artifact is never modified;
one session can join local rows with a shipped snapshot (T320-SQL-3TGG5). A prefix range costs a
seek per value tuple, about a dozen scanned rows, so it declines past a sixteenth of the table
(`MAX_KEY_PREFIX_FRACTION`). On 36,000 rows a composite equality falls from 167 ms to 0.26 ms, a
leading equality from 161 ms to 0.29 ms, and a list covering the table stays at the scan's own
cost. On a 12,000-row single text key an 8% range falls from 40 ms to 4.2 ms, a 100-row page
from 52 ms to 0.7 ms, a 25% range from 40 ms to 12.3 ms, and a half or full range stays at the
scan's own cost.

Parsing a literal-heavy statement is a measurable share of a bulk load, so the tokenizer and
cursor have fast paths. Comment prefixes are checked only for a character that can start one;
multi-character operators dispatch by first character instead of being tried in sequence;
identifiers, numbers, and a string literal with no `''` escape scan with one regex or
`str.find`, not a per-character loop. A literal followed by `,` or `)` skips the expression
precedence ladder, and a constant `IN` list folds once. The token stream, the dialect
differences (MySQL backslash escapes and `#` comments, SQLite `?` parameters), and the error for
an unconsumed character are pinned by `tests/test_sql_tokenizer.py`.

Unsupported vector forms fail over to an exact scan and the plan records why:
`metric_not_indexed`, `descending_vector_order`, `no_limit`, or `zero_limit`. A predicate that
cannot be translated records `where_not_pushable`. MySQL text comparisons use a case-insensitive
collation, so the adapter evaluates string predicates after the scan instead of using the
byte-ordered payload index. The planner never silently returns an approximate answer.

A predicate that does not translate whole still narrows the scan. The planner splits the
top-level `AND` tree, translates each conjunct, and keeps the ones that translate as
`where_partial`, so `WHERE tenant = 't1' AND lower(title) = 'alpha'` reads `tenant` candidates
then applies the whole predicate to every row. Partial is a separate plan field, not a flag on
`where`: `where` is the only field that stands in for the predicate, so a reader that ignores
`where_partial` falls back to a correct full scan instead of trusting a superset. An `OR` is one
conjunct and is never split because dropping a branch would be wrong. The candidates must at
least halve the scan; below that the plain ordered scan is cheaper, so the plan keeps the full
scan. Counts, aggregates, `DISTINCT` stops, and index fast paths are left off a partial plan
because they read a filter as the predicate, and a superset would over-count. A join side
predicate takes the same split in its collection scan, where each row is still checked.

`EXPLAIN` shows the chosen strategy, index, source, pushed filter, `k`, limit, offset, estimated
candidates, budget, and fallback. A join plan reports a `nested_loop` node, or `vector_join`
with driving table, other alias, join kind, and `k` when the vector index applies; `EXPLAIN
QUERY PLAN` renders the latter as `SEARCH <table> USING INDEX <index>`. `EXPLAIN ANALYZE` adds
actual rows, latency, command tag, and the `SearchExplain` record from the budgeted search.
Join-side predicates the planner can translate use the payload index before the join; the SQL
predicate still runs as an exact guard, and unsupported predicates fall back to scan. A bounded
equi-join also uses distinct values from a filtered side as an `$in` candidate filter on the
other side's payload index; full joins, composite keys, and unsupported key types still
materialize the side.

The `--budget` server flag accepts the same JSON as the Python `SearchBudget`. For example:

```bash
python -m mycelium_ext.connectors.sql --db ./vectors.npz \
  --budget '{"max_candidates":256,"bytes_budget":4096,"recall_target":0.95}'
```

The `--calibration` server flag accepts a `mycelium-search-perf@1` receipt from
`experiments/search_perf.py`. A vector `ORDER BY` query then uses the measured `nprobe` and
candidate count instead of the index defaults, and `EXPLAIN ANALYZE` reports the estimated
recall. `Engine(calibration=...)` and `sql.embedded` accept the same receipt, and
`Engine.fork()` keeps it. A receipt whose index or dimension does not match a database is
ignored for that database, so one catalog may mix calibrated and uncalibrated stores; the HTTP
server still validates its receipt against the primary database at startup.

A calibrated plan needs the vector index, so it does not apply to a search that runs on the
payload-index key path, and it does not apply inside a transaction: a transaction reads its
staged rows through an exact overlay scan, which reports `fallback: "transaction_scan"` and
recall `1.0`. A client that opens a transaction per statement, which most DBAPI drivers do by
default, therefore sees exact scans until it commits or turns autocommit on.

`labs/data/sql_calibration_t275_60jf7.json` is a measured receipt for a 20k x 64D clustered
synthetic corpus (32 clusters, noise 0.35, `nlist` 32, 71 plans, chosen `nprobe` 2 at recall 1.0
for a 0.99 target). It was produced by:

```bash
python -m experiments.search_perf --corpus synthetic --count 20000 --dim 64 \
  --queries 100 --index e8ivf --recall-target 0.99 \
  --out labs/data/sql_calibration_t275_60jf7.json
```

The executor (T231) caches table key order until the next write, builds scan rows from payloads,
skips vector copies on join sides, and uses hash-bucket join counts plus fast count, group, and
join aggregate paths. Qualified columns resolve across joins and CTE joins; duplicate bare
columns raise `42702`. In the T231 probe on 50k rows at d8, a 25M-match join measured about 182
ms, its count about 194 ms, an aggregate about 60 ms, and an ordered top-10 about 43 ms. T249
extends the join-key filter to a filtered right side: on 50k rows at d8, `WHERE b.n = 123` falls
from 46.26 to 6.94 ms and its count from 28.47 to 5.50 ms. T274 probes a primary-key join column
by storage key and chunks a payload join column, so a wide filtered side no longer materializes
the other side: 50k rows against 200k tenant rows, `WHERE d.n < 25000`, a materializing join
falls from 1,758 to 226 ms and its count from 703 to 128 ms; a 100-row filter falls from 1,548
to 1.85 ms and its count from 571 to 0.74 ms.

Flat scans still materialize matching rows; ANN indexes avoid that for a bounded top-k vector
query. The vector join extends that to a two-table join: on 50k x 64D with 100 tenants, inner
and left join top-10 measure about 1.0 ms where the scan join exceeds the 1M-row join cap
(`54000`). At runnable sizes, 2k/5k/10k rows measure 0.63/0.68/0.97 ms against
33.44/83.86/171.34 ms (53x/123x/177x), with identical rows. Open SQL work is narrower: `NOT IN`
over a key and lists over `MAX_IN_KEY_VALUES` still scan, and the MySQL text-key prefix path
waits behind collation folding. `min(col)` and `max(col)` answer from key order or a loaded
payload index (T302-SQL-5APA3): on 100k rows `min(n)` falls from 353.8 ms to 0.035 ms and
`min(n) WHERE s = 's7'` from 12.7 ms to 0.107 ms, with identical answers. `GROUP BY` counts and
`count(DISTINCT col)` read the payload index's posting lengths (T305-SQL-WXK5N), in the same row
order; a filtered group, another aggregate, `HAVING`, or `ORDER BY` keeps the row path. `sum`,
`avg`, `min`, and `max` share one index pass (T306-SQL-Z8E5X). The live SQL frame in [Mycelium
docs live measurements](/mycelium/#live-measurements) carries current 100k-row timings from
`labs/data/sql_index_counts_t305.json`. Sums and averages need integer values, and MySQL's
four-decimal integer average is preserved. A float column keeps the row path on purpose: `sum`
over floats depends on row order, PostgreSQL and MySQL accumulate naively, and the index can
only offer `value x count`, a different expression. A correctly rounded sum would be
order-independent and about 25x faster, but would move every float total by an ulp or two away
from the target engines. That is a compatibility decision, not a performance patch.

Grouped aggregates over one table read column views of the payloads (T333-SQL-ENYQ0). The store
keeps, per revision, a mask per table prefix, a float64 view and coded int32 view per field, and
the id-to-key-order rank map, all filled in one pass and dropped by the next write. One table,
`GROUP BY` over plain columns, `count`/`sum`/`avg`/`min`/`max` over one column, a pushed payload
filter, `ORDER BY` a select position, and `LIMIT`/`OFFSET` then answer from a mask and array
reductions, in the same group order and `NULL` rules as the row path. `HAVING`, `DISTINCT`
aggregates, CTEs, set operations, windows, a MySQL text group key, a payload key spelled two
ways, a non-scalar value, and a store over 4,000,000 rows keep the row path; a transaction has
no views, so staged rows stay exact. Float sums accumulate in store id order, the grouped row
path's order, so answers are identical rather than merely close, and stay naive accumulation
rather than a correctly rounded sum. On 100,000 rows and 20 groups, `sum(n)` falls from 38.1 to
1.18 ms, `min`/`max` from 46.5 to 1.75 ms, the five-aggregate shape from 44.2 to 2.82 ms, a
group count from 6.1 to 0.93 ms, and `count(*) WHERE n > 500 GROUP BY s ORDER BY s LIMIT 5` from
17.0 to 0.39 ms; on a 50,000-row declared SQLite table the float group-by falls from 46.1 to
0.54 ms. Receipts: `labs/data/sql_group_index_100k_t333.json`,
`labs/data/sql_filtered_agg_50k_t333.json`. A descending key-ordered `LIMIT` reads one page
(T296-SQL-MYVJM), and `DISTINCT ... LIMIT` stops once full (T297-SQL-PHASF); both followed T294.

A grouped *join* aggregate reads the same views (T339-SQL-71BJ3). When both sides are declared
tables in one store, the join is an `ON a.x = b.y` equality, the right side is unique on that
key, and every select item is a group column or `count`/`sum`/`avg`/`min`/`max` over columns,
literals, and `+ - *`, the answer is a mask per side, a match array from right key codes into
left key codes, and the same array reductions. A join key that is a table's primary key reads
from storage keys, because a declared table keeps that column out of the payload. `LEFT`/`RIGHT`
joins, `HAVING`, `DISTINCT`, windows, extra `ON` predicates, a duplicate right key, a filter
spanning both sides, and MySQL text group keys keep the row path. On 100,000 rows and 20
categories the filtered grouped join falls from 91.6 to 0.71 ms, the unfiltered one from 1,086.5
to 2.06 ms, and a `sum(a.price * b.weight)` from 1,476.6 to 2.47 ms. A float total here
accumulates in store id order while the row join uses scan order, so totals can differ in the
last digits; counts, `min`, `max`, and integer sums are exact. The row cap now counts matched
rows, not pairs, so a fact table joined to a small dimension table no longer fails at `54000`
while keyed output is small. Receipt: `labs/data/sql_join_columns_t339.json`.

## Tests

```bash
python -m pytest -q tests/test_sql_engine.py tests/test_sql_c4.py tests/test_sql_corpus.py tests/test_sql_dialects.py tests/test_sql_migration.py tests/test_sql_pgwire.py tests/test_sql_planner.py tests/test_sql_vector_join.py tests/test_mysql_wire.py tests/test_mysql_pymysql.py
```

Wire tests drive startup, SSL refusal, simple reads/writes, extended queries with portal
suspension, MySQL packet sequencing, text result sets, error packets, and multi-statement status
flags over raw bytes. A local `psycopg` 3.3 smoke (not a dependency) also returned typed rows
for simple and parameterized queries; PyMySQL is the real MySQL client in the dev test lane.

## Stage 2

Stage 2 is a **PostgREST-style HTTP read slice**. `GET /rest/v1/{table}` uses the same `Engine`,
`Catalog`, and result types as SQL, with `select`,
`eq`/`neq`/`gt`/`gte`/`lt`/`lte`/`like`/`ilike` filters, `in.(...)`, `is.null|true|false`,
`not.`, `order`, `limit` (at most 1000), and `offset`; errors use the PostgREST envelope.
Contract and limits are in [POSTGREST.md](/mycelium/postgrest). Supabase Auth, RLS, Realtime,
Storage, and client library parity remain deferred. [HTTP_API.md](/mycelium/http-api) is a
separate surface, not the PostgREST contract. Do not add a second SQL parser or storage path for
HTTP: dialect adapters in `mycelium_ext/adapters/sql/dialect.py` configure the shared tokenizer
and parser without forking the engine.

## SQLite/D1 lane

SQLite and Cloudflare D1 are an active lane alongside PostgreSQL and MySQL, not part of the
MySQL adapter. `sql.embedded` is the in-process SQLite surface; `sql.d1_http` is the remote D1
surface. The SQLite dialect implements the committed corpus:

- `sql/corpus/sqlite/corpus.json` - 69 executable cases;
- `sql/corpus/sqlite/planned.json` - no planned features;
- `sql/corpus/sqlite/unsupported.json` - 10 unsupported entries;
- `labs/data/sql_corpus_sqlite_receipt.json` - 69/69 corpus pass;
- `labs/data/sqlite_corpus_plan.json` - plan receipt with `next_gate: done`.

`python -m experiments.sql_corpus --dialect sqlite` runs it. A step may use `{extra:<name>}` for
the temporary file of an `extra_tables` entry, giving the `ATTACH DATABASE` case a second
snapshot. The dialect enables `?`, `?NNN`, `:name`/`@name`/`$name` parameters, `/* */` comments,
`LIMIT offset, count`, `LIMIT -1` as unlimited, `RETURNING`, ASCII case-insensitive `LIKE`,
`CASE`, `typeof()`, `sqlite_version()`, `ifnull()`, `INSERT OR REPLACE`, `INSERT OR IGNORE`, and
`ON CONFLICT DO NOTHING|UPDATE` with `excluded.*`. `ON CONFLICT` targets must be the primary
key. `NULL` sorts first ascending, as in SQLite.

DDL is shared by all three dialects. A table needs one or more text or integer primary-key
columns and an optional vector column; `NOT NULL` is enforced for declared columns.
`<database>.schema.json` stores the schema, so an empty table survives reopen; the sidecar is
outside the snapshot, so copy it with the database when moving or backing up. `CREATE TABLE`
adopts an inferred schema on an existing collection; a later duplicate fails with SQLSTATE
`42P07`. `DROP TABLE` deletes its rows and writes the sidecar, so it stays gone after reopen.
DDL inside a transaction fails with SQLSTATE `0A000`.

Schema version 3 stores a `tables` list: the original `documents` table keeps prefix `""`, and a
new table `notes` uses `"notes\x1f"`. The separator is reserved in the unprefixed table, and a
key containing it fails with `22023`. A vectorless table stores a hidden zero vector because
every record has one; `SELECT *` does not expose it. Versions 1 and 2 still load as single-key
tables; a missing `key_columns` means `[key]`, so storage keys do not change.

SQ3 adds the SQLite catalog and connection state. `sqlite_master` and `sqlite_schema` expose
catalog tables and implicit `<table>_pkey` indexes; extra read-only collections are absent from
the main catalog. `rowid` maps to the primary key for explicit references but not `SELECT *`.
`last_insert_rowid()` returns the connection's last written key; `changes()` returns the last
write's affected-row count. Read-only PRAGMAs: `table_info`, `index_list`, `database_list`,
`table_xinfo`, `foreign_keys`, `journal_mode`, `synchronous`, `user_version`, `schema_version`,
`application_id`, `page_size`, `page_count`, `freelist_count`, `encoding`, `integrity_check`,
`compile_options`; `table_info`/`index_list` return no rows for a missing table. Write-side
setters cover `user_version`, `application_id`, `journal_mode`, `synchronous`, and
`foreign_keys`; other `PRAGMA` names fail closed with `0A000`.

SQ4 adds the D1-style HTTP surface in `mycelium_ext/connectors/http_api_server.py`. `POST
/query` and `POST /execute` always use SQLite grammar, accept `{"sql": "...", "params": [...]}`,
and return the D1 envelope `{"success", "errors", "messages", "result"}` with `results` objects
and `meta` (`changed_db`, `changes`, `last_row_id`, `rows_read`, `rows_written`, `size_after`,
timing). `/d1/query`, `/d1/execute`, `/v1/d1/query`, and `/v1/d1/execute` alias them. Endpoints
reuse the `Engine` and `Catalog` from `/v1/query`, reject transaction statements and
`ATTACH`/`DETACH`, and report `last_row_id` as the written key string. A JSON array body is a D1
batch of up to 100 statements: SQ7 runs it in one transaction (later statements see earlier
writes), accepts DDL only as a single statement (a DDL batch fails with HTTP `400` and code
`22023`), and forks the server engine while keeping connection-local PRAGMA settings. The D1
receipt is 16/16.

SQ5 adds SQLite dynamic type affinity in `mycelium_ext/adapters/sql/sqlite/affinity.py`:
INTEGER, REAL, TEXT, BLOB, and NUMERIC rules, lossless integer conversion, and text that stays
text when not numeric. The declared type persists in `<database>.schema.json` (so `VARCHAR(255)`
and `DECIMAL(10,2)` appear in `PRAGMA table_info`); comparisons apply affinity and order mixed
storage classes as SQLite does, and ordered range predicates fall back to an exact scan.
`EXPLAIN QUERY PLAN` returns the SQLite `id`, `parent`, `notused`, and `detail` columns;
`RETURNING` covers `INSERT`, `UPDATE`, and `DELETE`.

SQ8 adds read-only views. `CREATE VIEW [IF NOT EXISTS] name [(column, ...)] AS SELECT ...`
stores the query in the schema sidecar and supports nested views, set operations, and recursive
CTEs. `DROP VIEW [IF EXISTS]` removes it. A circular view fails closed and views cannot be write
targets. SQLite returns a `type = 'view'` row from `sqlite_master`/`sqlite_schema`, keeps
`CREATE TEMP VIEW` in memory, and rejects view DDL in a D1 batch. T230 extends the same view
store to PostgreSQL and MySQL, exposing views as `VIEW` rows in `information_schema.tables`.

SQ9 adds single-statement triggers: `CREATE TRIGGER [IF NOT EXISTS] name [BEFORE|AFTER]
{INSERT|UPDATE|DELETE} ON table [FOR EACH ROW] [WHEN ...] BEGIN <one INSERT, UPDATE, DELETE, or
SELECT>; END` stores the definition in the sidecar, returns a `type = 'trigger'` row from
`sqlite_master`, and supports `NEW`/`OLD` references. `DROP TRIGGER [IF EXISTS]` removes it.
Triggers do not recursively invoke themselves; a `CREATE TEMP TRIGGER` stays in memory. D1
accepts trigger DDL as a single statement and rejects it in a batch.

SQ10 adds the in-process `sql.embedded` connector: it opens a `MyceliumDB`, builds the shared
`Catalog` and `Engine`, and exposes `execute`, `query`, `begin`, `commit`, `rollback`, and
`transaction()` without HTTP. It shares the schema, views, triggers, transactions, and
one-writer lock, and never reads or writes a SQLite file. `sqlite` aliases `sql.embedded`; `d1`
remains the HTTP surface.

```python
from mycelium_ext.connectors import get_connector
with get_connector("embedded").connect("vectors.npz", dim=8) as sql:
    sql.execute("CREATE TABLE documents (id TEXT PRIMARY KEY, embedding BLOB)")
    sql.execute("INSERT INTO documents (id, embedding) VALUES ('a', '[1,0,0,0,0,0,0,0]')")
    print(sql.query("SELECT id FROM documents").rows)
```

`connect()` requires `dim` only when creating a database. A read-only session uses
`readonly=True` and still rejects writes through the engine.

SQ11 adds `ATTACH DATABASE` over another Mycelium snapshot; SQ19 makes it writable.

```sql
ATTACH DATABASE 'other.npz' AS other;
SELECT d.id, o.name FROM documents AS d
JOIN other.documents AS o ON d.id = o.id;
PRAGMA database_list;
SELECT type, name FROM other.sqlite_master;
DETACH DATABASE other;
```

`PRAGMA table_info(other.documents)` and `other.sqlite_master` resolve in the attached schema.
The path must be a Mycelium snapshot; `.sqlite`/`.sqlite3` paths, the primary path, reserved
schema names, duplicate schema names, and missing or invalid files fail closed. D1 and the
stateless HTTP query endpoint reject `ATTACH`; use the in-process connector. Attached views and
triggers are rejected with `0A000` rather than resolved against the wrong catalog. Attached
handles close on `DETACH` and session close.

SQ12 adds durable documented `PRAGMA` setters:

```sql
PRAGMA user_version = 7;
PRAGMA application_id = 12345;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
```

`user_version`, `application_id`, and `journal_mode` persist in `<database>.pragma.json` across
reopen. Setters validate inputs, return the new `journal_mode` row, and reject read-only stores
(`25006`), transactions (`0A000`), and attached schemas (`0A000`). `synchronous` and
`foreign_keys` are connection-local, matching SQLite. `synchronous` is held per engine, but the
underlying `store.fsync` switch is shared per database, so two engines do not get independent
fsync policies. `schema_version` and other catalog PRAGMAs stay read-only. `PRAGMA
legacy_alter_table` and `PRAGMA recursive_triggers` are connection-local and accept `0`/`1` or
`ON`/`OFF`: `legacy_alter_table=ON` updates the table, foreign-key parents, and trigger `ON`
targets on rename but leaves view and trigger bodies unchanged (`OFF` rewrites them);
`recursive_triggers` defaults to `0` (no re-entry) and `1` allows recursive and cross-trigger
re-entry up to the engine depth limit.

SQ13-SQ16 make the settings functional:

- `synchronous = OFF|NORMAL|FULL|EXTRA` maps to `store.fsync`. `OFF` requires
  `MYCELIUM_SQL_ALLOW_UNSAFE_FSYNC=1`; `NORMAL` is conservative because Mycelium
  has one durability switch.
- `journal_mode = wal` keeps the append/replay WAL and disables snapshot-on-
  write. `delete`, `memory`, and `off` flush and remove the WAL; `truncate` and
  `persist` flush and leave a zero-byte WAL marker. All non-`wal` modes use
  atomic snapshot-on-write.
- Foreign-key DDL is parsed, persisted, and enforced on `INSERT`, `UPDATE`, and
  `DELETE`. `PRAGMA foreign_key_list(table)` returns SQLite-shaped rows;
  `PRAGMA foreign_key_check[(table)]` reports orphan rows without writing.
- Multiple tables share one snapshot through per-table key prefixes, enabling
  cross-table foreign keys.

```sql
CREATE TABLE parents (id TEXT PRIMARY KEY, name TEXT);
CREATE TABLE children (id TEXT PRIMARY KEY,
    parent TEXT REFERENCES parents(id) ON DELETE CASCADE, name TEXT);
PRAGMA foreign_keys = ON;
INSERT INTO parents VALUES ('p', 'Parent');
INSERT INTO children VALUES ('c', 'p', 'Child');
DELETE FROM parents WHERE id = 'p';  -- cascades to children
PRAGMA foreign_key_check;
```

Supported actions are `NO ACTION`, `RESTRICT`, `CASCADE`, `SET NULL`, and `SET DEFAULT` (`SET
DEFAULT` uses the declared column default, or `NULL` when none exists); `ON UPDATE` actions run
when a parent primary key changes. `INSERT OR REPLACE` and `REPLACE INTO` run the parent-side
`ON DELETE` plan before reinserting: `CASCADE` deletes children, `SET NULL`/`SET DEFAULT` update
them, `RESTRICT` fails with `23503`, and `NO ACTION` succeeds on the same key. Child cascade
triggers fire; the replaced parent row does not fire a delete trigger. `DEFERRABLE INITIALLY
DEFERRED` constraints check at `COMMIT`; `INITIALLY IMMEDIATE` and `NOT DEFERRABLE` at statement
end. A foreign key must target the parent primary key; a missing parent table, self-referential
`ON UPDATE`, and unknown behavior fail closed; `MATCH` is parsed and ignored, like SQLite.

Composite keys use a structured storage key, not concatenated text: `\x1e` plus a compact JSON
array of typed components (`["s", ...]`, `["i", ...]`, `["f", ...]`, `["b", ...]`, `["x", ...]`,
`["n"]`), so a value containing the table separator cannot collide. Primary-key columns stay in
the payload and are projected back on read. `INSERT`, `UPDATE`, `DELETE`, `ON CONFLICT`, `rowid`
display, `PRAGMA table_info` ordinals, and `PRAGMA foreign_key_list` all understand the
composite key:

```sql
CREATE TABLE parts (sku TEXT, region TEXT, name TEXT,
    PRIMARY KEY (sku, region));
CREATE TABLE shipments (id TEXT PRIMARY KEY, sku TEXT, region TEXT,
    FOREIGN KEY (sku, region) REFERENCES parts(sku, region)
        ON DELETE CASCADE ON UPDATE CASCADE);
```

Composite primary keys reject `AUTOINCREMENT` and missing key components with `23502`; duplicate
composite keys fail with `23505`. A composite foreign key must name every parent primary-key
column in the same order; a shorter, longer, or reordered target fails with `0A000`.

SQ19 makes `ATTACH DATABASE` open another Mycelium snapshot read-write. DML and DDL work through
the schema prefix under the transaction and commit limits above. Attached views and triggers
fail closed.

PostgreSQL and MySQL keep strict coercion and never read or write a `.sqlite`/`.sqlite3` file.
Reports are named `labs/reports/SQ*_*.md` and `labs/reports/C8_SQL_COMPLETION.md`; the durable
PRAGMA/FK contract is `labs/PRD_SQLITE_PRAGMAS.md`.

## Connectors, adapters, and `/srv`

SQL is one family inside the explicit engine-side boundary. The old `mycelium/sql/` package is
retired (`python -m mycelium.sql` is now `python -m mycelium_ext.connectors.sql`). Core
`mycelium` never imports `mycelium_ext`; SQL is optional at runtime.

- `mycelium_ext/adapters/` owns the generic `Adapter` contract, registry, and
  family registration. `adapters/sql/` owns PostgreSQL, MySQL, and SQLite
  dialect semantics plus the shared SQL family: `dialect.py`, `types.py`,
  `parser.py`, `planner.py`, `catalog.py`, and `executor.py`. SQLite affinity
  lives in `adapters/sql/sqlite/affinity.py`.
- `mycelium_ext/connectors/` owns the generic `Connector`, `Principal`,
  `Binding`, `Session`, and `ConnectorSpec` contracts. `connectors/sql/` owns
  `sql.pgwire`, `sql.mysql_wire`, `sql.d1_http`, and `sql.embedded`; packet
  code lives in `pgwire_server.py` and `mysql_wire_server.py`, `embedded.py`
  owns the in-process connector, and `__main__.py` is the SQL runner.
  `connectors/http_api.py` is the adapter-agnostic `http.api` surface; D1
  `/query` and `/execute` handlers live in `connectors/sql/d1_http.py` and mix
  into the HTTP handler.
- Adapter ids are `sql.postgres`, `sql.mysql`, and `sql.sqlite`, with aliases
  `postgres`, `postgresql`, `pg`, `mysql`, `mariadb`, `sqlite`, and `sqlite3`.
  Connector ids are `sql.pgwire`, `sql.mysql_wire`, `sql.d1_http`,
  `sql.embedded`, and `http.api`, with aliases `pgwire`, `postgres`,
  `postgresql`, `mysql`, `mysql_wire`, `d1`, `d1_http`, `embedded`, `local`,
  `sqlite`, `sqlite_embedded`, `http`, and `http_api`.
- `mycelium_ext/srv/` owns the typed sidecar contract. `SrvRegistry` is closed;
  `builtin_registry()` exposes `echo`, `l2_topk`, and store-bound
  `count`/`store_stats`. Reserved names `eval`, `exec`, `system`, `run`,
  `include`, and `require` are never callable.
- `srv/` is the process contract and language implementations. The Python Vant
  sidecar stays the compatibility path and serves `/call`; the Vant connector
  adds `callAsync()`. `srv/julia/` and `srv/rust/` are optional runtimes with
  the same golden vector: Julia implements `echo` and `l2_topk`, and Rust adds
  `snapshot_stats`, `search`, and `search_batch`.

The registry receipt is `labs/data/connector_matrix.json`:

```bash
python -m experiments.connector_matrix
python -m experiments.connector_matrix --check
```

Supported pairs: `sql.pgwire` x `sql.postgres`, `sql.mysql_wire` x `sql.mysql`, `sql.d1_http` x
`sql.sqlite`, `sql.embedded` x `sql.sqlite`, and `http.api` x all three adapters. `sqlite_file`
remains out of scope; `sql.embedded` is the in-process SQLite dialect over Mycelium snapshots.
See `labs/PRD_CONNECTORS.md`, `srv/CONTRACT.md`, and the extension contracts: [Extension
contracts](/mycelium/extensions), [Adapters](/mycelium/adapters),
[Connectors](/mycelium/connectors), and [`/srv` and EFI](/mycelium/srv).
