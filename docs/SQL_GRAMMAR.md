---
permalink: sql-grammar
layout: default
title: "SQL grammar"
description: "Supported SQL grammar for the PostgreSQL, MySQL, and SQLite dialects, with execution and safety notes."
---

# SQL grammar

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
- Functions and aggregates: see [SQL functions](/mycelium/sql-functions) for the complete function allowlists, scalar and aggregate semantics, JSON, table, and set-returning functions.
- `ORDER BY` one or more expressions or select-list positions, `ASC`/`DESC`,
  and `NULLS FIRST`/`NULLS LAST` (PostgreSQL and SQLite; MySQL rejects them);
  select aliases are usable in `ORDER BY`. Without an explicit `NULLS` clause,
  PostgreSQL sorts `NULL` last ascending and first descending, while MySQL and
  SQLite sort `NULL` first ascending and last descending.
- Vector order: `ORDER BY embedding <-> $1` or
  `ORDER BY vector_distance(embedding, $1, 'l2'|'cosine')`.
- A `LIMIT` page ordered by one indexed column, optionally tie-broken by the
  primary key, reads the payload index's sorted `(value, key)` list and fetches
  only page rows; the shape compiles once per statement. Ties follow the declared
  direction (integer keys numeric, text keys in key order); undeclared tie groups
  return in storage-key text order, so add the tiebreak when order matters. A
  predicate of only ordering-column bounds reads from the SQL tree; anything else
  uses the translated candidate path. Ordered pages select tie runs from sort keys
  precomputed once per state. A text operand takes its column's affinity: a declared
  column outranks an untyped implicit `documents` column, so `WHERE id = '2'` on an
  INTEGER key compares numbers, not text.
- `LIMIT` and `OFFSET`, plus PostgreSQL `LIMIT ALL`, `OFFSET n [ROW|ROWS]`, and
  `FETCH FIRST|NEXT [n|ALL] ROW|ROWS ONLY`. The `OFFSET` unit is optional, and
  `OFFSET` may precede `LIMIT`. MySQL's `LIMIT offset, count` stays MySQL-only.
  `FETCH ... WITH TIES` is `0A000`: the extension needs the last row's sort key in
  every plan, which set-operation and vector paths do not carry. `Dialect.limit_all`
  and `Dialect.fetch_clause` gate the shapes, so MySQL and SQLite answer `42601`;
  `FETCH`, `FIRST`, `NEXT`, `ONLY`, and `TIES` stay non-reserved identifiers and
  never close a table reference as an implicit alias.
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
- Named windows. `WINDOW name AS (spec) [, ...]` defines a window that `OVER name`
  reuses; `name AS (base ORDER BY ... frame)` may build on an earlier name and
  inherits its partition. It cannot specify its own `PARTITION BY`, and may add
  `ORDER BY` or a frame only when the base lacks that clause and cannot override one
  the base has. Unknown, forward, or self names are `42P20`; duplicate names `42710`;
  unused definitions are accepted. Named windows work in every window dialect.
- Grouping sets. `GROUP BY GROUPING SETS ((a, b), (a), ())`, `ROLLUP (a, b)`, and
  `CUBE (a, b)` expand to one grouped pass per set; a column outside the current set
  reads as `NULL`, and `GROUPING(column)` returns 1 for that row and 0 otherwise.
  MySQL keeps `GROUP BY ... WITH ROLLUP` and rejects grouping constructs (`GROUPING
  SETS`, `ROLLUP (...)`, `CUBE (...)`, `GROUPING()`) with `42601`; SQLite rejects all
  with `42601`. Both record `grouping-sets` in `unsupported.json`. `HAVING`, `ORDER
  BY`, and aggregates see the expanded rows like a plain `GROUP BY`.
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
  whole rows with scalar-subquery rules: at most one row (`21000`), empty result
  unknown, column count matching the left operand (`42601`). It works in `WHERE`,
  `JOIN ... ON`, `IS [NOT] DISTINCT FROM`, and `ROW_TO_JSON`; `x op ANY|ALL (SELECT
  ...)` takes the same row shape. `SELECT (SELECT 1, 2)` answers `(1,2)`. MySQL and
  SQLite stay scalar-only (`Dialect.row_subquery`) with `42601`. Two divergences:
  `(a, b) = (SELECT x)` raises `42804` instead of PostgreSQL `42601`, and
  `((SELECT 1, 2)).f2` stops at parse time with `42601`. `pg_typeof(ROW(...))`
  reports `record`.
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
- Implicit cross joins in the `FROM` list: `FROM a, b` and longer chains join
  every item in order, so `FROM documents d, generate_series(1, 2) AS g(n)`
  works in all three dialects. An explicit `CROSS JOIN` is equivalent.
- A derived table may name columns: `FROM (SELECT 1, 2) s(a, b)` renames
  them; a mismatch is `42P10` (`table s has 2 columns available but 1 columns
  specified`). Names work with `SELECT *`, qualification (`s.a`), `WHERE`,
  aggregates, and nesting. All three dialects accept this shared grammar because
  it cannot change the meaning of a query that parsed before.
