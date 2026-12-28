---
permalink: sql
layout: default
title: "SQL surface (PostgreSQL, MySQL, and SQLite)"
description: "The SQL surface: PostgreSQL wire, MySQL wire, the SQLite dialect, joins, subqueries, recursive CTEs, set operations, views, RETURNING, and dialect adapters."
---

# SQL surface (PostgreSQL, MySQL, and SQLite)

Status: L2 read slice, L1 write slice, aggregates, planner v1, PostgreSQL,
MySQL, and SQLite grammar adapters, a hardened MySQL wire server with prepared
statements, and SQLite/D1 support with an in-process `sql.embedded` connector
and writable `ATTACH DATABASE`. The server
speaks PostgreSQL protocol v3 and MySQL protocol 4.1 and executes a bounded
SELECT surface with joins, derived tables, recursive CTEs, set operations,
views, and scalar/IN/EXISTS subqueries. Each write statement targets one table;
SQLite snapshots can hold multiple tables, and writable `ATTACH DATABASE` adds
attached snapshots. It is not a general PostgreSQL or MySQL server and does not
claim compatibility beyond the messages, grammar, and queries listed here.

The decision record is [labs/PRD_COMPATIBILITY.md](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_COMPATIBILITY.md):
PostgreSQL plus `pgwire` is stage 1; a read-only PostgREST-style HTTP slice is
shipped as the first stage-2 slice, and Supabase platform parity is deferred;
SQLite/D1 is an active lane alongside PostgreSQL and MySQL, with no file-format
compatibility claim. All three corpora run in the same CI pipeline.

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

The database must already exist. The server opens it writable by default; pass
`--read-only` to reject writes. `--wire` selects the protocol door and
`--dialect` defaults to that wire. The MySQL door uses the MySQL grammar; see
[Dialect adapters](#dialect-adapters) and [MySQL wire](#mysql-wire).
It maps:

- `id` to the Mycelium key;
- `embedding` to the stored vector;
- every other payload field to a SQL column.

Then connect with a PostgreSQL client or the certified PyMySQL client:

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

The `'[...]'` form is a JSON array. A client that binds a vector parameter can
send the same JSON text through `$1`.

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
- Scalar functions `abs`, `ceil`/`ceiling`, `floor`, `round`, `sqrt`,
  `power`/`pow`, `mod`, `sign`, `substr`/`substring`, `trim`, `ltrim`,
  `rtrim`, `replace`, `concat`, `concat_ws`, `length`, `octet_length`,
  `lower`, and `upper`. PostgreSQL and MySQL add `char_length`,
  `greatest`/`least`, and `strpos` (PostgreSQL) or `instr` (MySQL); MySQL
  also adds `if`. PostgreSQL adds `format`, `split_part`, `regexp_replace`,
  `translate`, `initcap`, `md5`, `to_hex`, `encode`, `decode`,
  `quote_ident`, and `quote_literal`; MySQL adds `format`, `printf`,
  `regexp_replace`, `md5`, `sha1`, `sha2`, `hex`, `unhex`, `to_base64`,
  `from_base64`, `quote`, `locate`, `field`, and `elt`; SQLite adds `printf`,
  `format`, `unicode`, `char`, `hex`, `unhex`, `quote`, `zeroblob`, `iif`,
  `likely`, and `unlikely`. `length` counts bytes on MySQL and characters on PostgreSQL
  and SQLite; `concat` ignores nulls except on MySQL, where a null argument
  yields null. `||` concatenates text on PostgreSQL and SQLite and is logical
  `OR` on MySQL. `IS [NOT] DISTINCT FROM` is available on PostgreSQL and
  SQLite; MySQL uses `<=>`. `substr` follows each engine's zero/negative
  offset and negative-length rules; `round` uses half-up rounding, ignores
  negative precision on SQLite, and `power` overflow returns infinity on
  PostgreSQL/SQLite but raises on MySQL. PostgreSQL rejects numeric truth
  values and boolean/number comparisons; MySQL and SQLite coerce them.
- `ORDER BY` one or more expressions or select-list positions, `ASC`/`DESC`,
  and `NULLS FIRST`/`NULLS LAST` (PostgreSQL and SQLite; MySQL rejects them);
  select aliases are usable in `ORDER BY`. Without an explicit `NULLS` clause,
  PostgreSQL sorts `NULL` last ascending and first descending, while MySQL and
  SQLite sort `NULL` first ascending and last descending.
- Vector order: `ORDER BY embedding <-> $1` or
  `ORDER BY vector_distance(embedding, $1, 'l2'|'cosine')`.
- A `LIMIT` page ordered by one indexed column, optionally tie-broken by the
  primary key, is read from the payload index's sorted `(value, key)` list: only
  the rows on the page are fetched, and the shape is compiled once per statement
  so repeat executions skip the generic plan and projection work. Ties follow
  the declared direction, with an integer key compared numerically and a text
  key in key order. When every row carries a non-null value for the ordering
  column there is no null group to place, so the page does not walk the key set
  to find one. A tie group with no declared order comes back in storage-key
  text order, which for an integer primary key is not numeric order; add the
  tiebreak (`ORDER BY col DESC, id DESC`) when the tie order matters. A
  predicate that is nothing but bounds on the ordering column is read straight
  from the SQL tree, so the page does not translate a filter it then only reads
  bounds back out of; anything else keeps the translated candidate path.
- An ordered page selects a tie run from sort keys the payload index
  precomputes once per index state, so a low-cardinality `ORDER BY` does not
  decorate every key in the run on every execution.
- A text operand compared with a column uses that column's affinity. An
  unqualified name takes the affinity its declaration gives it, and a declared
  column outranks an untyped one from the implicit `documents` table, so
  `WHERE id = '2'` on an INTEGER key compares numbers rather than text.
- `LIMIT` and `OFFSET`.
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
  `last_value`, `nth_value`, `lag`, `lead`, and aggregate windows) and
  aggregate `FILTER (WHERE ...)` for all three dialects.
- Named windows. `WINDOW name AS (spec) [, ...]` defines a window that
  `OVER name` reuses, and a definition may build on another name with
  `name AS (base PARTITION BY ... ORDER BY ... frame)`. An unknown name is
  `42P20`, a duplicate name is `42710`, and an unused definition is accepted,
  as PostgreSQL accepts it. Named windows work in every dialect that has window
  functions.
- Grouping sets. `GROUP BY GROUPING SETS ((a, b), (a), ())`, `ROLLUP (a, b)`,
  and `CUBE (a, b)` expand to one grouped pass per set; a column that is not in
  the current set reads as `NULL`, and `GROUPING(column)` returns 1 for such a
  row and 0 otherwise. MySQL keeps `GROUP BY ... WITH ROLLUP` and rejects
  `GROUPING SETS`/`CUBE`; SQLite rejects all three. Both record the rejection in
  their `unsupported.json`. `HAVING`, `ORDER BY`, and aggregates see the
  expanded rows exactly as they see a plain `GROUP BY`.
- Locking clauses. `SELECT ... FOR UPDATE`, `FOR NO KEY UPDATE`, `FOR SHARE`,
  and `FOR KEY SHARE` parse and are accepted after `ORDER BY`/`LIMIT`, with
  `NOWAIT`, `SKIP LOCKED`, and PostgreSQL `OF table`. The engine has one writer
  per path and no row locks, so the clause is accepted and does not lock
  anything; that is the documented reason it is parsed rather than rejected.
  PostgreSQL and MySQL accept the four forms their grammar has (`FOR NO KEY
  UPDATE`/`FOR KEY SHARE`/`OF` are PostgreSQL-only), SQLite and set operations
  reject them with `42601`, and a locking clause on a set operation is refused
  in every dialect.
- PostgreSQL `EXTRACT(field FROM value)` and `DATE_PART('field', value)`.
- PostgreSQL and MySQL JSON operators `->`, `->>`, `@>`, `<@`, `#>`, `#>>`,
  `?`, `?&`, and `?|` over JSON text values. `@>` and `<@` test containment;
  `?` tests a top-level key or array string; `?&` and `?|` test all or any of
  an array of keys. `#>` and `#>>` take a JSON path array.
- PostgreSQL and MySQL `CROSS|INNER|LEFT JOIN LATERAL (SELECT ...) alias`.
  The derived table is evaluated once per left row and can reference left-row
  columns; SQLite rejects `LATERAL`.
- `VALUES` rows. `VALUES (1, 'a'), (2, 'b')` is a query with no target list: it
  answers its rows directly, names the columns by dialect (`column1`, `column2`
  in PostgreSQL and SQLite; `column_0`, `column_1` in MySQL), and accepts
  `ORDER BY`, `LIMIT`, `OFFSET`, and set operations (`VALUES (1) UNION ALL
  VALUES (2)`). MySQL writes each row as `ROW(...)`, so `VALUES ROW(1, 'a')` is
  the MySQL spelling and a bare `(1, 'a')` is `42601`. A `VALUES` list stands in
  for a table through `FROM (VALUES ...) AS t(a, b)`, including a `WHERE`, a
  `JOIN`, a CTE body, and an `INSERT ... SELECT` source; without the alias
  column list the derived columns keep the generated names. Rows of different
  widths raise `42601`, an empty row is `42601`, and more alias columns than
  values is `42P10`. `EXPLAIN` reports `strategy: "values"`.
