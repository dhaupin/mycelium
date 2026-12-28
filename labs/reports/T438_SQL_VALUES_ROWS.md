# T438-SQL-XS2BY: `VALUES` rows as a query and as a table source

## Why

`VALUES (1, 'a'), (2, 'b')` failed everywhere with `unsupported statement:
VALUES`. That is the one common SQL construct that a client, an ORM, or a
hand-written report reaches for when it has a literal row set: constant
lookup tables, `INSERT ... SELECT` staging, and the `FROM (VALUES ...) AS
t(a, b)` idiom that replaced long `UNION ALL` chains. PostgreSQL and SQLite
have had it since forever; MySQL 8.0.19 added it as `VALUES ROW(...)`.

The statement-level probe before the change:

| dialect | `VALUES (1, 'a')` | `FROM (VALUES ...) AS t(a, b)` |
| --- | --- | --- |
| postgres | `unsupported statement: VALUES` | `unsupported statement: VALUES` |
| mysql | `unsupported statement: VALUES` | `unsupported statement: VALUES` |
| sqlite | `unsupported statement: VALUES` | `unsupported statement: VALUES` |

## What changed

`VALUES` is a `SelectStatement` with a `values` tuple and no target list, so it
reuses the existing query pipeline instead of adding a second statement type.

- **Parser.** `parse_values()` reads `(expr, ...)` rows, enforces one width,
  and then chains `UNION`/`INTERSECT`/`EXCEPT` before its own `ORDER BY`,
  `LIMIT`, and `OFFSET`. `_parse_statement` dispatches the `VALUES` keyword and
  `_parse_set_operand` accepts it as a right-hand operand, so `SELECT 3 UNION
  ALL VALUES (4)` parses. A parenthesised `VALUES` in `FROM` already reached
  `_parse_statement`, so it needed no new relation kind: it arrives as a
  `SubqueryRef` and the existing alias-column check applies.
- **Dialect data, not branches.** `Dialect.values_rows` is `"bare"` or
  `"row"` (MySQL) and `Dialect.values_columns` is `"column{}"` or
  `"column_{}"`, so the row spelling and the generated names are table data.
  The parser dialect-site census stays at 48.
- **Executor.** `_select_values()` evaluates the expressions with an empty row,
  builds dict rows keyed by the generated names, reuses `_ordered()` for the
  sort, applies offset/limit/`max_rows`, and projects in column order.
  `_select_columns()` answers the generated names for a `VALUES` query, which
  is what a derived table, a CTE, and a set-operation width check read.
  `_apply_result_oids()` then fixes the column types from the actual values, so
  `VALUES (1, 'a')` reports `int8`/`text` rather than two `text` columns.
  `EXPLAIN` reports `strategy: "values"` with a row count.

## Verified behaviour

```text
postgres  VALUES (1, 'a'), (2, 'b')                  -> column1, column2
mysql     VALUES ROW(1, 'a'), ROW(2, 'b')            -> column_1, column_2
sqlite    VALUES (1, 'a'), (2, 'b')                  -> column1, column2
postgres  SELECT * FROM (VALUES (1), (2)) AS t(n) WHERE n > 1  -> ((2,),)
postgres  ... AS v(label, id) JOIN t ON t.id = v.id            -> joined rows
postgres  VALUES (2), (1), (3) ORDER BY column1 DESC LIMIT 2    -> ((3,), (2,))
postgres  VALUES (1) UNION ALL VALUES (2)                       -> ((1,), (2,))
postgres  WITH x AS (VALUES (1), (2)) SELECT sum(column1) FROM x -> ((3,),)
postgres  INSERT INTO t (...) SELECT ... FROM (VALUES ...) AS v  -> written
```

Error contract: rows of different widths and an empty row are `42601`, a MySQL
bare row is `42601`, and more alias columns than values is `42P10` (the
existing derived-table check).

## Gates

- `tests/test_sql_values.py`: 15 tests across the three dialects, including the
  join, CTE, `INSERT ... SELECT`, `EXPLAIN`, and the three error paths.
- Corpora: PostgreSQL 110/110, MySQL 98/98, SQLite 61/61. The new cases are
  `postgres-values-rows` (8 steps), `mysql-values-rows` (3), and
  `sqlite-values-rows` (2). Receipts: `labs/data/sql_corpus_receipt.json`,
  `labs/data/sql_corpus_mysql_receipt.json`,
  `labs/data/sql_corpus_sqlite_receipt.json`; the SQLite plan receipt is
  refreshed (`61 cases, 180 steps, 0 planned, 22 implemented, 6 unsupported`).
- Shared conformance stays 15/15 on all three dialects; the `unsupported.json`
  manifests are unchanged because `VALUES` was never listed there.

## Known gaps, on purpose

- `SELECT (VALUES (1))` (a scalar subquery over a `VALUES` list) still raises
  `function does not exist: values`.
- `(a, b) IN (VALUES (1, 2), (3, 4))` is a row `IN` over a subquery, which the
  row-value lane does not model; it stays a parse error.
- SQLite accepts `VALUES (1) UNION ALL VALUES (2)`, which a real SQLite rejects
  ("VALUES cannot be used in a compound SELECT"). The shared set-operation code
  makes the superset cheaper than a dialect gate; `docs/SQL.md` records it.
- MySQL's derived-table column list (`AS t(a, b)`) is accepted here for a
  `VALUES` source, matching MySQL 8.0.19, but it is not gated to that source.
