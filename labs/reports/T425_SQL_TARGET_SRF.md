# T425-SQL (target-list set-returning functions)

SL9d, the last phase of `labs/PRD_SQL_ROW_VALUES.md`: a set-returning function in
the target list turns one input row into several output rows.

## The change

`_table_function_values` is the row generator that `FROM generate_series(...)`
already used, now split out of `_table_function_rows` so the projection can call
it with evaluated arguments and no alias. `_project_rows_raw` is the seam: with
no SRF it is the old 1:1 path; with an SRF it expands each input row, applies
`LIMIT` and `OFFSET` to the expanded rows, and stops as soon as the limit is
satisfied.

The three DISTINCT-adjacent paths were the risk, and they all move to the seam:

- `plain_projection` now excludes SRF items, which switches off both the scan
  `LIMIT` pushdown (`row_per_row`) and the `_distinct_stop` short-circuit. That
  short-circuit counts input rows and would have stopped the scan early.
- The inline `DISTINCT` loop projects expanded rows, then deduplicates.
- `_ordered` no longer compiles an SRF alias (the sort runs on input rows) and
  rejects ordering by an expanded alias with `0A000`.

The dialect decision is a `Dialect.select_srf` field, not a new
`self.dialect.name` branch, so the executor's dialect-site ratchet stays at 33.

## Semantics

Expansion runs after windows. Multiple SRFs expand in lockstep following the
documented `ROWS FROM` rule: the longest wins and shorter results pad with
`NULL`, including a zero-row result; an input row disappears only when every SRF
is empty. Rejections: an SRF in `WHERE`/`GROUP BY`/`HAVING`/`ORDER BY` or nested
in another expression, an SRF beside an aggregate (`0A000`), an SRF inside an
aggregate argument (`42803`), `DISTINCT ON` or vector ordering with an SRF
(`0A000`), and a multi-column SRF such as `json_each` in a target list
(`0A000`, use `FROM`). MySQL and SQLite answer `42883`.

## Measurements

Sandbox, 10k-row table, best of three:

| query | time | rows |
| --- | --- | --- |
| `SELECT generate_series(1, 1000000) LIMIT 5` | 0.03 ms | 5 |
| `SELECT generate_series(1, 1000000) LIMIT 3 OFFSET 2` | 0.03 ms | 3 |
| `SELECT generate_series(1, 100000) ` | 125.8 ms | 100000 |
| `SELECT id, generate_series(1, 4) FROM d` | 116.6 ms | 40000 |
| `SELECT id, a FROM d` (control) | 18.6 ms | 10000 |

The first two started at 213 ms before the generator honoured the remaining row
budget: `generate_series` now clamps its count to the rows still wanted, so a
small `LIMIT` no longer materialises a million elements.

## Gates

PostgreSQL corpus 102/102 (`postgres-target-srf`); MySQL and SQLite corpora
unchanged. `tests/test_sql_table_functions.py` is 27 tests. Full suite green.