- PostgreSQL `ILIKE` and `SELECT DISTINCT ON (...)`.
- `RETURNING` on `INSERT`, `UPDATE`, and `DELETE`, including `*`,
  `table.*`, expressions, and aliases. The returned rows are the inserted,
  updated, or deleted rows; an empty match returns columns with no rows.
- `EXPLAIN [ANALYZE] [VERBOSE] [ ( FORMAT JSON ) ] SELECT ...`; the result is
  one `QUERY PLAN` JSON column. `ANALYZE` executes the query and adds row,
  latency, tag, and search-explain fields.

Every other statement fails with a SQLSTATE error. `NATURAL` joins, multi-statement triggers,
`INSTEAD OF` triggers, `UPDATE OF` triggers, and full-text search are not supported. Read-only views
exist in all three dialects; single-statement triggers remain SQLite-only. Writes autocommit outside
a transaction block.

A single-column equality or `USING` join key uses hash buckets; other join conditions, cross joins,
and multi-column `USING` use nested loops. For an inner join, a filtered side with no pushed
predicate on the other side probes it with distinct join keys before materialization. A
single-column primary-key join column is probed by storage key (the key is not in the payload);
other join columns use the payload index as an `$in` candidate filter in chunks of at most 4,096
distinct key tuples, and composite keys use a per-tuple `$or` of equality parts. The probe covers at
most 262,144 distinct key tuples and keeps the same alias predicates on both sides. Left joins prune
only the right side and right joins only the left, so unmatched preserved rows stay. Vector keys,
text under a non-binary collation, CTEs, views, full joins, and larger key sets fall back to the
full side; a chunked probe over a target of at most 10,000 rows keeps the single indexed scan.
Materialized joins run in memory and fail with SQLSTATE `54000` above an estimated 1,000,000 pairs;
add a selective `WHERE` or smaller relation. Statement text caps at 4,000,000 characters; string and
blob results at 1,000,000 units; regex patterns at 4,096 characters and regex inputs at 1,000,000
characters; JSON containment depth at 100; JSON paths at 256 components or 4,096 characters. These
limits fail with SQLSTATE `54000` or `22023` rather than allocating without bound. An inner
equi-join `COUNT(*)` answers from hash buckets without materializing rows, and a limited query with
pushable predicates can stop once it has enough rows. Tables in the primary database and attached
SQLite schemas are writable; attached writes are rejected inside a transaction and do not share an
atomic commit with the primary database. A catalog may also expose additional tables backed by
separate read-only stores, as in the corpus's cross-collection join.

PostgreSQL and MySQL grouped selects must put every non-aggregate column in `GROUP BY`; otherwise
the query fails with SQLSTATE `42803`. SQLite allows a bare column and reads it from an arbitrary
row in the group. An empty aggregate input returns `count = 0` and `NULL` for `sum`, `avg`, `min`,
and `max`.

A derived table needs an alias. Qualified columns (`d.id`, `t.name`) resolve across joins, as do
CTE joins. Unqualified duplicate names across joined relations are ambiguous (SQLSTATE `42702`);
use the table alias. `USING` hides the duplicate right-hand column from an unqualified `SELECT
*`, but `right_alias.column` remains available.

## Safety

- `INSERT`, `UPDATE`, `DELETE`, and DDL are enabled by default; `--read-only` rejects them with
  SQLSTATE `25006`. DDL shares the write guard and fails inside a transaction with `0A000`.
- Writes autocommit under the Mycelium single-writer lock. There is no rollback after a multi-row
  statement starts writing. `SET autocommit` is a no-op; use explicit `BEGIN`/`COMMIT`/`ROLLBACK`.
- `GLOB` uses the greedy `LIKE` matcher shape: `*`, `?`, `[...]` classes, `^` negation, a leading
  `]` literal, and an unterminated class matching nothing. It is case-sensitive and ignores
  collations.
- `LIKE` uses a wildcard matcher, not a backtracking regex: `%` and `_` are the only wildcards.
  `ESCAPE` is supported; PostgreSQL and MySQL also default to backslash. Literal and `%`-only
  patterns use a string-search fast path; `_` and explicit escapes use the general matcher. A
  PostgreSQL pattern ending with the escape character raises `22025`; SQLite and MySQL return false.
- `CAST(... AS BLOB)` and `CAST(... AS BYTEA)` return bytes; text encodes as UTF-8 and other values
  use their text representation.
- Authentication is trust-only; bind to `127.0.0.1` or a trusted network and never expose this port
  to the public internet. The server has no TLS; use a local proxy for transport encryption.
- The parser rejects unknown syntax instead of guessing; unknown tables, columns, functions, and
  codecs fail closed.

See also [SQL functions](/mycelium/sql-functions), [SQL dialects](/mycelium/sql-dialects), [SQL error codes](/mycelium/sql-errors), and the [SQL overview](/mycelium/sql).
