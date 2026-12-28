# T458-SQL-WRATS - positional `ORDER BY` over a `VALUES` list

**Lane:** SQL (PostgreSQL, MySQL, SQLite)
**Files:** `mycelium_ext/adapters/sql/executor.py`,
`mycelium_ext/adapters/sql/dialect.py`, `tests/test_sql_values.py`,
`sql/corpus/{postgres,mysql,sqlite}/corpus.json`, `docs/SQL.md`
**Changelog:** `changelog.d/t458-sql-values-ordinal.md`

## What was wrong

`VALUES (1), (2) ORDER BY 1 DESC` answered `ORDER BY position 1 is not in
select list` (`42P10`) while `VALUES (1), (2) ORDER BY column1 DESC` answered
`2, 1`. The same statement answered by column name, rejected by position, is
not a documented divergence: it is one path resolving ordinals against
`SelectStatement.items`, which a `VALUES` list does not have.

PostgreSQL resolves positions against the list's generated columns, so
`VALUES (1), (2) ORDER BY 1 DESC` is `2, 1` there; `SELECT 1 ORDER BY 1` already
worked in this engine, which made the gap internal to the row-values lane.

A second, quieter divergence turned up while writing the corpus cases: MySQL
names a `VALUES` list's generated columns `column_0`, `column_1`, ... (8.0.19+
reference), and `docs/SQL.md` already said so, but the dialect formatted from
`index + 1`, so this engine answered `column_1`, `column_2`.

## What changed

- `_output_expressions()` and `_positional_expression()` take an `outputs`
  override, and `_ordered()` threads it through. A caller that has no target
  list supplies the names it does have.
- `_select_values()` passes its generated column names, so a position resolves
  to the same `ColumnRef` the name would.
- `_select_set_ops()` passes its projected row keys, which covers
  `VALUES (2) UNION ALL VALUES (1) ORDER BY 1` and keeps `SELECT 3 UNION ALL
  VALUES (4) ORDER BY 1` working through the same path.
- `Dialect.values_column_base` is new, default `1`; MySQL sets `0`.
  `_values_columns()` formats `index + values_column_base`.

No storage, WAL, payload-index, schema, or format change. A row value stays a
transient query value (PRD D1), and `tests/test_format_freeze.py` is untouched.

## Evidence

| statement | before | after |
| --- | --- | --- |
| `VALUES (1), (2) ORDER BY 1 DESC` | `42P10` | `2, 1` |
| `VALUES (1, 'b'), (2, 'a') ORDER BY 2` | `42P10` | `2, a` then `1, b` |
| `VALUES (2) UNION ALL VALUES (1) ORDER BY 1` | `42P10` | `1, 2` |
| `VALUES (1) ORDER BY 2` | `42P10` | `42P10` (unchanged, position past width) |
| `VALUES ROW(1, 'a'), ROW(2, 'b')` columns | `column_1`, `column_2` | `column_0`, `column_1` |
| `SELECT 3 UNION ALL VALUES (4) ORDER BY 1` | `3, 4` | `3, 4` (unchanged) |

Corpora: PostgreSQL 117/117, MySQL 103/103, SQLite 65/65; shared conformance
15/15. New cases `postgres-values-ordinal-order`, `mysql-values-ordinal-order`,
`sqlite-values-ordinal-order`; `tests/test_sql_values.py` gains
`test_values_orders_by_output_position`,
`test_values_set_operation_orders_by_output_position`, and
`test_values_rejects_an_ordinal_past_the_width` (all three dialects).

MySQL's `column_0` naming was checked against the MySQL 8.4 reference page for
the `VALUES` statement, which names the columns `column_0`, `column_1`,
`column_2` and orders by them in its own examples. No local MySQL server was
queried for this task.

## Divergences left alone

- `SELECT * FROM (VALUES (1), (2))` without an alias stays
  `subquery in FROM must have an alias`. PostgreSQL 16+ and SQLite accept the
  unaliased form; allowing it is a grammar decision beyond the row-values lane,
  not an ordinal-resolution bug.
- a bare `VALUES` list with `ORDER BY` is a superset: real SQLite rejects
  `VALUES (1), (2) ORDER BY 1` as a syntax error, and MySQL accepts it. The
  engine accepts it in every dialect and now resolves the position instead of
  failing half-way.
- row values stay a PostgreSQL-only expression feature (PRD D8); SQLite and
  MySQL keep their `row-values` non-goal entry.
