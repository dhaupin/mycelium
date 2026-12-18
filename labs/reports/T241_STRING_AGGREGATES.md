# T241 - Dialect string aggregates

Date: 2026-12-17
Status: done

## Scope

Add the missing string aggregate in each supported SQL dialect:

- MySQL and SQLite: `group_concat(expr)`.
- MySQL: `group_concat(expr SEPARATOR 'text')`.
- SQLite: `group_concat(expr, 'text')`.
- PostgreSQL: `string_agg(expr, 'text')`.

The work stays in `mycelium_ext/adapters/sql/`; the `mycelium` core package is
unchanged.

## Behaviour

- Null inputs are skipped. A group with no non-null value returns null.
- `DISTINCT` is accepted and de-duplicates before joining.
- The aggregates work in grouped queries and as window aggregates.
- PostgreSQL `FILTER (WHERE ...)` applies before the aggregate input is read.
- Results are capped at 1,000,000 characters with SQLSTATE `54000`.
- A null separator returns null, matching the MySQL and PostgreSQL behaviour.
- Dialect gating is explicit: `group_concat` is a MySQL/SQLite function and
  `string_agg` is PostgreSQL-only. `SEPARATOR` is MySQL-only, and the
  two-argument `group_concat` form is SQLite-only.
- T241 itself did not parse `ORDER BY` inside the aggregate argument list.
  T243 later added it for all three dialects; see
  `labs/reports/T243_ORDERED_STRING_AGGREGATES.md`.

## Implementation

- `mycelium_ext/adapters/sql/parser.py`: `Function.separator`; parse
  `GROUP_CONCAT(... SEPARATOR expr)` and reject `SEPARATOR` outside MySQL.
- `mycelium_ext/adapters/sql/executor.py`: `group_concat` and `string_agg` in
  `AGGREGATES`; `_string_aggregate()` shared by grouped and window execution.
- `mycelium_ext/adapters/sql/dialect.py`: function allowlists updated.

## Evidence

- `tests/test_sql_string_aggregates.py`: 5 tests covering PostgreSQL
  `string_agg`, MySQL and SQLite `group_concat`, `SEPARATOR`, the SQLite
  two-argument form, `DISTINCT`, grouped queries, window frames, null
  separators, dialect rejection, and nested-aggregate rejection.
- SQL corpora:
  - PostgreSQL `88/88` passed (`string-agg` added).
  - MySQL `88/88` passed (`group-concat` added).
  - SQLite `56/56` passed (`group-concat` added).
- Shared conformance: `15/15` on all three dialects.
- MySQL wire receipt: `9/9`; prepared statements: `6/6`.
- Full Python suite: 1551 passed, 1 skipped after regenerating
  `web/src/data/releases.json`.

## Limits

- `LIMIT` inside a string aggregate is not implemented. T243 added aggregate
  `ORDER BY`.
- MySQL `group_concat_max_len` is not configurable; the shared 1,000,000
  character cap applies.
- Without an aggregate `ORDER BY`, SQLite's `group_concat` ordering remains
  input order, which is the engine's scan order unless the query orders the
  source rows.
