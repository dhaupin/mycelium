# T441-SQL-HB1TX .. T446-SQL-VM51H - six SQL grammar gaps closed

**Status:** implemented on a topic branch; corpora and the full Python suite are
green.

Six forms that PostgreSQL, MySQL, and SQLite users write were still missing from
or untested in the SQL surface. This batch closes all six, with a corpus case and
a test file for each.

| key | form | dialects |
| --- | --- | --- |
| T441-SQL-HB1TX | named `WINDOW` clause | all three |
| T442-SQL-T0HGS | `GROUPING SETS` / `ROLLUP` / `CUBE` / `GROUPING()` | PostgreSQL |
| T443-SQL-A6AXP | `SELECT ... FOR UPDATE` and friends | PostgreSQL, MySQL |
| T444-SQL-ZKH67 | `CREATE TEMPORARY TABLE` | all three |
| T445-SQL-P17Q2 | `DEFAULT` inside `INSERT ... VALUES` | all three (already worked; now pinned) |
| T446-SQL-VM51H | `VALUES` as an expression subquery | PostgreSQL, SQLite; MySQL `ROW(...)` |

## T441 - named windows

`WINDOW name AS (spec) [, ...]` after the `HAVING`/`ORDER BY` region defines
windows that `OVER name` reuses. A definition may build on another name
(`w AS (base PARTITION BY tenant)`), which is the PostgreSQL rule that a window
referring to a name inherits its partition, order, and frame and may add a frame
of its own. The parser resolves names as it parses, so:

- an unknown name is `42P20` (`window "nope" does not exist`);
- a duplicate name is `42710`;
- a forward reference is `42P20`, because the definition is not in scope yet;
- an unused definition is accepted, matching PostgreSQL.

`SELECT id FROM t WINDOW w AS (ORDER BY id)` was checked against PostgreSQL
semantics twice: the unused-window case is legal, and the missing-window case is
the error a user sees.

Tests: `tests/test_sql_named_windows.py` (18).

## T442 - grouping sets

`GROUP BY GROUPING SETS ((a, b), (a), ())`, `ROLLUP (a, b)`, and `CUBE (a, b)`
expand into one grouped pass per set. A column outside the current set reads as
`NULL`, and `GROUPING(column)` answers 1 for those rows and 0 otherwise, so a
`NULL` total row is distinguishable from a real `NULL` group. `HAVING`,
`ORDER BY`, `FILTER`, and window functions see the expanded rows exactly as they
see a plain `GROUP BY`.

The expansion is deterministic and follows PostgreSQL: `ROLLUP (a, b)` is
`(a, b), (a), ()`; `CUBE (a, b)` is every subset in that same left-to-right
order. Reading a `ROLLUP` result back with `ORDER BY` is where the first draft of
the test was wrong, not the engine: the total row carries `NULL`, and each
dialect sorts `NULL` where it normally sorts it (last for PostgreSQL, first for
MySQL), so the expectation, not the code, had to change.

Dialect matrix: PostgreSQL only. MySQL keeps `GROUP BY ... WITH ROLLUP` and
rejects `GROUPING SETS`/`CUBE`/`GROUPING()`; SQLite rejects all three. Both record
it in `sql/corpus/<dialect>/unsupported.json` as `grouping-sets` so the
conformance receipt counts it as a deliberate non-goal.

Tests: `tests/test_sql_grouping_sets.py` (17).

## T443 - locking clauses

`SelectStatement.locking` and `locking_of` carry
`FOR UPDATE | FOR NO KEY UPDATE | FOR SHARE | FOR KEY SHARE`, with `NOWAIT`,
`SKIP LOCKED`, and PostgreSQL `OF table`. The clause is parsed after
`ORDER BY`/`LIMIT`/`OFFSET`, which is the order the dialects require.

The engine has one writer per path, an explicit writer lock, and no row-level
locks, so a locking clause cannot lock anything. Accepting the syntax is
deliberate: a migration tool or an ORM emits `FOR UPDATE` in ordinary reads, and
a hard error there stops a workload that would otherwise run correctly. The
documented contract says exactly that, so nobody reads acceptance as a lock
guarantee.

Dialect hooks: `supports_locking_clause()` is true for PostgreSQL and MySQL and
false for SQLite; `supports_locking_of()` is PostgreSQL only, since MySQL has no
`OF`. A locking clause on a set operation is refused in every dialect, because
PostgreSQL refuses it too.

Tests: `tests/test_sql_locking_clause.py` (22).

## T444 - temporary tables