- `VALUES` as an expression. `SELECT (VALUES (1))` is a scalar subquery over a
  `VALUES` list, so it answers its single value and runs once per outer row
  when it is correlated; more than one row raises `21000`. `(a, b) IN (VALUES
  (1, 2))` compares whole rows and keeps SQL null semantics: a `NULL` member
  leaves the answer unknown, an empty list answers false, and a width mismatch
  is `42601`. A one-column list keeps scalar membership. MySQL spells both
  forms with `ROW(...)`, so `(VALUES ROW(1))` is the MySQL text, and SQLite
  accepts the scalar form while rejecting row membership (`row-values` in its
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
  `LATERAL` and read left-row columns, for example
  `CROSS JOIN LATERAL jsonb_array_elements_text(a.tags) AS x(value)`.
  A PostgreSQL table function is always evaluated per outer row, so correlated
  arguments also work in a plain comma join without the `LATERAL` keyword,
  where PostgreSQL requires it. That is a deliberate superset, not a parity
  claim: porting Mycelium SQL to PostgreSQL may need `LATERAL` added.
  `unnest` accepts an array value or a JSON array text, and
  `unnest(a, b)` zips several arrays, padding the shorter ones with `NULL`.
  `generate_series` also walks calendar values:
  `generate_series(timestamp '2024-01-01', timestamp '2024-02-01',
  interval '1 day')` steps by the interval, clamps month ends the way
  PostgreSQL does, follows a negative step downwards, returns rows only in the
  direction of the step, and rejects a zero step with `22023`. `date` arguments
  step from midnight and render as timestamps, which is also what PostgreSQL
  returns; there is no zone model, so `timestamptz` renders as a naive
  timestamp. `now()` and timestamp arithmetic work as arguments.
  Table functions are PostgreSQL-only and return at most 1,000,000 rows. They
  also work in a derived table or CTE, so
  `SELECT (SELECT count(*) FROM generate_series(1, 3))` and
  `WITH t AS (SELECT * FROM json_each(...)) SELECT ... FROM t` are valid. The
  result shape there comes from `TABLE_FUNCTION_SCHEMA`, not from the
  arguments, because a subquery's arguments may reference outer rows.
  Array values support element access and slicing: `arr[1]` is 1-based and
  returns `NULL` past either end, `arr[2][1]` walks a nested array, and
  `arr[1:2]`, `arr[:2]`, `arr[2:]`, and `arr[:]` return sub-arrays with clamped
  bounds. Subscripting a value that is not an array is `42804`. PostgreSQL's
  `x op ANY (array)` and `x op ALL (array)` (`SOME` is `ANY`) use three-valued
  logic: `= ANY` is `NULL` when no element matches but one is `NULL`, and
  `= ALL` is `NULL` only when every element matches or is `NULL`. An empty set
  decides the fold on its own, so `NULL = ANY (empty)` is `FALSE` and
  `NULL = ALL (empty)` is `TRUE`. The quantified form also takes a subquery:
  `x op ANY (SELECT ...)` and `x op ALL (SELECT ...)` run the subquery with the
  outer row in scope, fold one column, and share the `IN (SELECT ...)` column
  check, so a multi-column subquery is `42601`. It executes once per candidate
  row, so a large uncorrelated subquery is a per-row cost, not a join.
  `||` concatenates arrays on either side
  (`ARRAY[1] || 2` is `{1,2}`), and a payload JSON array reads as an array
  column, so `WHERE 'y' = ANY(tags)` works.
  `ROWS FROM (f(...) AS (a), g(...) AS (b))` zips the functions row by row,
  padding a shorter one with `NULL`, and accepts `WITH ORDINALITY` and an outer
  alias column list. Two functions of the same name in one `ROWS FROM` raise
  `42702`, because a row is read by name: label them with `AS (name)` instead.
- A derived table may name its columns: `FROM (SELECT 1, 2) s(a, b)` renames
  them, a mismatch is `42P10` (`table s has 2 columns available but 1 columns
  specified`), and the names work with `SELECT *`, qualification (`s.a`),
  `WHERE`, aggregates, and nesting. All three dialects accept the form for the
  same reason implicit cross joins are shared grammar: it cannot change the
  meaning of a query that parsed before.
- Target-list set-returning functions: `SELECT generate_series(1, 3)` and the
  same family expand one input row into several output rows, so
  `SELECT id, unnest(tags) FROM documents` yields one row per element. Several
  SRFs in one target list expand in lockstep, the longest wins, and shorter
  results pad with `NULL` (`SELECT generate_series(1, 2), generate_series(1, 3)`
  is three rows). An input row disappears only when every SRF is empty.
  `LIMIT` and `OFFSET` count expanded rows, so `LIMIT 5` over a million-element
  series costs five rows. `DISTINCT` deduplicates expanded rows and `*` mixes
  with an SRF. Expansion runs after windows. The family is capped at 1,000,000
  rows with `54000`, and the form is PostgreSQL only (`select_srf`): MySQL and
  SQLite answer `42883`. These stay rejected with `0A000`: an SRF in `WHERE`,
  `GROUP BY`, `HAVING`, `ORDER BY`, or nested inside another expression; an SRF
  beside an aggregate in one target list; `DISTINCT ON` or vector ordering with
  an SRF; and ordering by an expanded alias, because the sort runs on input
  rows. A multi-column SRF such as `json_each` stays in `FROM`, and an SRF
  inside an aggregate argument raises `42803`.
- MySQL `JSON_TABLE(expr, path COLUMNS (...))` with typed `PATH` columns,
  `FOR ORDINALITY`, `EXISTS PATH`, and recursive `NESTED [PATH] ... COLUMNS`.
  Paths support `$`, `$.key`, `$[n]`, `$[*]`, and combinations such as
  `$.items[*]`. `NULL`, `ERROR`, and `DEFAULT` actions are accepted for
  `ON EMPTY` and `ON ERROR`. A `JSON_TABLE` joined to a table is implicitly
  lateral, so `JOIN JSON_TABLE(t.doc, '$.tags[*]' COLUMNS (...))` can read
  `t.doc`. MySQL only; PostgreSQL and SQLite reject it. Results are capped at
  1,000,000 rows.
- PostgreSQL `ILIKE` and `SELECT DISTINCT ON (...)`.
- `RETURNING` on `INSERT`, `UPDATE`, and `DELETE`, including `*`,
  `table.*`, expressions, and aliases. The returned rows are the inserted,
  updated, or deleted rows; an empty match returns columns with no rows.
- `EXPLAIN [ANALYZE] [VERBOSE] [ ( FORMAT JSON ) ] SELECT ...`; the result is
  one `QUERY PLAN` JSON column. `ANALYZE` executes the query and adds row,
  latency, tag, and search-explain fields.

Every other statement fails with a SQLSTATE error. `NATURAL` joins,
multi-statement triggers, `INSTEAD OF` triggers, `UPDATE OF` triggers, and
full-text search are not supported. Read-only views are available in all three
dialects; single-statement triggers remain SQLite-only. Writes autocommit
outside a transaction block.

A single-column equality or `USING` join key uses hash buckets; other join
conditions, cross joins, and multi-column `USING` fall back to nested loops.
For an inner join, a filtered side with no pushed predicate on the other side
probes the other side with its distinct join keys before materialization. A
single-column primary-key join column is probed by storage key, because the key
is not in the payload; other join columns use the payload index as an `$in`
candidate filter, one bounded chunk of at most 4,096 distinct key tuples at a
time, and composite keys use a per-tuple `$or` of their equality parts. The
probe covers at most 262,144 distinct key tuples and keeps the same alias
predicates on both sides. A left join only prunes its right side, and a right
join only prunes its left side, so unmatched preserved rows are kept. Vector
keys, text under a non-binary collation, CTEs, views, full joins, and larger key
sets fall back to the full side, and a chunked probe over a target of at most
10,000 rows keeps the single indexed scan instead. Materialized joins run in
memory. A materializing join
whose estimated pair count exceeds 1,000,000 rows fails with SQLSTATE `54000`;
add a selective `WHERE` or a smaller relation. Statement text is capped at
4,000,000 characters; string and blob results at 1,000,000 units; regex
patterns at 4,096 characters and regex inputs at 1,000,000 characters; JSON
containment depth at 100; and JSON paths at 256 components or 4,096 characters.
These limits fail with SQLSTATE `54000` or `22023` instead of allocating without
bound. A simple inner equi-join `COUNT(*)` is
answered from hash buckets without materializing rows, and a limited query with
pushable predicates can stop once it has enough rows. Tables in the primary
database and attached SQLite schemas are writable. Attached writes are rejected inside a
transaction and do not share an atomic commit with the primary database. A
catalog may also expose additional tables backed by separate read-only stores,
which is how the corpus exercises a cross-collection join.

Grouped example:

```sql
SELECT tenant, count(*) AS n, sum(price) AS total
FROM documents
WHERE price >= 10
GROUP BY tenant
HAVING n > 1
ORDER BY n DESC;
```

PostgreSQL and MySQL grouped selects must put every non-aggregate column in
`GROUP BY`; otherwise the query fails with SQLSTATE `42803`. SQLite follows its
own rule: a bare column is allowed and is read from an arbitrary row in the
group. An empty aggregate input returns `count = 0` and `NULL` for `sum`,
`avg`, `min`, and `max`.

Join and CTE example:

```sql
WITH totals AS (
  SELECT tenant, count(*) AS n
  FROM documents
  GROUP BY tenant
)
SELECT d.id, t.name, totals.n
FROM documents d
JOIN tenants t ON d.tenant = t.id
JOIN totals ON totals.tenant = d.tenant
WHERE d.price >= 10
ORDER BY d.id;
```

A derived table needs an alias. Qualified columns (`d.id`, `t.name`) resolve
across joins, and CTE joins use the same resolution. Unqualified duplicate
names across joined relations are ambiguous (SQLSTATE `42702`); use the table
alias. `USING` hides the duplicate right-hand column from an unqualified
`SELECT *`, but `right_alias.column` remains available.

## Dialect adapters

A dialect is a `Dialect` record plus a `SqlAdapter` subclass. Decisions belong in
the record as fields whenever two execution lanes must agree on them: identifier
quoting, parameter style, collation flags, null ordering, function allowlists,
error maps, and the rules added in T405 - `length_counts_bytes`,
`greatest_nulls`, `ceil_floor_returns_integer`, `concat_nulls_propagate`,
`pipe_operator`, `pipe_requires_text`. The executor reads the field instead of
asking the dialect's name. `tests/test_sql_dialect_census.py` holds the number of
remaining name branches as an exact ratchet (executor 33, parser 40), so a new
branch is a visible decision rather than drift. Behaviour that may legitimately
differ per engine, such as join order, chunk sizes, or scan shape, stays a branch.

A dialect changes grammar, not storage. `Engine(dialect=...)`, the
`python -m mycelium_ext.connectors.sql --dialect` flag, and
`mycelium serve-http --sql-dialect` select one. The default is `postgres`.

| Dialect | Grammar |
| --- | --- |
| `postgres` | The grammar above. `$1` parameters, `"quoted"` identifiers, `--` and `/* */` comments, `LIMIT n OFFSET m`; `TO_CHAR`/`TO_TIMESTAMP`, `PG_TYPEOF`, `CLOCK_TIMESTAMP`, `GEN_RANDOM_UUID`, `JSONB_EXTRACT_PATH`/`JSONB_EXTRACT_PATH_TEXT`, `TO_DATE`, `AGE`, `POSITION(x IN y)`, `ARRAY[...]` values with `ARRAY_LENGTH`/`ARRAY_TO_JSON`/`STRING_TO_ARRAY`, `ARRAY_AGG` (ordered and `DISTINCT`), `INTERVAL` literals (`'1 day'`, `'1' DAY`, `'1-2'`, signed components such as `'1 day -2 hours'`, which normalizes to `22:00:00`; a bare number is seconds, so `'90'` is `00:01:30` and `'1 day 3'` is `1 day 00:00:03`), `date`/`timestamp` `+`/`-` interval arithmetic with month-end clamping, typed literals (`DATE '...'`, `TIMESTAMP '...'`), `::` casts to `date`/`timestamp`/`int`/`boolean`/`json[b]`, array casts (`'{1,2}'::int[]`, `ARRAY[...]::text[]`), and `date`/`timestamp` subtraction to an interval. |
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

The MySQL grammar adapter is SQL-text compatibility. It can run over either
wire door, but only `--wire mysql` speaks the MySQL protocol. `ON DUPLICATE KEY
UPDATE`, `REPLACE INTO`, and `INSERT IGNORE` are implemented. `INSERT ...
SELECT`, recursive CTEs, and set operations are implemented through the shared
engine. MySQL-specific vector functions remain unsupported; use the native API
or the shared `ORDER BY embedding <-> ...` / `vector_distance(...)` vector
ordering.

## MySQL wire

`--wire mysql` starts `mycelium_ext/connectors/sql/mysql_wire_server.py` on port 3306. It speaks MySQL
protocol 4.1 with `mysql_native_password` and trust authentication: any username
and password are accepted, and the connection must stay on localhost or a
trusted network.

TLS policy: the door does not advertise or terminate TLS. Put it behind a
trusted proxy that terminates TLS, or use a client with TLS disabled on a
trusted network. A client that sends `CLIENT_SSL` fails closed with SQLSTATE
`08S01`.

The wire implements:

- handshake v10 and auth switch;
- `COM_QUERY` with text result sets, column definitions, EOF, and OK packets;
- `COM_STMT_PREPARE`, `COM_STMT_EXECUTE`, `COM_STMT_CLOSE`, and
  `COM_STMT_RESET` with typed integer, float, decimal, string, blob, bit, and
  null parameters and binary result rows;
- `COM_FIELD_LIST` with `%` / `_` wildcards;
- `COM_PING`, `COM_INIT_DB`, `COM_STATISTICS`, `COM_RESET_CONNECTION`,
  `COM_SET_OPTION`, and `COM_QUIT`;
- multi-statement queries with `SERVER_MORE_RESULTS_EXISTS`;
- MySQL error numbers for the shared SQLSTATEs, for example `42703` becomes
  `1054`;
- `SET NAMES ... [COLLATE ...]`, `SET CHARACTER SET`, `SET @@session.variable`,
  `SET SESSION TRANSACTION ...`, and `SET SESSION/GLOBAL` no-ops so client
  startup probes succeed;
- `SHOW VARIABLES [LIKE ...]`, `SHOW COLUMNS|FIELDS FROM table [LIKE ...]`,
  `SHOW WARNINGS|ERRORS`, `@@variable` reads, and
  `information_schema.schemata`.

```bash
python -m mycelium_ext.connectors.sql --db ./vectors.npz --wire mysql --port 3306
python -m experiments.mysql_wire_receipt
# mysql wire: 9/9 passed, 0 failed
python -m experiments.mysql_prepared_receipt
# mysql prepared: 6/6 passed, 0 failed
```

`tests/test_mysql_pymysql.py` certifies the real PyMySQL client: startup,
`SELECT VERSION()`, parameterized reads and writes, `SHOW TABLES`, transactions,
`ping()`, and the unknown-column error code. `tests/test_mysql_connector.py`
certifies MySQL Connector/Python with `prepared=True`: prepared reads, writes,
metadata, and system variables. `tests/test_mysql_wire.py` checks the raw packet
sequence, field list, prepared packets, binary rows, error packets, and
`RETURNING` rejection.

Still not implemented: compression, cursors (`COM_STMT_FETCH`),
`COM_STMT_SEND_LONG_DATA`, full `information_schema` / `SHOW VARIABLES`
compatibility, and the `mysql` CLI startup probe. Those are not required for
the documented subset. Prepared statements are certified by MySQL
Connector/Python; PyMySQL does not use them.

## Transactions

Transactions are per wire connection. `BEGIN` (or `START TRANSACTION`) opens
one, `COMMIT` applies every staged write as a single `write_batch` WAL frame,
and `ROLLBACK` discards it. Reads on the same connection see staged writes,
including `INSERT`, `UPDATE`, `DELETE`, aggregates, and vector ordering.
Vector search inside a transaction scans exact staged vectors instead of using
an approximate lane.

`SAVEPOINT name`, `RELEASE [SAVEPOINT] name`, and
`ROLLBACK TO [SAVEPOINT] name` provide savepoints inside the block. An error
aborts the transaction; later statements fail with SQLSTATE `25P02` until
`ROLLBACK` or `ROLLBACK TO SAVEPOINT` recovers. `COMMIT` in an aborted
transaction rolls back and returns the `ROLLBACK` tag.

The HTTP `/v1/query` endpoint is stateless and rejects transaction statements
with 400. Use `/v1/collections/{name}/transaction` for one bounded write batch,
or connect over pgwire for a multi-statement transaction.

## Compatibility corpus

Each case may carry a `lane` tag. `semantics` (the default) means every engine
lane must answer the case identically: same rows, columns, error code, and
message. `execution` marks a case that pins a plan, scan shape, or cost, which a
different engine is allowed to choose differently; today those are the `EXPLAIN`
cases. The loader rejects any other value, and the receipt reports both counts,
so a future engine-lane matrix can require semantic parity and tolerate plan
differences.


The committed PostgreSQL corpus is
`sql/corpus/postgres/corpus.json`. It has 116 cases over one deterministic
fixture plus a second `tenants` table: projection, constants, `SHOW`, filters,
`IN`, `LIKE`, `BETWEEN`, `IS NULL`, boolean logic, ordering, `LIMIT`/`OFFSET`,
`DISTINCT`, vector L2 and cosine order, aggregates, `GROUP BY`/`HAVING`,
grouping sets, `ROLLUP`, `CUBE`, inner/left/right/full/cross/self/`USING`
joins, derived tables, `LATERAL`, table functions, `ROWS FROM`, scalar and
correlated subqueries, `IN`/`EXISTS` subqueries, `ANY`/`ALL` subqueries,
CTEs, `RETURNING`, `pg_catalog` views and helpers, writes, transactions,
savepoints, abort state, `EXPLAIN`, `EXPLAIN ANALYZE`, `ILIKE`, `DISTINCT ON`,
`ON CONFLICT`, `INSERT ... SELECT`, `VALUES` rows and expressions, `DEFAULT`
in inserts, temporary tables, locking clauses, views, set operations,
recursive CTEs, DDL, index and column metadata, window functions and named
windows, aggregate `FILTER`, JSON operators, PostgreSQL arrays and casts,
interval arithmetic, and expected SQLSTATE failures.

The MySQL corpus is `sql/corpus/mysql/corpus.json`. It has 102 cases over the
same fixture: backtick identifiers, `LIMIT offset, count`, `?`
parameters in reads and writes, `#` comments, backslash strings,
`CONCAT`/`IFNULL`, `SHOW TABLES`/`COLUMNS`/`VARIABLES`, `@@version_comment`,
joins, subqueries, CTEs, grouping, transactions and savepoints, `EXPLAIN`,
JSON `->`/`->>`, windows and named windows, `VALUES ROW(...)`, temporary
tables, locking clauses, DDL, `ON DUPLICATE KEY UPDATE`, `REPLACE INTO`,
`INSERT IGNORE`, `AUTO_INCREMENT`, `INSERT ... SELECT`, `DEFAULT` in inserts,
views, set operations, recursive CTEs, `ANY`/`ALL` over subqueries, and
explicit rejections for `RETURNING`, `ILIKE`, `ON CONFLICT`, and grouping
sets.

The SQLite corpus is `sql/corpus/sqlite/corpus.json`. It has 64 cases over the
same fixture: SQLite affinity, `AUTOINCREMENT`, `WITHOUT ROWID`, `PRAGMA`,
JSON1 operators, `GLOB`, `ON CONFLICT`, window functions, `VALUES` rows and
expressions, temporary tables, `DEFAULT` in inserts, DDL, transactions and
savepoints, and explicit rejections for unsupported PostgreSQL and MySQL
forms.

```bash
python -m experiments.sql_corpus
# postgres corpus: 116/116 passed, 0 failed
python -m experiments.sql_corpus --dialect mysql
# mysql corpus: 102/102 passed, 0 failed
python -m experiments.sql_corpus --dialect sqlite
# sqlite corpus: 64/64 passed, 0 failed
```

The runner writes `labs/data/sql_corpus_receipt.json`,
`labs/data/sql_corpus_mysql_receipt.json`, and
`labs/data/sql_corpus_sqlite_receipt.json` with the corpus SHA-256, per-case
results, and failures. `sql/corpus/{postgres,mysql,sqlite}/unsupported.json`
records explicit non-goals and later features (`row-values` is one of them:
row values, `ROW_TO_JSON`, and target-list set-returning functions are
PostgreSQL-only, see
[../labs/PRD_SQL_ROW_VALUES.md](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_SQL_ROW_VALUES.md));
`experiments/sql_conformance.py`
validates those manifests, runs 15 shared cases on all three dialects, and
captures scan/vector `EXPLAIN` snapshots:

```bash
python -m experiments.sql_conformance
# postgres: 15/15 shared cases passed
# mysql: 15/15 shared cases passed
# sqlite: 15/15 shared cases passed
```

The shared cases also ran live on PostgreSQL 17.12, MariaDB 11.8.9, and
SQLite: 15/15 passed.

The dev extra includes `pg8000` and `pymysql`, and
`tests/test_pgwire_pg8000.py` certifies a real Python Postgres driver over
pgwire: connection startup, column descriptions, `SHOW`, transactions,
savepoints, rollback, error abort status, aggregates, and vector ordering.
`tests/test_mysql_pymysql.py` certifies PyMySQL over the MySQL wire, and
`python -m experiments.mysql_wire_receipt` writes
`labs/data/mysql_wire_receipt.json` (9/9 cases). Unsupported SQL is part of the
corpus, so a new grammar feature must add a passing case and a clear failure
case.

## Filter fidelity

The executor pushes a `WHERE` conjunct into the payload index as a JSON filter
so a scan visits fewer keys, and the exact and count shortcuts read that
filtered key set directly. Those paths are only sound while the JSON filter
answers exactly what the SQL predicate answers, so the translation is kept
exact rather than merely narrow:

| SQL | Filter |
| --- | --- |
| `x = 1` | `{"x": 1}` |
| `x <> 1` | `{"$and": [{"x": {"$ne": null}}, {"x": {"$ne": 1}}]}` |
| `x IN (1, null)` | `{"x": {"$in": [1]}}` |
| `x IS NULL` | `{"$or": [{"x": null}, {"x": {"$exists": false}}]}` |
| `x IS NOT NULL` | `{"x": {"$ne": null}}` |
| `x = null`, `x <> null` | no pushdown |

Two rules follow from SQL three-valued logic. A comparison with `NULL` matches
nothing, so it is never pushed. And a payload that never carried a field reads
as `NULL`, while the filter's equality needs the field present, so `IS NULL`
matches both the present-null and the absent shape. Anything the translation
cannot express exactly returns no filter and the row path answers instead.

`python -m experiments.sql_path_fuzz` checks the rule directly: it generates
statements over a table with nulls, absent fields, and duplicates, runs each one
with every shortcut on and again on the plain row path, and reports any
disagreement. `tests/test_sql_path_fuzz.py` runs a bounded version in CI.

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

`Execute` with a positive row limit returns `PortalSuspended` and resumes on the
next `Execute`, so a client can page a portal.

## Catalog and types

`Catalog.from_store()` samples up to 200 rows and infers payload column types.
The key is `text`; the vector column is reported as `vector` in
`information_schema` and sent as JSON text on the wire. Payload scalars map to
`boolean`, `bigint`, `double precision`, `json`, and `text`.

The catalog is a snapshot of the schema when the server starts. For a collection
without `<database>.schema.json`, `Catalog.from_store()` samples up to 200 rows
and infers payload column types; add a field to the payloads and restart to
refresh an inferred column. Declared DDL (`CREATE TABLE`, `ALTER TABLE ... ADD
COLUMN`) updates the running catalog and writes `<database>.schema.json`, which
is read on the next `Catalog.from_store()` even when the collection is empty.
The sidecar is validated and fails closed when it is malformed or names a
different table.

A declared column that a row's payload never carried reads as `NULL`, the same
way an explicit `null` does, wherever the column is named: bare, qualified by
an alias (`x.n`), on a join, in a `DELETE`/`UPDATE` predicate, and in
`RETURNING`. A write stores only the fields the row already had plus the
assignments, so an `UPDATE` never materializes a `NULL` the row never held. A
name the catalog does not declare still fails with `42703`.

## Safety

- `INSERT`, `UPDATE`, `DELETE`, and DDL are available by default; `--read-only`
  rejects them with SQLSTATE `25006`. DDL takes the same write guard and is
  rejected inside a transaction with SQLSTATE `0A000`.
- Writes autocommit and take the normal Mycelium single-writer lock. There is no
  rollback after a multi-row statement has started writing. `SET autocommit` is
  accepted as a no-op; use explicit `BEGIN`/`COMMIT`/`ROLLBACK` for session
  transactions.
- `GLOB` uses the same greedy matcher shape as `LIKE`: `*`, `?`, and `[...]`
  classes, `^` negation, a leading `]` literal, and an unterminated class that
  matches nothing. It is case-sensitive and ignores collations.
- `LIKE` uses a wildcard matcher, not a backtracking regular expression. `%` and
  `_` are the only wildcards. `ESCAPE` is supported; PostgreSQL and MySQL also
  default to backslash. Literal patterns and patterns that only use `%` take a
  string-search fast path; `_` and explicit escapes use the general matcher. A
  PostgreSQL pattern that ends with the escape character raises SQLSTATE
  `22025`; SQLite and MySQL return false for the same pattern.
- `CAST(... AS BLOB)` and `CAST(... AS BYTEA)` return bytes. Text is encoded as
  UTF-8 and other values use their text representation.
- Authentication is trust-only. Bind to `127.0.0.1` or a trusted network. Do
  not expose this port to the public internet.
- The server does not implement TLS. Put it behind a local proxy if transport
  encryption is required.
- The parser rejects unknown syntax instead of guessing. Unknown tables,
  columns, functions, and codecs fail closed.

## Planner and performance

`mycelium_ext/adapters/sql/planner.py` chooses one of three strategies:

- **vector_search**: a single `ORDER BY embedding <-> query LIMIT n` runs
  through `MyceliumDB.search_with_budget()`, so the configured index, source
  (`vectors` or `codes`), candidate count, and budget are used. The SQL
  predicate is translated into the payload filter language and pushed into the
  search. A final SQL predicate pass guards the result.
- **vector_join**: the same vector order combined with a two-table `INNER` or
  `LEFT` join where the left side drives. The driving table is answered by the
  vector index for `OFFSET + LIMIT` rows and only those rows are joined, so the
  query never materializes both sides. The right side must be unique on its
  join keys (its whole primary key, single or composite), which makes the
  first `OFFSET + LIMIT` joined rows a prefix of the driving table's vector
  order. Matches that belong to another table are dropped, because every
  declared table shares one store; a store-wide vector search deepens until the
  table's own top-k is complete rather than returning short. The right side is
  probed with the driving rows' join keys instead of being materialized: a
  primary-key join column reads storage keys, other columns use a chunked
  `$in`/`$or` payload filter, and a right side of at most 10,000 rows is still
  read in one indexed scan. The search deepens in doubling steps when the right
  side has no match, so a `LEFT` join can drop rows without starving the
  result. Predicates that reference only the driving side are pushed into the
  search; other-side predicates stay on the right-side probe; a predicate that
  spans both sides falls back to the scan join. Descending order, non-L2 metrics, joins over subqueries or CTEs, right
  and full joins, join keys that cover only part of a composite primary key,
  and non-unique right sides also fall back to the exact scan join.
- **scan**: everything else uses `MyceliumDB.scan()`. A supported predicate is
  pushed into the payload index; otherwise the exact SQL predicate runs after
  the scan. Payload ordering and multi-key ordering stay on this path. The scan
  reads vector payloads only when the select list, predicate, grouping, or
  ordering references the vector column.

A primary key is the storage key, so an `=` or `IN` predicate on it reads the
named keys instead of scanning: the key is not in the payload, and the payload
index cannot serve it. A composite key is read the same way once every key
column is constrained by an equality or an `IN` list; the product of those lists
is the set of keys read. A `NULL` candidate contributes no key, and a predicate
that constrains only part of a composite key still scans. A constant `IN` list
is folded once per statement, so a 1,000-value list is a set lookup per row
rather than 1,000 comparisons. Adapters that fold text, such as the MySQL
collation, keep the per-candidate comparison so case-insensitive matches stay
correct.

A predicate that constrains only the *leading* key columns reads a key range
instead. The storage key is the encoded key array, so a constrained leading
prefix is contiguous: `WHERE sku = ?` on `(sku, region)` seeks the range and
leaves `region` to the exact predicate. A folding adapter keeps the scan when a
leading column is text, because the range compares bytes (MySQL text keys fall
back; integer keys still probe).

A `LIMIT` reaches the scan only when one scanned row is one output row. When
`DISTINCT`, `GROUP BY`, `HAVING`, a window frame, a set operation, or an
aggregate can change the count after the scan, the scan reads every match and
the count is decided afterwards, because a limited scan would hand back fewer
rows than asked for. When the statement is a plain projection, the scan stops
after `offset + limit` matches. The same flag decides the `ORDER BY` cost: an
`ORDER BY` on the single primary-key column is the scan order in either
direction, so the page is `offset + limit` rows walked from the start or from
the end of the store and no sort is needed, while a multi-column, expression,
or `NULLS FIRST/LAST` order still reads every match and sorts. On 50,000 rows
`ORDER BY id LIMIT 10` is 0.09 ms instead of 140.78 ms, `ORDER BY id DESC LIMIT
10` is 0.19 ms instead of 156.11 ms, and `WHERE n = ? ORDER BY id LIMIT 10` is
1.28 ms instead of 131.97 ms (`experiments/sql_scan_limit_bench.py`).

`SELECT DISTINCT` also stops the scan once the page holds `offset + limit`
distinct projections, provided the statement has no grouping, aggregate,
window, set operation, or `DISTINCT ON`, the scan already applies the whole
predicate, and the order is absent or the key order. The scan then reads in
growing pages of 256 rows, so `SELECT DISTINCT bucket FROM t LIMIT 2` on 50,000
rows is 0.06 ms instead of 167.49 ms. An unpushable predicate or a sort on a
projected column still reads every match, because the scan cannot know which
rows will survive.

A case-sensitive `LIKE 'literal%'` on a text key column is the same range, and
a pattern with no wildcard is an exact key. Only a literal head can be a range:
`'%literal'`, `'literal%d'`, `_`, an `ESCAPE` clause, and every folding dialect
(SQLite, MySQL) keep the scan. Because a pattern has no bound on its width, the
executor counts each range with a key bisect and keeps the scan once the ranges
cover more than half the table.

SQLite's case-sensitive `GLOB 'literal*'` is the same range on the dialect whose
`LIKE` folds, and a wildcard-free `GLOB` is an exact key. `?`, `[`, or a `*`
before the end keeps the scan. `GLOB` is SQLite-only; PostgreSQL and MySQL
reject it with a syntax error.

A comparison on a *one-column* text key is a range too, and it is the one case
where a range bound is exact. The storage key of such a key is the value's own
bytes, so value order is storage order: `WHERE id > 'k500'`, `>=`, `<`, `<=`,
and `BETWEEN` seek the range, an exclusive bound is the value followed by NUL,
and two bounds on the same column intersect. A composite key encodes a typed
JSON array and any other key type is coerced to text, so neither keeps value
order; those keep the scan, which is why `WHERE sku > 's5'` on `(sku, region)`
and `WHERE n > 10` on an integer key are scans. A folding adapter keeps the scan
as well, because it compares text case-insensitively. A range read walks the
rows it returns, so it declines past a quarter of the table
(`MAX_KEY_RANGE_FRACTION`) where its paging costs more than one scan pass.

`ORDER BY <key> LIMIT n` on that range reads only the page. The key order is the
requested order, so the first `OFFSET + LIMIT` rows of the range are the page,
and `ORDER BY <key> DESC` reads the same page from the other end. `GROUP BY`,
`DISTINCT`, an aggregate, or a different order reads the whole range first. A
bounded read is not subject to the quarter-table limit, because it walks
`OFFSET + LIMIT` rows whatever the range covers. On 50,000 rows a 100-row page
over a 99% range falls from 194.48 ms to 0.98 ms, a descending page from
208.60 ms to 0.47 ms, and a page at `OFFSET 500` from 195.75 ms to 2.98 ms.

The rest of the predicate over that range is pushed into the read when it
translates to a payload filter. `_split_key_bounds` separates the bounds from
the residual conjuncts, and the residual becomes one JSON filter for
`db.scan(where=...)`, so the filter runs inside the scan and `LIMIT` counts
matches rather than keys: `WHERE id > ? AND n > 500 ORDER BY id LIMIT 10` reads
ten matches instead of the range. A residual that cannot be expressed exactly
(`LIKE`, a pattern, a folding dialect's text, a SQLite ordered comparison) keeps
the read of the whole range, because a page taken before the filter could miss a
match. The exact SQL predicate still runs over the rows returned. On 50,000 rows
a residual page falls from 246.20 ms to 3.41 ms, the same page at `OFFSET 100`
from 242.18 ms to 3.91 ms, and a descending residual page from 234.92 ms to
3.37 ms.

`SELECT count(*)` never needs the rows. Two shortcuts cover it, both only when
the statement is one `count` with no `GROUP BY`, `HAVING`, `DISTINCT`,
`ORDER BY`, `LIMIT`, `OFFSET`, CTE, or set operation, and the argument is `*`, a
literal `1`, or a primary-key column, which is never null. A predicate that is
nothing but bounds on the one key column counts the key range directly, and the
quarter-table limit does not apply because the range is never walked. A payload
predicate counts the payload index's match set when that plan is exact, and a
conservative plan keeps the candidate loop, so the filter semantics do not
change. Both count only the queried table's keys; a `documents` namespace that
shares its store with prefixed tables keeps the row path when it cannot exclude
them from a range. On 50,000 rows `count(*)` over a full key range falls from
183.80 ms to 1.83 ms, a 50% range from 183.47 ms to 1.81 ms, a 4,167-row
`BETWEEN` from 489.38 ms to 1.84 ms, and `count(*) WHERE n > 500` from
146.99 ms to 7.25 ms. A conservative payload plan stays at the row path's own
cost. Inside a transaction both shortcuts decline, because a staged row is not
in the store key list or the payload index yet, so `count(*)` sees the rows the
transaction has written.

A count over a key range also carries the residual: the bounds become the range
and the rest of the predicate becomes the payload filter, so
`count(*) WHERE id > ? AND n > 500` is one range count intersected with one
payload plan instead of a read of the range. On 50,000 rows that falls from
201.67 ms to 6.85 ms, a `BETWEEN` variant from 502.36 ms to 4.86 ms, and a
full-range variant from 223.28 ms to 8.43 ms; a residual that does not translate
keeps the read of the range.

A `BETWEEN` count on a payload column answers from the ordered payload index,
not from a walk of the matches. The index filters its ordered values for one
table key window once per write and caches that sorted list, so each count is a
pair of bisections; `MyceliumKV.key_bounds()` lets a store that holds one table
skip the window test entirely without reading the sorted key list. At 100,000
rows and two tables a `count(*) WHERE price BETWEEN ? AND ?` falls from 1.856 ms
to 0.056 ms (SQLite 0.288 ms, PostgreSQL 1.890 ms, MySQL 1.419 ms). The cached
window list is dropped by any index mutation, so a count after a write sees it.
Report: `labs/reports/T349_SQL_WRITE_COUNT_FLOOR.md`.

A single-row `INSERT` that lists every column once and binds only positional
parameters skips the general row loop. `_insert_fast_plan()` pre-binds the key
slot, the vector slot, the per-column coercers, and the NOT NULL names once per
statement shape, and `_insert_fast()` builds the payload straight from `params`
before one `put()`. Anything else keeps the general path: a defaulted column, a
conflict clause, `RETURNING`, a trigger, a foreign key, a composite key, a
literal, or a `NULL` key on an autoincrement table. In one process with the path
switched off, 20,000 rows go from 56,586 to 88,820 rows/s (1.57x) and the gap to
`sqlite3` from 13.2x to 8.4x; every other floor is unchanged. The remaining
distance is the store's per-row vector validation and payload clone, which are
the DB contract.
Report: `labs/reports/T350_SQL_INSERT_ROW_PLAN.md`.

Every write throughput number in this section and in
`experiments/sql_read_write_floor` was measured with `auto_flush=False` (the
SQL engine's WAL journal sets that mode). The default `auto_flush=True` writes
a full snapshot after every statement: at 20,000 rows and `fsync=True`, a point
insert costs about 1,069 us instead of about 75 us with the WAL on and no
flush. That is the documented durability model, not a bug, and the default does
not change. A caller that wants throughput should open the store with
`auto_flush=False`, keep WAL enabled, or wrap writes in an explicit transaction
and accept that a crash before commit loses the uncommitted work. T382-SQL-945Z0
keeps this decision documented next to the write numbers, adds an internal
owned-batch commit path so transactions do not clone every staged vector and
payload twice, and closes the point delete floor with deferred ordered
compaction. A point delete marks its dense row position dead in O(1); dense
reads, index builds, and snapshots compact dead rows once in original row
order, and a large dead fraction triggers the same ordered compaction. On
20,000 rows the committed receipt measures point delete at 161.65 us (fast
lane) and 208.08 us (general lane) against 325.07 us for `sqlite3`, with no
storage-format change. Unordered `SELECT ... LIMIT` row order, WAL replay,
snapshots, payload indexes, and compact codes stay correct.

The key probe is chunked at `MAX_IN_KEY_VALUES` (10,000) keys so memory stays
bounded, and the exact SQL predicate still runs over the rows it returns, so an
extra condition cannot be skipped. A probe costs more per value than a scan
costs per row, so a list that covers a large part of the table declines to the
scan: above 1,000 values the executor compares the key count against the table's
row count and stops probing past a quarter of it (`MAX_KEY_PROBE_FRACTION`).
A 50,000-key sweep puts the crossover near 30% coverage (6.34x at 5%, 3.38x at
10%, 1.64x at 25%, 1.04x at 33%, 0.97x at 50%), so the quarter-table rule stands
within about 3% of the measured knee. A `NOT IN` complement walk pays the same
O(list) setup as the scan and saved no row work (0.99-1.05x from 30% to 97%
coverage), so `NOT IN` on a key keeps the scan (T307-SQL-K3Q7B). An `ORDER BY`
on one payload column with a `LIMIT` reads its page from the column's sorted
`(value, key)` list and fetches only those rows (T309-SQL-SR0MZ): on 100,000
rows `ORDER BY n LIMIT 10` falls from 288.3 ms to 2.08 ms, `DESC LIMIT 10` from
288.1 ms to 2.37 ms, `OFFSET 5000` from 313.7 ms to 29.31 ms, and a filtered
page from 11.49 ms to 2.56 ms. Ties keep key order in both directions, `NULL`
placement follows the dialect, and a page covering the whole table, a second
order key, an expression, a folded text column, or an inexact filter keeps the
sort. `SELECT DISTINCT col ... ORDER BY col` reads the distinct values straight
from the index (T311-SQL-JZP9S): on 100,000 rows it falls from 456.5 ms to
0.060 ms, and a filtered version from 14.41 ms to 3.43 ms. Without an `ORDER
BY` the row path emits values in first-seen order, so that shape, a
multi-column `DISTINCT`, and the key or vector column keep the scan. The primary
key may be the second `ORDER BY` item, since the index stores ties by key, so
`ORDER BY n, id LIMIT 10` and `ORDER BY n DESC, id DESC LIMIT 10` read the same
page (T313-SQL-KAH51): on 100,000 rows they fall from 440.7 ms to 1.92 ms and
from 454.0 ms to 1.90 ms. An integer key, a non-key second item, or a second
`NULLS` clause keeps the sort. A range on the ordering column starts the page at
its first matching value, so `WHERE n >= 500 ORDER BY n LIMIT 10` builds no
candidate set (T315-SQL-K9GV3): on 100,000 rows it falls from 324.7 ms to
0.160 ms and the text form from 119.5 ms to 0.167 ms. A comparison on another
column, `$or`, `$ne`, `$in`, `$exists`, a bool, or a bound of the wrong type
keeps the candidate path. `EXPLAIN` reports `estimated_candidates` as a bound for
a multi-condition filter: the smallest child count for `$and` and the sum for
`$or` (T317-SQL-JTXZJ), so the plan no longer materializes a key set to count
it. A two-range filter plans in 0.029 ms instead of 13.267 ms on 100,000 rows.

`UPDATE ... FROM` and `DELETE ... USING` match through an equality index
(T327-SQL-EERNJ). The equality conjuncts between the target and the source
(`t.id = s.id`, qualified or not, one or several columns) bucket the source
once, and each target row tests only its bucket; the exact predicate still runs
on every candidate, so the answers do not change. On 1,000 x 1,000 rows the
`UPDATE` falls from 5.447 s to 0.0208 s and the `DELETE` from 2.944 s to
0.0216 s; 5,000 x 5,000, which used to build 25M pairs, runs in about 0.1 s.
Without an equality pair the cartesian path stays and now fails fast above
1,000,000 target x source pairs with `54000` instead of running for minutes.
`UPDATE ... FROM` remains PostgreSQL and SQLite; `DELETE ... USING` remains
PostgreSQL-only.

A statement issued with its values inline gets a different text on every call,
so a parse cache keyed on the exact text can never hit. `literal_shape()` scans
the statement once and returns a literal-free shape key plus the values in order;
the shape cache keeps one parsed tree per key and `rebind_literals()` rebuilds it
with the new values, so a run of `INSERT ... VALUES (1, 'a')`, `VALUES (2, 'b')`
parses once (T340-SQL-SRG0E). A shape is only cached when the parser's literal
order and types agree with the text scan, so a folded, reordered, or dropped
literal keeps the exact-text path; comments, quoted identifiers, dollar quotes,
named parameters, and backslash escapes are refused up front. The select and
insert plan memos now key on the shape instead of the statement object, so they
keep hitting across a rebind. With the shape cache turned off and on in one
process, 20,000 single-row inserts by inline text go from 87.3 us to 42.9 us per
row (2.04x, 11.5k to 23.3k rows/s) and a varying-text point read from 175.0 us
to 85.7 us (2.04x). Bound parameters were already cached and do not change.
`python -m experiments.sql_statement_shape` measures both styles against
`sqlite3`; the receipt is `labs/data/sql_statement_shape_t340.json`.

An ordered comparison needs the payload index to prove the column holds one
storage class, and the planner read `store._payload_index` directly, so a range
on a fresh store was never pushed and the row scan that replaced it never built
the index: every later range query took the same slow path. The gate now builds
the index the way `payload_candidates` does, but only once a range is present, so
a key lookup or an ordered page does not pay for it. On a freshly loaded 50,000
row store `count(*) WHERE category = ? AND qty > ?` falls from 46 ms at 20,000
rows and 115 ms at 50,000, on every call, to a one-time 280 ms index build and
1.26 ms after it, which is 1.4x faster than `sqlite3`'s 1.86 ms. Persist the
index with `build_payload_index()` or `CREATE INDEX` to skip the build on
reopen.

An INSERT used to resolve the column type for every value it wrote: a
type-name lower, an affinity cache lookup, and a dispatch, five times per row.
`SqlAdapter.coerce_plan()` resolves one coercer per column when the insert plan
is built, and the SQLite adapter returns the affinity function itself. The row
loop also reads a positional tuple parameter directly (a short list still raises
`42P02`), passes `NULL` through without a call, and only scans accepted ids for
an `AUTOINCREMENT` table. On 100,000 rows a row-at-a-time load goes from 54,315
to 63,072 rows/s and 500-row statements from 73,605 to 87,084 rows/s.

A row used to be validated and cloned twice on its way to disk: once when a
transaction staged it, and again when the commit handed the same rows to
`write_batch`. `Transaction.commit` now goes through `_write_batch_owned`, which
promises the store that the vectors came back from `_vector(..., copy=True)` and
the payloads from `clone_payload`; the public `write_batch` is unchanged and
still validates, clones, and type-checks. Both doors share one implementation,
`MyceliumKV._write_batch(operations, owned=)`.

Single-row `INSERT` and single-row `UPDATE` stage through the same owned door,
because the executor built that row itself. Ownership means the plan's zero
vector is copied per row: one shared array would make every row of a batch the
same row.

The WAL then dominates. Two encoders carry it: `wal._write_vector` packs small
vectors with a cached `struct.Struct` instead of three NumPy dispatches, and
`wal._write_payload` compiles a flat-JSON writer per payload key order. The
payload writer only handles scalars and returns `None` for nesting, non-string
keys, and non-finite floats, so `json.dumps` still owns those and the fast lane
can only reproduce canonical bytes. Measured on 100k rows: `bulk_insert` 48,373
to 64,493 rows/s, `bulk_insert_batch` 81,324 to 94,530, and `txn_100` 9.26 to
8.37 ms per 100-row transaction. The vector finite check
also stopped paying two numpy dispatches to prove that a vector the SQL layer
had just filled with zeros was finite: a vector of 32 elements or fewer is
checked in Python. The pre-bound row layout now covers a repeated shape, so a
multi-row `INSERT` reads each row's parameter slice from one descriptor instead
of falling back to the general row loop; every row is still checked before any
is written, so a statement that collides part-way leaves nothing behind. On
100,000 rows a row-at-a-time load goes from 34,916 to 46,082 rows/s and a
1,000-row batch from 37,441 to 78,408 rows/s, which is 2.2x the row-at-a-time
lane instead of level with it. The remaining cost is per-row WAL encoding and
payload cloning in the store, not the SQL layer.

A primary-key read no longer walks the generic select machinery. A
single-table `SELECT` whose only predicate is `primary_key = <literal|param>`
is compiled once per statement shape, holding the table, the projection
columns, one compiled getter per column, and the predicate; a replay reads the
storage key, builds the row, and projects. Joins, CTEs, views, aggregates,
windows, `DISTINCT`, `ORDER BY`, composite keys, multi-conjunct predicates, and
a non-literal right side all stay on the general path, and DDL or a moved column
list drops the plan. A parameterized point read goes from 57.45 us to 20.04 us
and a literal one from 63.87 us to 18.80 us. `python -m
experiments.sql_read_write_floor` measures both configurations in one process
against `sqlite3`; the receipt is `labs/data/sql_read_write_floor_t341.json`.

The plan also owns the row builder, the table's storage prefix, the declared
Python type of the key column, and a result-column OID memo keyed by the row's
value-type tuple, so a replay rebuilds none of them. The predicate is re-checked
only when the bound value's type differs from the declared key type: with an
exact type match the storage key *is* the predicate, and the coercing forms
(SQLite affinity, `id = 5` against a `TEXT` key) still evaluate it. A quick memo
answers the `WHERE key = ?` shape without re-walking the statement, guarded by
table identity, alias, `has_view`, and `_is_virtual`, so a later `CREATE VIEW`
of the same name still falls back. Literal statements are keyed by their value
node rather than the shape alone, because a rebound literal is a fresh node per
statement text and one statement's literal plan must never answer another's.
Together these take a point read from 21.07 us to 8.59 us, which is parity with
`sqlite3` and 16x ahead of PostgreSQL on the same host. Report:
`labs/reports/T368_SQL_COMPARATIVE_PASS2.md`; tests:
`tests/test_sql_point_read.py`.

A point `UPDATE` reuses that rule. `UPDATE t SET ... WHERE primary_key =
<literal|param>` resolves its row from the storage key instead of walking the
predicate conjuncts, and uses the exact match as its predicate, so neither the
conjunct walk nor the per-row re-check runs. The fast path requires an
unqualified reference, a single equality, one primary-key column, and a literal
or bound value whose Python type is the declared key type; coercing values,
float and null values, composite keys, qualified references, and wider trees
keep the general path. At 100,000 rows an in-transaction update falls from 50.36
to 37.87 us (1.33x) with identical rows. `python -m
experiments.sql_point_update` measures both paths in one process; the receipt is
`labs/data/sql_point_update_t394.json`. Report:
`labs/reports/T394_SQL_POINT_UPDATE.md`; tests:
`tests/test_sql_point_update.py`.

A windowed exact count is still linear in its matches. `count(*) WHERE price
BETWEEN ? AND ?` on a prefixed table reaches `_ordered_count` with the table's
storage-key prefix as the window, and that function filters every entry in the
value slice by key. At 100,000 rows the count costs 1.3-2.1 ms. A prefix window
that covers the whole store cannot change a count, so the unbounded form, a
slice length, would answer it in constant time, but deciding coverage needs the
store's ordered key list and a count must not touch it. The fix belongs in a
key-sorted view inside `PayloadIndex`.

## Serving a portable snapshot

`python -m mycelium_ext.connectors.sql --portable --db SNAPSHOT.myc` serves a
portable `MYCS3`/`MYCS4` snapshot in place. `--portable` implies `--read-only`,
so writes and DDL answer `25006`. `mycelium serve-http --portable SNAPSHOT.myc`
is the same door over the JSON API, and `/health` reports `portable: true`
(T318-SQL-45K78). `--workers` and `--warm-index` are refused with `--portable`:
the replica cluster needs a writable snapshot, and a portable index is rebuilt
on open.

Both wire doors serve the artifact read-only by construction
(T324-SQL-0MMY0). `pg8000` and `pymysql` run the same checks in
`tests/test_sql_portable_wire.py`: `SELECT`, `SHOW`, and the catalog read the
snapshot, a write or DDL is refused, the artifact's SHA-256 is unchanged
afterwards, and no `.wal`, `.lock`, or delta file appears beside it. pgwire
answers SQLSTATE `25006`; the MySQL door maps it to `1290`
(`ER_OPTION_PREVENTS_STATEMENT`, the code a `--read-only` MySQL server sends),
where it previously fell through to `1105`.

The shared `/srv` fixture `srv/rust/tests/fixtures/corpus.mycs3` is also a SQL
oracle: `tests/test_srv_fixture_sql.py` requires a `WHERE` clause and the JSON
filter language the sidecar `search` takes to select the same keys on those
bytes, for `=`, `<>`, `>`, `>=`, `<`, `<=`, `IN`, `AND`, and `OR`
(T319-SQL-S2FQQ).

`ATTACH DATABASE '<path>' AS <schema>` also accepts a portable
`MYCS3`/`MYCS4` artifact. The attached schema is read-only, so a write answers
`0A000`, and the artifact is never modified. That lets one session join local
rows with a shipped snapshot (T320-SQL-3TGG5). A
prefix range costs a seek per value tuple, which is about a dozen scanned rows,
so it declines past a sixteenth of the table (`MAX_KEY_PREFIX_FRACTION`). On
36,000 rows a composite equality falls from 167 ms to 0.26 ms, a leading
equality from 161 ms to 0.29 ms, and a list covering the table stays at the
scan's own cost. On a 12,000-row single text key an 8% range falls from 40 ms
to 4.2 ms, a 100-row page from 52 ms to 0.7 ms, a 25% range from 40 ms to
12.3 ms, and a half or full range stays at the scan's own cost.

Parsing a literal-heavy statement is a measurable share of a bulk load, so the
tokenizer and the token cursor carry fast paths. Comment prefixes are checked
only for a character that can start one, multi-character operators are
dispatched by their first character instead of being tried in sequence, and
identifiers, numbers, and a string literal with no `''` escape are scanned with
one regex or `str.find` instead of a per-character loop. A literal followed by
`,` or `)` skips the expression precedence ladder, and a constant `IN` list is
folded once. The token stream, the dialect differences (MySQL backslash escapes
and `#` comments, SQLite `?` parameters), and the error for a character no
branch consumes are pinned by `tests/test_sql_tokenizer.py`.

Unsupported vector forms fail over to an exact scan and the plan records why:
`metric_not_indexed`, `descending_vector_order`, `no_limit`, or
`zero_limit`. A predicate that cannot be translated records
`where_not_pushable`. MySQL text comparisons use a case-insensitive collation,
so string predicates are evaluated by the adapter after the scan instead of
using the byte-ordered payload index. The planner never silently returns an
approximate answer.

A predicate that does not translate whole still narrows the scan. The planner
splits the top-level `AND` tree, translates each conjunct on its own, and keeps
the ones that translate as `where_partial`, so `WHERE tenant = 't1' AND
lower(title) = 'alpha'` reads the `tenant` candidates and then applies the whole
predicate to every row. Partial is a separate plan field, not a flag on `where`:
`where` is the only field that stands in for the predicate, so a reader that
ignores `where_partial` falls back to a correct full scan instead of trusting a
superset. An `OR` is one conjunct and is never split, because dropping a branch
would be wrong. The candidates must also at least halve the scan; below that the
plain ordered scan is cheaper, so the plan keeps the full scan. Counts,
aggregates, `DISTINCT` stops, and index fast paths are left off a partial plan:
they read a filter as the predicate, and a superset would over-count. A join
side predicate takes the same split in its collection scan, where each row is
still checked.

`EXPLAIN` shows the chosen strategy, index, source, pushed filter, `k`, limit,
offset, estimated candidates, budget, and fallback. For a join, the plan
reports a `nested_loop` join node; the executor uses hash buckets for a
single-column equality or `USING` join and nested loops for other join
conditions. A join that can use the vector index reports `vector_join` with the
driving table, the other alias, the join kind, and `k`; `EXPLAIN QUERY PLAN`
renders it as `SEARCH <table> USING INDEX <index>`. `EXPLAIN ANALYZE` adds the
actual rows, latency, command tag, and `SearchExplain` record from the budgeted
search. Join-side predicates that the
planner can translate use the payload index before the join; the SQL predicate
still runs as an exact guard, and unsupported predicates fall back to a scan.
A bounded equi-join also uses the distinct values from a filtered side as an
`$in` candidate filter on the other side's payload index. A left join only
prunes its right side, a right join only prunes its left side, and full joins,
composite keys, and unsupported key types still materialize the join side.

The `--budget` server flag accepts the same JSON as the Python
`SearchBudget`. For example:

```bash
python -m mycelium_ext.connectors.sql --db ./vectors.npz \
  --budget '{"max_candidates":256,"bytes_budget":4096,"recall_target":0.95}'
```

The `--calibration` server flag accepts a `mycelium-search-perf@1` receipt from
`experiments/search_perf.py`. A vector `ORDER BY` query then uses the measured
`nprobe` and candidate count instead of the index defaults, and `EXPLAIN
ANALYZE` reports the estimated recall. `Engine(calibration=...)` and
`sql.embedded` accept the same receipt, and `Engine.fork()` keeps it. A receipt
whose index or dimension does not match a database is ignored for that
database, so one catalog may mix calibrated and uncalibrated stores; the HTTP
server still validates its receipt against the primary database at startup.

A calibrated plan needs the vector index, so it does not apply to a search that
runs on the payload-index key path, and it does not apply inside a transaction:
a transaction reads its staged rows through an exact overlay scan, which
reports `fallback: "transaction_scan"` and recall `1.0`. A client that opens a
transaction per statement, which most DBAPI drivers do by default, therefore
sees exact scans until it commits or turns autocommit on.

`labs/data/sql_calibration_t275_60jf7.json` is a measured receipt for a 20k x
64D clustered synthetic corpus (32 clusters, noise 0.35, `nlist` 32, 71 plans,
chosen `nprobe` 2 at recall 1.0 for a 0.99 target). It was produced by:

```bash
python -m experiments.search_perf --corpus synthetic --count 20000 --dim 64 \
  --queries 100 --index e8ivf --recall-target 0.99 \
  --out labs/data/sql_calibration_t275_60jf7.json
```

The executor (T231) caches table key order until the next write, builds scan
rows from payloads, skips vector copies on join sides, and uses hash-bucket
join counts and fast count, group, and join aggregate paths. Qualified columns
resolve across joins and CTE joins; duplicate bare columns raise `42702`. In
the T231 probe on 50k rows at d8, a 25M-match join measured about 182 ms, its
count about 194 ms, an aggregate about 60 ms, and an ordered top-10 about
43 ms. T249 extends the join-key filter to a filtered right side: on 50k rows
at d8, `WHERE b.n = 123` falls from 46.26 to 6.94 ms and its count from 28.47
to 5.50 ms. T274 probes a primary-key join column by storage key and chunks a
payload join column, so a wide filtered side no longer materializes the other
side: 50k rows against 200k tenant rows, `WHERE d.n < 25000`, a materializing
join falls from 1,758 to 226 ms and its count from 703 to 128 ms; a 100-row
filter falls from 1,548 to 1.85 ms and its count from 571 to 0.74 ms.

Flat scans still materialize matching rows; ANN indexes avoid that for a
bounded top-k vector query. The vector join extends that to a two-table join:
on 50k x 64D with 100 tenants, the inner and left join top-10 measure about
1.0 ms where the scan join exceeds the 1M-row join cap (`54000`). At sizes the
scan join can run, 2k/5k/10k rows measure 0.63/0.68/0.97 ms against
33.44/83.86/171.34 ms (53x/123x/177x), with identical rows. Open SQL work is
narrower: `NOT IN` over a key and lists over `MAX_IN_KEY_VALUES` still scan, the
MySQL text-key prefix path waits behind collation folding. `min(col)` and
`max(col)` answer from the key order or a loaded payload index (T302-SQL-5APA3):
on 100k rows `min(n)` falls from 353.8 ms to 0.035 ms and
`min(n) WHERE s = 's7'` from 12.7 ms to 0.107 ms, with identical answers.
`GROUP BY` counts and `count(DISTINCT col)` read the payload index's posting
lengths (T305-SQL-WXK5N), in the same row order; a filtered group, another
aggregate, `HAVING`, or `ORDER BY` keeps the row path. `sum`, `avg`, `min`, and
`max` share one index pass (T306-SQL-Z8E5X). The live SQL frame in
[Mycelium docs live measurements](/mycelium/#live-measurements) carries the
current 100k-row timings from `labs/data/sql_index_counts_t305.json`. Sums and
averages need integer values, and MySQL's four-decimal integer average is
preserved. A float
column keeps the row path on purpose: `sum` over floats depends on the order the
rows are added, PostgreSQL and MySQL both accumulate naively, and the index can
only offer `value x count`, which is a different expression. Switching both
paths to a correctly rounded sum would make the answer order-independent and
about 25x faster, but it would also move every float total by an ulp or two away
from the engines this dialect targets. That is a compatibility decision to make
deliberately, not a performance patch.

Grouped aggregates over one table now read column views of the payloads
(T333-SQL-ENYQ0). The store keeps, per revision, a mask per table prefix, a
float64 view and a coded int32 view per field, and the id-to-key-order rank map,
all filled in one pass and all dropped by the next write. One table, a
`GROUP BY` over plain columns, `count`/`sum`/`avg`/`min`/`max` over one column, a
pushed payload filter, `ORDER BY` over a select position, and `LIMIT`/`OFFSET`
then answer from a mask and array reductions, in the same group order and with
the same `NULL` rules as the row path. `HAVING`, `DISTINCT` aggregates, CTEs,
set operations, windows, a MySQL text group key, a payload key spelled two
ways, a non-scalar value, and a store over 4,000,000 rows keep the row path; a
transaction has no views, so its staged rows stay exact. Float sums accumulate
in store id order, which is the order the grouped row path already used, so the
answers are identical rather than merely close, and they stay naive
accumulation rather than a correctly rounded sum. On 100,000 rows and 20
groups, `sum(n)` falls from 38.1 to 1.18 ms, `min`/`max` from 46.5 to 1.75 ms,
the five-aggregate shape from 44.2 to 2.82 ms, a group count from 6.1 to
0.93 ms, and `count(*) WHERE n > 500 GROUP BY s ORDER BY s LIMIT 5` from 17.0 to
0.39 ms; on a 50,000-row declared SQLite table the float group-by falls from
46.1 to 0.54 ms. Receipts: `labs/data/sql_group_index_100k_t333.json`,
`labs/data/sql_filtered_agg_50k_t333.json`. A
descending key-ordered `LIMIT` reads one page
(T296-SQL-MYVJM) and a `DISTINCT ... LIMIT` stops once the page is full
(T297-SQL-PHASF); both were follow-ups recorded at T294.

A grouped *join* aggregate reads the same views (T339-SQL-71BJ3). When both
sides are declared tables in one store, the join is an `ON a.x = b.y`
equality, the right side is unique on that key, and every select item is a
group column or `count`/`sum`/`avg`/`min`/`max` over columns, literals, and
`+ - *`, the answer is a mask per side, a match array from the right key codes
into the left key codes, and the same array reductions. A join key that is a
table's primary key is read from the storage keys, because a declared table
keeps that column out of the payload. `LEFT`/`RIGHT` joins, `HAVING`,
`DISTINCT`, windows, extra `ON` predicates, a duplicate right key, a filter
spanning both sides, and MySQL text group keys keep the row path. On 100,000
rows and 20 categories the filtered grouped join falls from 91.6 to 0.71 ms,
the unfiltered one from 1,086.5 to 2.06 ms, and a `sum(a.price * b.weight)`
from 1,476.6 to 2.47 ms. A float total here accumulates in store id order while
the row join accumulates in scan order, so a total can differ in its last
digits; counts, `min`, `max`, and integer sums are exact. The same change makes
the row cap count matched rows instead of pairs, so a fact table joined to a
small dimension table no longer fails at `54000` while its keyed output is
small. Receipt: `labs/data/sql_join_columns_t339.json`.

## Tests

```bash
python -m pytest -q tests/test_sql_engine.py tests/test_sql_c4.py tests/test_sql_corpus.py tests/test_sql_dialects.py tests/test_sql_migration.py tests/test_sql_pgwire.py tests/test_sql_planner.py tests/test_sql_vector_join.py tests/test_mysql_wire.py tests/test_mysql_pymysql.py
```

The wire tests drive startup, SSL refusal, simple reads and writes, an extended
query with portal suspension, MySQL packet sequencing, text result sets, error
packets, and multi-statement status flags using raw protocol bytes. A local
smoke with `psycopg` 3.3 (not a project dependency) also returned typed rows for
simple and parameterized queries. PyMySQL is the real MySQL client in the dev
test lane.

## Stage 2

The stage-2 surface is a **PostgREST-style HTTP read slice**. `GET
/rest/v1/{table}` runs over the same `Engine`, `Catalog`, and result types as
the SQL lane, with `select`, `eq`/`neq`/`gt`/`gte`/`lt`/`lte`/`like`/`ilike`
filters, `in.(...)`, `is.null|true|false`, `not.`, `order`, `limit` (at most
1000), and `offset`. Errors use the PostgREST envelope. The contract and limits
are in [POSTGREST.md](/mycelium/postgrest). Full Supabase Auth, RLS, Realtime, Storage,
and client library parity remain deferred. The
generic JSON API in [HTTP_API.md](/mycelium/http-api) is a separate surface and
is not the PostgREST contract. Do not add a second SQL parser or storage path
for HTTP. Dialect adapters live in `mycelium_ext/adapters/sql/dialect.py` and
configure the shared tokenizer and parser; they do not fork the engine.

## SQLite/D1 lane

SQLite and Cloudflare D1 are an active lane alongside PostgreSQL and MySQL, not
part of the MySQL adapter. `sql.embedded` is the in-process SQLite surface;
`sql.d1_http` is the remote D1 surface. The SQLite dialect is implemented for
the committed corpus:

- `sql/corpus/sqlite/corpus.json` - 64 executable cases;
- `sql/corpus/sqlite/planned.json` - no planned features;
- `sql/corpus/sqlite/unsupported.json` - 8 explicit non-goals;
- `labs/data/sql_corpus_sqlite_receipt.json` - 64/64 corpus pass;
- `labs/data/sqlite_corpus_plan.json` - plan receipt with `next_gate: done`.

`python -m experiments.sql_corpus --dialect sqlite` runs the corpus. A step may
use `{extra:<name>}` to refer to the temporary file for an `extra_tables`
entry, which is how the `ATTACH DATABASE` case gets a second snapshot. The
dialect enables `?`, `?NNN`, and `:name`/`@name`/`$name` parameters, `/* */`
comments, `LIMIT offset, count`, `LIMIT -1` as unlimited, `RETURNING`, ASCII
case-insensitive `LIKE`, `CASE`, `typeof()`, `sqlite_version()`, `ifnull()`,
`INSERT OR REPLACE`, `INSERT OR IGNORE`, and `ON CONFLICT DO NOTHING|UPDATE`
with `excluded.*`. `ON CONFLICT` targets must be the primary key. `NULL` sorts
first in ascending order, matching SQLite.

DDL is shared across the three dialects. A table needs one or more text or
integer primary-key columns and an optional vector column; `NOT NULL` is
enforced for declared columns.
The declared schema is stored in `<database>.schema.json`, so an empty table
survives a reopen. The sidecar is not inside the snapshot; copy it with the
database when moving or backing up a SQLite-schema database. `CREATE TABLE`
adopts an inferred schema on an existing collection, and a later duplicate
fails with SQLSTATE `42P07`. `DROP TABLE` deletes that table's rows and writes
the schema sidecar, so the table stays gone after a reopen. DDL inside a
transaction fails with SQLSTATE `0A000`.

Schema version 3 stores a `tables` list. The original `documents` table keeps
prefix `""`; a new table `notes` uses prefix `"notes\x1f"`. The separator is
reserved in the unprefixed table and a key containing it fails with SQLSTATE
`22023`. A vectorless table stores a hidden zero vector because every
Mycelium record has one; `SELECT *` does not expose it. Version 1 and version 2
schemas still load as single-key tables; a missing `key_columns` list means
`[key]`, so their storage keys do not change.

SQ3 adds the SQLite catalog and connection state. `sqlite_master` and
`sqlite_schema` expose the catalog tables and their implicit `<table>_pkey`
indexes; extra read-only collections are not in the main catalog.
`rowid` maps to the primary key for explicit references but is not part of
`SELECT *`. `last_insert_rowid()` returns the last key written on the
connection, and `changes()` returns the affected-row count of the last
`INSERT`, `UPDATE`, or `DELETE`. `PRAGMA table_info`, `index_list`, and
`database_list` are read-only; `table_info` and `index_list` return no rows for
a missing table. `table_xinfo`, `foreign_keys`, `journal_mode`, `synchronous`,
`user_version`, `schema_version`, `application_id`, `page_size`, `page_count`,
`freelist_count`, `encoding`, `integrity_check`, and `compile_options` are also
available. SQ12 adds write-side setters for `user_version`, `application_id`,
`journal_mode`, `synchronous`, and `foreign_keys`. Other `PRAGMA` names fail
closed with SQLSTATE `0A000`.

SQ4 adds the D1-style HTTP surface in `mycelium_ext/connectors/http_api_server.py`.
`POST /query` and `POST /execute` always use the SQLite grammar, accept
`{"sql": "...", "params": [...]}`, and return the D1 envelope
`{"success", "errors", "messages", "result"}`. Each result page carries
`results` as objects and `meta` with `changed_db`, `changes`, `last_row_id`,
`rows_read`, `rows_written`, `size_after`, and timing. `/d1/query`,
`/d1/execute`, `/v1/d1/query`, and `/v1/d1/execute` are aliases. The endpoints
reuse the same `Engine` and `Catalog` as `/v1/query`; they do not add a second
parser. Transaction statements (`BEGIN`, `COMMIT`, `SAVEPOINT`) and
`ATTACH`/`DETACH` are still rejected on the D1 endpoint. Mycelium keys are text,
so `meta.last_row_id` is the written key string rather than SQLite's integer
rowid. A JSON array body is
a D1 batch of up to 100 statements. SQ7 executes the whole batch in one
transaction: every statement commits together or rolls back on the first
failure, and later statements see earlier writes. DDL is accepted only as a
single statement; a batch that contains DDL fails with `0A000` rather than
claiming atomicity. A D1 batch forks the server engine and keeps its
connection-local PRAGMA settings, so `PRAGMA foreign_keys = ON` applies inside
the batch transaction. The D1 receipt is 16/16.

SQ5 adds SQLite dynamic type affinity.
`mycelium_ext/adapters/sql/sqlite/affinity.py` applies the INTEGER, REAL, TEXT, BLOB, and NUMERIC
affinity rules, including lossless integer conversion and text that stays text
when it is not numeric. The declared type is preserved in
`<database>.schema.json`, so `VARCHAR(255)` and `DECIMAL(10,2)` survive a
reopen and appear in `PRAGMA table_info`. Comparisons apply the column
affinity and order mixed storage classes as SQLite does; ordered range
predicates fall back to an exact scan instead of a numeric payload-index
pushdown. `EXPLAIN QUERY PLAN` returns the SQLite `id`, `parent`, `notused`,
and `detail` columns. `RETURNING` is covered for `INSERT`, `UPDATE`, and
`DELETE`.

SQ8 adds read-only views to SQLite. `CREATE VIEW [IF NOT EXISTS] name
[(column, ...)] AS SELECT ...` stores the query in the schema sidecar and
supports nested views, set operations, and recursive CTEs. `DROP VIEW [IF
EXISTS]` removes the definition. A circular view fails closed and a view cannot
be a write target. SQLite returns a `type = 'view'` row from
`sqlite_master`/`sqlite_schema`, keeps `CREATE TEMP VIEW` in memory, and rejects
view DDL in a D1 batch. T230 extends the same view store to PostgreSQL and
MySQL, which expose views as `VIEW` rows in `information_schema.tables`.

SQ9 adds single-statement triggers. `CREATE TRIGGER [IF NOT EXISTS] name
[BEFORE|AFTER] {INSERT|UPDATE|DELETE} ON table [FOR EACH ROW] [WHEN ...] BEGIN
<one INSERT, UPDATE, DELETE, or SELECT>; END` stores the definition in the
schema sidecar, returns a `type = 'trigger'` row from `sqlite_master`, and
supports `NEW`/`OLD` row references. `DROP TRIGGER [IF EXISTS]` removes it. A
trigger does not recursively invoke itself; a `CREATE TEMP TRIGGER` stays in
memory. D1 accepts trigger DDL as a single statement and rejects it in a batch.

SQ10 adds the in-process `sql.embedded` connector. It opens a `MyceliumDB`,
builds the shared `Catalog` and `Engine`, and exposes `execute`, `query`,
`begin`, `commit`, `rollback`, and `transaction()` without HTTP. It uses the
same schema, views, triggers, transactions, and one-writer lock; it does not
read or write a SQLite file. `sqlite` aliases `sql.embedded`; `d1` remains the
HTTP surface.

```python
from mycelium_ext.connectors import get_connector

with get_connector("embedded").connect("vectors.npz", dim=8) as sql:
    sql.execute("CREATE TABLE documents (id TEXT PRIMARY KEY, embedding BLOB)")
    sql.execute(
        "INSERT INTO documents (id, embedding) VALUES ('a', '[1,0,0,0,0,0,0,0]')"
    )
    print(sql.query("SELECT id FROM documents").rows)
```

`connect()` requires `dim` only when it creates a new database. A read-only
session uses `readonly=True` and still rejects writes through the engine.

SQ11 adds `ATTACH DATABASE` over another Mycelium snapshot. SQ19 later makes
the attached snapshot writable; see below.

```sql
ATTACH DATABASE 'other.npz' AS other;
SELECT d.id, o.name
FROM documents AS d
JOIN other.documents AS o ON d.id = o.id;
PRAGMA database_list;
SELECT type, name FROM other.sqlite_master;
DETACH DATABASE other;
```

`PRAGMA table_info(other.documents)` and `other.sqlite_master` resolve inside
the attached schema. The path must be a Mycelium snapshot; `.sqlite` /
`.sqlite3` paths, the primary path, reserved schema names, duplicate schema
names, and missing or invalid files fail closed. D1 and the stateless HTTP query
endpoint reject `ATTACH`; use the in-process connector for it. Attached views
and triggers are rejected with `0A000` rather than resolved against the wrong
catalog. The attached handles close on `DETACH` and on session close.

SQ12 adds durable documented `PRAGMA` setters:

```sql
PRAGMA user_version = 7;
PRAGMA application_id = 12345;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
```

`user_version`, `application_id`, and `journal_mode` persist in
`<database>.pragma.json` and survive a reopen. The setters validate their
inputs, return the new `journal_mode` as a row, and reject read-only stores
(`25006`), transactions (`0A000`), and attached schemas (`0A000`).
`synchronous` and `foreign_keys` stay connection-local, matching SQLite.
The `synchronous` value is held per engine, but the underlying `store.fsync`
switch is shared by the database, so two engines do not get independent fsync
policies. `schema_version` and the other catalog PRAGMAs stay read-only.
`PRAGMA legacy_alter_table` and `PRAGMA recursive_triggers` are also
connection-local and accept `0`/`1` or `ON`/`OFF`. With
`legacy_alter_table=ON`, `ALTER TABLE ... RENAME TO` updates the table,
foreign-key parents, and trigger `ON` targets, but leaves view and trigger
body references unchanged. With it `OFF`, those references are rewritten.
`recursive_triggers` defaults to `0`, which suppresses re-entry into an active
trigger; `1` allows recursive and cross-trigger re-entry up to the engine
depth limit.

SQ13-SQ16 make the settings functional:

- `synchronous = OFF|NORMAL|FULL|EXTRA` maps to `store.fsync`. `OFF` requires
  `MYCELIUM_SQL_ALLOW_UNSAFE_FSYNC=1`; `NORMAL` is conservative because
  Mycelium has one durability switch.
- `journal_mode = wal` keeps the append/replay WAL and disables snapshot-on-
  write. `delete`, `memory`, and `off` flush and remove the WAL;
  `truncate` and `persist` flush and leave a zero-byte WAL marker. All
  non-`wal` modes use atomic snapshot-on-write.
- Foreign-key DDL is parsed, persisted, and enforced on `INSERT`, `UPDATE`, and
  `DELETE`. `PRAGMA foreign_key_list(table)` returns SQLite-shaped rows and
  `PRAGMA foreign_key_check[(table)]` reports orphan rows without writing.
- Multiple tables share one snapshot through per-table key prefixes, which is
  what makes cross-table foreign keys possible.

```sql
CREATE TABLE parents (
    id TEXT PRIMARY KEY,
    name TEXT
);

CREATE TABLE children (
    id TEXT PRIMARY KEY,
    parent TEXT REFERENCES parents(id) ON DELETE CASCADE,
    name TEXT
);

PRAGMA foreign_keys = ON;
INSERT INTO parents (id, name) VALUES ('p', 'Parent');
INSERT INTO children (id, parent, name) VALUES ('c', 'p', 'Child');
DELETE FROM parents WHERE id = 'p';  -- cascades to children
PRAGMA foreign_key_check;
```

Supported actions are `NO ACTION`, `RESTRICT`, `CASCADE`, `SET NULL`, and
`SET DEFAULT`; `SET DEFAULT` uses the declared column default, or `NULL` when
none exists. `ON UPDATE` actions run when a parent primary key changes.
`INSERT OR REPLACE` and `REPLACE INTO` run the parent-side `ON DELETE` plan
before reinserting the row. `CASCADE` deletes children, `SET NULL` and
`SET DEFAULT` update them, and `RESTRICT` fails with `23503`. `NO ACTION`
succeeds because the same parent key is reinserted. Child cascade triggers
fire; the replaced parent row does not fire a delete trigger, matching
SQLite's default `recursive_triggers` behavior.
`DEFERRABLE INITIALLY DEFERRED` constraints are checked at `COMMIT`;
`INITIALLY IMMEDIATE` and `NOT DEFERRABLE` are checked at statement end. A
foreign key must target the parent primary key, and a missing parent table
fails closed. Self-referential `ON UPDATE` actions fail closed. `MATCH` is
parsed and ignored, matching SQLite's own behavior.

Composite keys use a structured storage key, not concatenated text. The hidden
key is `\x1e` plus a compact JSON array of typed components
(`["s", ...]`, `["i", ...]`, `["f", ...]`, `["b", ...]`, `["x", ...]`,
`["n"]`), so a value containing the table separator cannot collide with
another row. The primary-key columns remain in the payload and are projected
back on read. `INSERT`, `UPDATE`, `DELETE`, `ON CONFLICT`, `rowid` display,
`PRAGMA table_info` ordinals, and `PRAGMA foreign_key_list` all understand the
composite key:

```sql
CREATE TABLE parts (
    sku TEXT,
    region TEXT,
    name TEXT,
    PRIMARY KEY (sku, region)
);

CREATE TABLE shipments (
    id TEXT PRIMARY KEY,
    sku TEXT,
    region TEXT,
    FOREIGN KEY (sku, region) REFERENCES parts(sku, region)
        ON DELETE CASCADE ON UPDATE CASCADE
);
```

Composite primary keys reject `AUTOINCREMENT` and any missing key component
with `23502`. Duplicate composite keys fail with `23505`. A composite foreign
key must name every parent primary-key column in the same order; a shorter,
longer, or reordered target fails with `0A000`.

SQ19 makes `ATTACH DATABASE` open another Mycelium snapshot read-write. DML
and DDL work through the schema prefix, but attached writes are rejected inside
a transaction and do not share an atomic commit with the primary database.
Attached views and triggers fail closed.

PostgreSQL and MySQL keep their strict coercion; the SQLite-only forms are not
accepted by those dialects. No `.sqlite` / `.sqlite3` file is read or written.
See `labs/PRD_SQLITE.md`, `labs/reports/SQ1_SQLITE_SELECT.md`,
`labs/reports/SQ2_SQLITE_DDL.md`, `labs/reports/SQ3_SQLITE_CATALOG.md`,
`labs/reports/SQ4_SQLITE_HTTP.md`, `labs/reports/SQ5_SQLITE_AFFINITY.md`,
`labs/reports/SQ7_D1_TRANSACTIONS.md`, `labs/reports/SQ8_SQLITE_VIEWS.md`,
`labs/reports/SQ9_SQLITE_TRIGGERS.md`, `labs/reports/SQ10_SQL_EMBEDDED.md`,
`labs/reports/SQ11_ATTACH_DATABASE.md`,
`labs/reports/SQ12_PRAGMA_SETTERS.md`,
`labs/reports/SQ13_PRAGMA_SEMANTICS.md`,
`labs/reports/SQ17_SQ19_SQLITE_SEMANTICS.md`,
`labs/reports/SQ20_COMPOSITE_KEYS.md`,
`labs/reports/SQ21_REPLACE_FK.md`,
`labs/reports/SQ22_RENAME.md`, and
`labs/reports/C8_SQL_COMPLETION.md`. The durable PRAGMA/FK contract is
`labs/PRD_SQLITE_PRAGMAS.md`.

## Connectors, adapters, and `/srv`

The engine-side boundary is explicit and SQL is one family inside it. The old
`mycelium/sql/` package is retired; `python -m mycelium.sql` is now
`python -m mycelium_ext.connectors.sql`. The core `mycelium` package never
imports `mycelium_ext`; SQL is optional at runtime.

- `mycelium_ext/adapters/` owns the generic `Adapter` contract, the registry, and
  family registration. `adapters/sql/` owns PostgreSQL, MySQL, and SQLite
  dialect semantics plus the shared SQL family implementation: `dialect.py`,
  `types.py`, `parser.py`, `planner.py`, `catalog.py`, and `executor.py`.
  SQLite affinity lives at `adapters/sql/sqlite/affinity.py`.
- `mycelium_ext/connectors/` owns the generic `Connector`, `Principal`, `Binding`,
  `Session`, and `ConnectorSpec` contracts. `connectors/sql/` owns
  `sql.pgwire`, `sql.mysql_wire`, `sql.d1_http`, and `sql.embedded`; the packet
  implementations live in `pgwire_server.py` and `mysql_wire_server.py`,
  `embedded.py` owns the in-process connector, and `__main__.py` is the SQL
  runner. `connectors/http_api.py` is the
  adapter-agnostic `http.api` surface. The D1 `/query` and `/execute` handlers
  live in `connectors/sql/d1_http.py` and are mixed into the HTTP handler.
- Canonical ids are namespaced: `sql.postgres`, `sql.mysql`, `sql.sqlite`,
  `sql.pgwire`, `sql.mysql_wire`, `sql.d1_http`, `sql.embedded`, and `http.api`.
  Short aliases such as `postgres`, `pgwire`, `d1`, `embedded`, `local`, and
  `http` remain available; `sqlite` now aliases `sql.embedded`.
- `mycelium_ext/srv/` owns the typed sidecar contract. `SrvRegistry` is a closed
  function registry; `builtin_registry()` exposes `echo`, `l2_topk`, and
  store-bound `count`/`store_stats`. Reserved names such as `eval` and `exec`
  are never callable.
- `srv/` is the process contract and language implementations. The Python Vant
  sidecar remains the compatibility path and now serves `/call`; the Vant
  connector adds `callAsync()`, and `srv/julia/` is the optional second-runtime
  spike with the same `l2_topk` golden vector.

The registry receipt is `labs/data/connector_matrix.json`:

```bash
python -m experiments.connector_matrix
python -m experiments.connector_matrix --check
```

Supported pairs are `sql.pgwire` x `sql.postgres`,
`sql.mysql_wire` x `sql.mysql`, `sql.d1_http` x `sql.sqlite`,
`sql.embedded` x `sql.sqlite`, and `http.api` x all three adapters. The
`sqlite_file` file-format connector remains out of scope; `sql.embedded` is
in-process SQLite dialect over Mycelium snapshots. See
`labs/PRD_CONNECTORS.md` and `srv/CONTRACT.md`. The extension contracts are in
[Extension contracts](/mycelium/extensions), [Adapters](/mycelium/adapters),
[Connectors](/mycelium/connectors), and [`/srv` and EFI](/mycelium/srv).
