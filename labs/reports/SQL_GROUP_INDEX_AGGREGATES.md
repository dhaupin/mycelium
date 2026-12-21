# Index-backed grouped SQL aggregates, HAVING and grouped ORDER BY

## The gap

`482a41f` answered ungrouped `sum`/`avg`/`min`/`max` from the payload index,
but a grouped aggregate still read every row. On 100,000 rows:

- a filtered group count took 245.6 ms;
- `GROUP BY s` with `sum`, `avg` or `min`/`max` took 245–354 ms;
- a five-aggregate group took 440 ms;
- `HAVING`, grouped `ORDER BY ... LIMIT` and `count(DISTINCT n)` per group
  took 186–407 ms.

## The change

`Engine._fast_group_counts` now answers one-column `GROUP BY` statements from
the payload index when the statement needs no unsupported shape:

- **Filtered groups** use the exact candidate set from `store.payload_plan()`;
  posting lists are intersected with that set before counting. A non-exact
  filter declines to the row path.
- **Grouping** builds one state per group from the group column postings, using
  `Engine._value_key()` so the result follows each dialect's equality rules
  (including MySQL text collation folding and bool/integer equality). Explicit
  nulls and rows that never carried the field share one NULL group. The group
  representative and first-seen order come from the smallest storage key.
- **Aggregates** `count(*)`, `count(col)`, `sum(col)`, `avg(col)`,
  `min(col)`, `max(col)` and `count(DISTINCT col)` are computed in one pass per
  referenced column. Integer sums and averages use the same MySQL four-decimal
  average rule as the row path; `min`/`max` compare with `_sort_key` and keep
  the earliest key on a tie; `count(DISTINCT)` follows dialect value equality.
- **`HAVING`, grouped `ORDER BY`, aliases and ordinals** evaluate the original
  expressions after replacing supported aggregate calls with their precomputed
  group values. Sorting uses `_sort_key`, preserves the base first-key order,
  and applies `LIMIT`/`OFFSET` after filtering.
- A direct row builder keeps simple count-group selects at single-digit
  milliseconds instead of routing each group through expression evaluation.

The path declines, and the existing row path answers, for: a multi-column
group, a floating-point group or numeric aggregate column, `sum`/`avg`/`min`/
`max` with `DISTINCT`, `FILTER`, a key or vector column, a list or object
value, a non-exact filter, a prefixed or shared store, a transaction, and
`group_concat` or other unsupported expressions. SQLite range predicates and
MySQL text predicates are also planner refusals, so they keep the row path.

## Results

100,000 rows, 8 dimensions, 50 text values, 1,000 integer values, payload index
built, PostgreSQL grammar, best of 10 runs. Each answer is compared with the
row path. "Before" is the same benchmark on `482a41f`; "Fallback" is the full
row path with all group shortcuts disabled in the after run.

| Statement | Before | After | Fallback | Before / After |
| --- | ---: | ---: | ---: | ---: |
| `SELECT s, count(*) FROM t WHERE s = 's7' GROUP BY s` | 245.6 ms | 2.998 ms | 19.151 ms | 82x |
| `SELECT s, sum(n) FROM t GROUP BY s` | 245.0 ms | 38.134 ms | 555.690 ms | 6.4x |
| `SELECT s, avg(n) FROM t GROUP BY s` | 251.8 ms | 38.798 ms | 571.483 ms | 6.5x |
| `SELECT s, min(n), max(n) FROM t GROUP BY s` | 353.9 ms | 46.513 ms | 723.803 ms | 7.6x |
| `SELECT s, count(*), sum(n), avg(n), min(n), max(n) FROM t GROUP BY s` | 440.0 ms | 44.175 ms | 951.924 ms | 10.0x |
| `SELECT s, count(*) FROM t GROUP BY s HAVING count(*) > 1900` | 307.1 ms | 6.246 ms | 394.053 ms | 49x |
| `SELECT s, count(*) FROM t GROUP BY s ORDER BY count(*) DESC, s LIMIT 5` | 186.0 ms | 6.233 ms | 340.137 ms | 30x |
| `SELECT s, count(DISTINCT n) FROM t GROUP BY s` | 407.3 ms | 38.847 ms | 511.096 ms | 10.5x |
| Filtered five aggregates, `HAVING`, `ORDER BY ... LIMIT 5` | 386.4 ms | 36.172 ms | 475.222 ms | 10.7x |
| `SELECT s, count(*) FROM t WHERE n > 500 GROUP BY s ORDER BY s LIMIT 5` | 250.6 ms | 17.016 ms | 404.418 ms | 14.7x |

Simple unfiltered count groups remain single-digit milliseconds: 6.085 ms for
`GROUP BY s` and 9.470 ms for `GROUP BY n` in this run (staging receipt:
4.784 ms and 5.540 ms; the after receipt's fallback is 422 ms and 434 ms).

Receipt: `labs/data/sql_group_index_100k.json`. Reproduce with
`python -m experiments.sql_index_counts --count 100000 --out labs/data/sql_group_index_100k.json`.

## What is pinned

- `tests/test_sql_group_counts.py`: 282 passed. New statements cover filtered
  groups, all five aggregates, `HAVING`, grouped `ORDER BY`, aliases, ordinal
  ordering, `LIMIT`/`OFFSET`, and grouped `count(DISTINCT)`. Each statement
  runs on PostgreSQL, MySQL and SQLite against both the index path and a pure
  row path. Extra tests cover MySQL collation folding, mixed bool/integer
  groups, float fallbacks, null/absent groups and an empty table.
- The differential fuzz toggles `_fast_group_counts` and
  `_fast_group_aggregate`: 2,700 statements across three dialects, 0
  differences. It now generates filtered and unfiltered grouped aggregates,
  `HAVING`, aliases, grouped `ORDER BY`, ordinals, `LIMIT`/`OFFSET` and
  `count(DISTINCT)` in groups.
- Focused SQL tests: 505 passed (group counts, index aggregates, min/max,
  count-plan and key-range files).
- Full suite: 2,939 passed, 63 skipped.
