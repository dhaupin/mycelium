# SQL key `NOT IN` count fast path

## What changed

`count(*)` over a small primary-key `NOT IN` list now counts the table (or the
residual payload filter total) and subtracts the listed keys that exist, instead
of scanning every row and evaluating the list per row. The new
`Engine._key_not_in_count()` path applies to a single primary-key column with
constant literals or parameters. It falls back to the scan for composite keys,
non-constant values, type mismatches, table-sized lists over a quarter of the
table, or residual predicates that cannot use the payload filter.

A `NULL` candidate returns zero because the key is never null and SQL
`NOT IN (..., NULL)` is unknown for every row. Duplicate values and missing
keys are counted once, nested `NOT IN` conjuncts intersect, and qualified or
aliased key columns resolve through the existing key-column helper. Folding
text-key dialects (MySQL) keep the scan because a byte key lookup cannot match
collation-folded equivalents.

## Measured result

Local 50,000-row table, 4D, text primary key `id`, payload `n`, read-only,
median of three runs after a warm-up:

| Query | Before | After | Speedup |
| --- | ---: | ---: | ---: |
| `count(*) WHERE id NOT IN (3 keys)` | 148.069 ms | 0.102 ms | 1,452x |
| same plus `AND n > 25000` | 238.617 ms | 0.282 ms | 846x |
| same with a `NULL` candidate | — | 0.113 ms | — |
| control `WHERE id IN (3 keys)` | 0.119 ms | 0.215 ms | noise |

Outputs were identical: 49,997 rows for the plain `NOT IN`, 24,999 with the
payload residual, and 0 with `NULL`.

## Verification

- `tests/test_sql_in_list.py` adds fast-path coverage with `db.scan` and
  `ordered_keys` disabled, parameter and duplicate values, nested `NOT IN`
  conjuncts, payload residuals, `NULL`, numeric-key mixed-type comparisons,
  a table-sized list that declines to the scan, and a folding text key that
  keeps the scan.
- Focused suite:
  `tests/test_sql_in_list.py tests/test_sql_key_probe.py
  tests/test_sql_key_range.py tests/test_sql_count_plan.py
  tests/test_sql_scan_limit.py` passed (253 tests).
- Limits: this optimizes `count(*)` only. A `SELECT` of most rows still returns
  the rows, and a large `NOT IN` list stays on the scan per T307-SQL-K3Q7B.

## Receipt

`labs/data/sql_key_not_in_count.json`.
