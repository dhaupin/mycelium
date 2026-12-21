# T306-SQL-Z8E5X: sum, avg, min, and max in one index pass

## The gap

`SELECT count(*), sum(n), avg(n), min(n), max(n) FROM t` built every row once
per aggregate. The payload index holds one posting list per distinct value with
its row count, so a sum is `Σ value × count`, an average is that sum over the
non-null rows, and min/max are the ends of the sorted value list T302 already
uses.

## The change

`Engine._fast_aggregates` replaces `_fast_distinct_count` and answers a
statement whose items are all `count(*)`, `count(col)`, `count(DISTINCT col)`,
`sum(col)`, `avg(col)`, `min(col)`, or `max(col)`:

- one `_index_counts()` read per column, so a five-item statement touches the
  index once;
- `count(*)` from `db.count()` or the exact filtered candidate set;
- `sum` and `avg` from `Σ value × count`; an empty set answers `NULL`;
- `min`/`max` through `ordered_extreme`, refusing `EXTREME_UNKNOWN`;
- `avg` through `_average_result`, so MySQL still rounds an all-integer
  average to four decimals (the fuzz caught that omission).

Sums and averages accept only integer values. A float sum depends on the order
the rows are added, so a float column keeps the row path; the test
`test_float_sums_keep_the_row_path` pins it.

## Results

100,000 rows, 8 dimensions, 50 text values, 1,000 integer values, payload index
built, PostgreSQL grammar, best of 10 runs, each answer compared with the row
path:

| Statement | Fast | Row path | Speedup |
| --- | --- | --- | --- |
| `count(*), sum(n), avg(n), min(n), max(n)` | 0.839 ms | 696.456 ms | 830x |
| `SELECT sum(n) FROM t` | 0.331 ms | 382.140 ms | 1,155x |
| `SELECT avg(n) FROM t` | 0.327 ms | 391.442 ms | 1,197x |
| `SELECT sum(n) FROM t WHERE s = 's7'` | 3.758 ms | 13.994 ms | 3.7x |
| `SELECT count(DISTINCT s) FROM t` | 0.051 ms | 378.473 ms | 7,359x |
| `SELECT count(s) FROM t` | 0.077 ms | 370.036 ms | 4,830x |

`SELECT count(*) FROM t` stays at 0.031 ms (T290).

Receipt: `labs/data/sql_index_counts_t305.json` (the same harness now covers
the aggregate cases); reproduce with
`python -m experiments.sql_index_counts --count 100000 --out labs/data/sql_index_counts_t305.json`.

## What it refuses

`sum(DISTINCT col)`, `sum`/`avg` over a float, string, or boolean value, a
`FILTER` clause, `GROUP BY`, `HAVING`, `ORDER BY`, `DISTINCT`, `LIMIT`,
`OFFSET`, a set operation, a CTE, a key or vector column, a prefixed or shared
store, a non-exact filter, a transaction, and a `count(*)`-only statement with
a filter (T290 answers the unfiltered one).

## Evidence

- `tests/test_sql_index_aggregates.py`: 82 cases. Twenty-three statements run
  on three dialects against the shortcut and the row path and must agree,
  including every refused shape; the rest pin an unindexed store, an empty
  store (`0`, `NULL`, `NULL`), float sums, the filtered candidate set, and the
  MySQL rounding rule.
- The differential fuzz toggles `_fast_aggregates`: 1,350 statements across
  three dialects, 0 differences. It found the MySQL average rounding before
  this pass shipped.
- Full suite: 2,745 passed, 53 skipped.