`CREATE TEMPORARY TABLE` / `CREATE TEMP TABLE` creates a normal table for the
life of the session: it is in the catalog, it accepts reads and writes, and
`information_schema.tables` and `sqlite_master` list it. `Table.temporary` marks
it, and `Catalog.save_schema()` skips temporary tables, so
`<database>.schema.json` never records one.

`Engine.close()` is the session boundary: it deletes each temporary table's rows
and its catalog entry, then saves the schema only if it actually removed
something. Every session end path now calls it - pgwire connection teardown,
MySQL wire teardown, the `sql.embedded` session close, and the per-request D1
fork - so a temporary table cannot outlive its session or leave rows behind in
the snapshot. `DROP TABLE` removes one early, and `DROP TEMPORARY TABLE` is the
MySQL spelling, gated by `supports_drop_temporary_table()`; PostgreSQL and
SQLite reject that spelling the way they reject the statement today.

One divergence, recorded in `sql/corpus/postgres/unsupported.json` as
`temp-table-in-transaction`: DDL inside a transaction is `0A000` here, so
`CREATE TEMP TABLE` inside `BEGIN` fails where PostgreSQL allows it.

Tests: `tests/test_sql_temporary_table.py` (13).

## T445 - DEFAULT in INSERT ... VALUES

This one needed no code. `DEFAULT` already parsed to `DefaultValue`, the INSERT
path already substituted the column default (or `NULL`, then the `NOT NULL`
check), and `UPDATE ... SET column = DEFAULT` already restored it, in all three
dialects. What was missing was coverage, so this batch adds it instead of
re-implementing it:

- `DEFAULT` in a value list, in a multi-row list, mixed with literals;
- an omitted column taking the same default;
- `DEFAULT` on a `NOT NULL` column with no default answering `23502`;
- `DEFAULT` in a `SELECT` list answering `42601`.

`INSERT INTO t DEFAULT VALUES` stays unsupported: a Mycelium table needs a key,
and a vector column default is not applied to the vector itself, so the
statement fails closed with `23502`.

Tests: `tests/test_sql_insert_default.py` (14).

## T446 - VALUES as an expression

The two gaps left by T440. A `VALUES` list already parsed into a
`SelectStatement`, so both fixes are small:

- `SELECT (VALUES (1))` parses `(VALUES ...)` in the expression grammar into a
  `SubqueryExpr`, and the existing scalar-subquery machinery runs it, including
  once per outer row when it is correlated. More than one row is `21000`, which
  is PostgreSQL's `more than one row returned by a subquery used as an
  expression`.
- `(a, b) IN (VALUES (1, 2))` now fetches the subquery's rows as tuples and
  compares row values, so membership is whole-row. Null semantics follow SQL: a
  `NULL` member leaves the answer unknown, so the row filters out, and an empty
  list answers false. A scalar left side over a multi-column subquery keeps
  `42601` (`subquery has too many columns for IN`), and a width mismatch is
  `42601` (`unequal number of entries in row expressions`).

Dialects: PostgreSQL and SQLite accept the scalar form; MySQL spells both with
`ROW(...)` (`VALUES ROW(1)`); SQLite rejects row membership because its row
values are comparison-only here (`row-values` in its `unsupported.json`).

Tests: `tests/test_sql_values_subquery.py` (14).

## Proof

- `python -m experiments.sql_corpus` - PostgreSQL 116/116, MySQL 102/102,
  SQLite 64/64;
- `python -m experiments.sql_conformance` - 15/15 shared cases per dialect;
  unsupported manifests PostgreSQL 16 (5 later, 11 never), MySQL 18 (2 later,
  16 never), SQLite 8 (1 later, 7 never);
- `python -m pytest tests/ -q` - 4450 passed, 82 skipped;
- `tests/test_sql_dialect_census.py` - the parser dialect-site budget stays at
  48, because the two new dialect differences are adapter hooks
  (`supports_temporary_table`, `supports_drop_temporary_table`,
  `supports_locking_clause`, `supports_locking_of`,
  `supports_grouping_sets`) rather than parser branches;
- `tests/test_format_freeze.py` is untouched: none of this reaches a snapshot,
  a WAL frame, or a payload index. A temporary table is the only one that
  stores rows at all, and its rows are deleted before the session ends.

## Known limits

- Temporary tables cannot be created inside a transaction (DDL there is
  `0A000`).
- A locking clause accepts syntax and locks nothing.
- `INSERT ... DEFAULT VALUES` is still `23502` for a table that needs a key.
- `NULL` ordering is per-dialect: MySQL puts `NULL` first for `ASC`,
  PostgreSQL and SQLite put it last. The first draft of the MySQL `WITH ROLLUP`
  corpus case assumed the PostgreSQL order and failed; the engine was right and
  the expectation was fixed.
