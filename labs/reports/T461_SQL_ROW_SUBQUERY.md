# T461-SQL-978HA - a multi-column subquery is a row value

**Lane:** SQL (PostgreSQL; MySQL and SQLite stay scalar-only)
**Files:** `mycelium_ext/adapters/sql/executor.py`,
`mycelium_ext/adapters/sql/dialect.py`, `tests/test_sql_row_subquery.py`,
`sql/corpus/{postgres,mysql,sqlite}/corpus.json`, `docs/SQL.md`
**Changelog:** `changelog.d/t461-sql-row-subquery.md`

## What was wrong

Row values shipped in SL9a-SL9i, and one shape was still missing: a subquery
that returns more than one column. `_eval` refused every such subquery with
`42601 subquery must return only one column`, whatever the surrounding
comparison expected:

| statement | before | PostgreSQL |
| --- | --- | --- |
| `SELECT (SELECT 1, 2)` | `42601` | `(1,2)` |
| `SELECT (1, 2) = (SELECT 1, 2)` | `42601` | `true` |
| `SELECT * FROM t WHERE (n, t) = (SELECT n, t FROM t WHERE n = 1)` | `42601` | the `k1` row |
| `SELECT (1, 2) IS DISTINCT FROM (SELECT 1, 3)` | `42601` | `true` |
| `SELECT (1, 2) = ANY (SELECT 1, 2)` | `42601` | `true` |
| `SELECT (1, 2) = ANY (SELECT 1, 2 WHERE false)` | `42601` | `false` |

`IN` with a subquery already accepted rows (`(a, b) IN (SELECT x, y ...)`), so
the gap was specific to the scalar-subquery path and to `ANY`/`ALL`, not to row
values in general.

Two wrong answers turned up in the same area while probing:

| statement | before | PostgreSQL |
| --- | --- | --- |
| `SELECT ROW(NULL, NULL) IS NULL` | `false` | `true` |
| `SELECT ROW(NULL, NULL) IS NOT NULL` | `true` | `false` |
| `SELECT ROW_TO_JSON((SELECT 1, 2))` | `{"?column?":2}` | `{"?column?":1,"?column?":2}` |
| `SELECT (SELECT 1, 2) + 1` | `22023 invalid input syntax for numeric: (1,2)` | `42883 operator does not exist: record + integer` |

`ROW(...) IS NULL` answered from `RowValue`'s text form, which is never `None`.
`row_to_json` built a `dict`, which collapsed two columns both named
`?column?`. Arithmetic reached numeric coercion because `RowValue` is a `str`
subclass.

## What changed

- `Dialect.row_subquery` is new, default `False`, set on `POSTGRES`. It is the
  dialect decision the executor reads, not a name check.
- `_eval`'s `SubqueryExpr` branch returns a `RowValue` when the result has more
  than one column and the dialect allows it. Width is checked before rows, so a
  multi-row multi-column subquery still raises `21000`.
- `_subquery_terms()` replaces `_subquery_column()` at the `ANY`/`ALL` call
  site. A one-column result stays scalar; a multi-column result becomes one
  `RowValue` per row, gated on the left operand's width: more columns than the
  operand is `42601 subquery has too many columns for ANY/ALL`, fewer is
  `42601 unequal number of entries in row expressions`.
- `Unary("IS NULL"|"IS NOT NULL")` on a `RowValue` answers all-fields-null and
  all-fields-non-null.
- `_JsonObject` keeps JSON object pairs in order, so `_json_encode` of a
  `RowValue` and `_json_dump` of an `_JsonObject` preserve duplicate field
  names.
- `_arithmetic3` refuses a row value with `42883 operator does not exist:
  record <op> value`.

Nothing is stored. Row values stay transient (PRD D1); no snapshot, WAL,
payload-index, schema, or `MYCS3`/`MYCS4` byte changed, and
`tests/test_format_freeze.py` is untouched.

## Coverage

- `tests/test_sql_row_subquery.py`: 37 tests, plus `pg_typeof` reporting
  `record` for a row value. Value, comparison (all six
  operators), null and empty-result semantics, `21000`, arity errors, a
  correlated subquery, `WHERE`/boolean refusal, arithmetic refusal, row
  `IS NULL`, duplicate-key JSON, `ANY`/`ALL` including empty sets and arity,
  the `42804` storage gate, the MySQL/SQLite `42601` controls, and a check that
  the statement leaves the store unchanged.
- `sql/corpus/postgres/corpus.json`: new case `postgres-row-subquery`, 12 steps,
  now 118/118.
- `sql/corpus/mysql/corpus.json` and `sql/corpus/sqlite/corpus.json`: new case
  `<dialect>-row-subquery-scalar-only`, two rejection steps each, now 104/104
  and 66/66.
- Shared conformance stays 15/15 and the `row-values` non-goal entries in
  `unsupported.json` stay accurate, since the family is still PostgreSQL-only.

## Divergences kept

- `(1, 2) = (SELECT 1)` answers `42804 cannot compare a row value with a
  non-row value` where PostgreSQL answers `42601 subquery has too few columns`.
  The subquery is evaluated without knowing the left operand's width; carrying
  that expectation into `_eval` is a signature change across every expression
  path, which is larger than the behaviour is worth. Documented in
  `docs/SQL.md`.
- `((SELECT 1, 2)).f2` stops at parse time with `42601`, the same
  parenthesised-expression limit already recorded for `(1 + 1).f1`.

## Result

PostgreSQL corpus 118/118, MySQL 104/104, SQLite 66/66; shared conformance
15/15. Full suite and the receipts in `labs/data/sql_corpus_*.json` are
regenerated with this change.
