# T311-SQL-JZP9S: SELECT DISTINCT values read from the payload index

## The gap

`SELECT DISTINCT s FROM t ORDER BY s` scanned every row, projected the column,
deduplicated, and sorted. The payload index already keeps one posting list per
distinct value, so the answer is the list of posting keys, sorted, with no row
reads at all.

## The change

`Engine._fast_distinct_values` answers `SELECT DISTINCT col ... ORDER BY col`
with an optional `LIMIT`/`OFFSET`:

- the distinct values are the keys of the column's value map, converted back
  through `_group_index_value`;
- a filter keeps a value when its posting list intersects the exact candidate
  set, so a selective filter does not have to look at the other values' rows;
- `NULL` and missing values form one group, placed first or last through
  `_order_nulls_first`, so PostgreSQL's and MySQL's opposite defaults hold;
- `DESC` sorts the same list backwards, and `OFFSET`/`LIMIT` slice it.

The statement must order by the same column. Without an `ORDER BY` the row path
emits values in first-seen key order, which the index order would change, so
that shape keeps the scan. Two canonical values that compare equal, such as
`1` and `1.0`, are refused for the same reason: the row path orders them by
first appearance.

## Results

100,000 rows, 8 dimensions, 1,000 integer values and 50 text values, payload
index built, PostgreSQL grammar, best of five, every answer compared with the
row path:

| Case | Index | Row path | Speedup |
| --- | --- | --- | --- |
| `DISTINCT s ORDER BY s` | 0.060 ms | 456.468 ms | 7,650x |
| `DISTINCT s ORDER BY s LIMIT 5` | 0.061 ms | 491.361 ms | 8,054x |
| `DISTINCT n ORDER BY n` | 0.396 ms | 518.952 ms | 1,309x |
| `DISTINCT n ORDER BY n DESC LIMIT 5` | 0.360 ms | 521.988 ms | 1,449x |
| `DISTINCT n WHERE s = 's7' ORDER BY n` | 3.431 ms | 14.407 ms | 4.2x |

The filtered case is the slowest because each value's posting list is
intersected with the candidate set; the unfiltered cases are a sort of the
distinct values only.

## What it refuses

No `ORDER BY`, an `ORDER BY` on another column or an expression, a multi-column
`DISTINCT`, `DISTINCT ON`, a `GROUP BY`/`HAVING`, a set operation, a CTE, the key
column or the vector column, a case-insensitive text column, a mixed
number/string column, a table with a key prefix or separator, an unloaded
payload index, an inexact filter, a negative `LIMIT`/`OFFSET`, and a transaction
overlay.

## Evidence

- `tests/test_sql_distinct_values.py`: 57 cases. Seventeen statements run on
  three dialects against the shortcut-disabled row path, including the refused
  shapes; the rest pin the sorted distinct order, the dialect null placement, an
  unindexed store, the key and vector columns, `1` against `1.0`, and the
  `SELECT n` command tag.
- The differential fuzz toggles `_fast_distinct_values`: 1,350 statements across
  three dialects, 0 differences. It caught a real mismatch first: the shortcut
  returned the tag `SELECT 1` where the row path returns `SELECT <rows>`, and
  the fix is pinned by `test_the_command_tag_counts_the_rows`.
- `experiments/sql_distinct_values.py`; receipt
  `labs/data/sql_distinct_values_t311.json`. Reproduce with
  `python -m experiments.sql_distinct_values --count 100000 --out labs/data/sql_distinct_values_t311.json`.
- Full suite: 3,067 passed, 55 skipped.
