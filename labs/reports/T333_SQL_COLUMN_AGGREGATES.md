# T333-SQL-ENYQ0: grouped aggregates as array work over payload columns

The T290/T291/T330 fast paths answer a filtered aggregate from the payload index
and then walk the candidate rows in Python. On a table whose payloads already
sit in memory that per-row cost is the query: a 100k-row `GROUP BY` spent
38-46 ms summing, averaging, or taking extremes over 20 groups, and an
unfiltered group count spent 6 ms.

This task adds a column view over the store's payloads and answers the same
queries with a mask and a few array reductions. The row paths stay in place and
answer every shape the columns cannot represent exactly.

## What changed

- `mycelium/store/columns.py` (`PayloadColumns`) builds, per store revision,
  an id mask per table prefix, a numeric float64 view per field, a coded int32
  view per field, and the id-to-key-order rank map. One pass over the payloads
  fills every requested field. A field whose payload key is spelled two ways, a
  value that is not an int, float, or str, or a store over the 4,000,000-row
  budget makes the view report `None`.
- `MyceliumKV.payload_columns` returns that view. A `Transaction` store returns
  `None`, so a transaction keeps the exact row path and its staged rows.
- `Engine._column_group_aggregate` answers one table, a `GROUP BY` over plain
  columns, `count`/`sum`/`avg`/`min`/`max` over one column, a pushed payload
  filter, `ORDER BY` over a select position, and `LIMIT`/`OFFSET`. It runs
  before the posting group paths and after the scalar aggregate path. `HAVING`,
  `DISTINCT` aggregates, `CTE`s, set operations, window functions, and text
  `GROUP BY` keys under MySQL fall back.
- `Engine._column_filter_mask` / `_column_compare` translate the pushed filter
  into the same mask: equality and membership on one scalar kind, ordered
  comparisons on numbers, and `$and`/`$or`. Anything else falls back.
- `experiments/sql_index_counts.py` now disables the column path in its
  fallback engine, so its `fallback_ms` column is the true row path again.

The semantics the row path guarantees are kept:

- an ungrouped aggregate answers one row even when nothing matched, with `NULL`
  for `sum`/`avg`/`min`/`max`;
- `sum`/`avg`/`min`/`max` skip nulls and answer `NULL` for a group with no
  values, while `count(col)` counts non-null values and `count(*)` counts rows;
- group order without `ORDER BY` is first appearance in key order;
- `ORDER BY` over an aggregate alias or `count(*)` sorts the same way, with the
  same null placement;
- MySQL still refuses a text `GROUP BY` key, and now decides that from the
  declared type's OID instead of a name list, so `double precision` groups.

## 100k rows, 20 groups, 8 dimensions

`python -m experiments.sql_index_counts --count 100000`
receipt: `labs/data/sql_group_index_100k_t333.json`; the previous column is the
T330 receipt `labs/data/sql_group_index_100k.json`.

| query | T330 | now | speedup |
| --- | --- | --- | --- |
| `SELECT s, count(*) FROM t GROUP BY s` | 6.085 | 0.927 | 6.6x |
| `SELECT n, count(*) FROM t GROUP BY n` | 9.470 | 1.456 | 6.5x |
| `SELECT s, count(*) FROM t WHERE s = 's7' GROUP BY s` | 2.998 | 0.145 | 20.7x |
| `SELECT s, sum(n) FROM t GROUP BY s` | 38.134 | 1.181 | 32.3x |
| `SELECT s, avg(n) FROM t GROUP BY s` | 38.798 | 1.204 | 32.2x |
| `SELECT s, min(n), max(n) FROM t GROUP BY s` | 46.513 | 1.754 | 26.5x |
| `SELECT s, count(*), sum(n), avg(n), min(n), max(n) FROM t GROUP BY s` | 44.175 | 2.816 | 15.7x |
| `SELECT s, count(*) FROM t GROUP BY s ORDER BY count(*) DESC, s LIMIT 5` | 6.233 | 0.485 | 12.9x |
| `SELECT s, count(*) FROM t WHERE n > 500 GROUP BY s ORDER BY s LIMIT 5` | 17.016 | 0.390 | 43.6x |

Against the true row path the same receipt records 58x-574x, because the
harness now disables the column path in its fallback engine as well.

## 50k rows, 20 groups, declared table, SQLite dialect

`python experiments/sql_filtered_agg_speed.py --count 50000 --repeats 7`
receipt: `labs/data/sql_filtered_agg_50k_t333.json`; the previous column is
`labs/data/sql_filtered_agg_50k.json`. Every answer digest matches.

| case | before | now | speedup |
| --- | --- | --- | --- |
| `group_by_float` | 46.058 | 0.544 | 84.7x |
| `group_by_float_wide` | 77.775 | 0.801 | 97.1x |
| `group_by_int` | 17.460 | 0.528 | 33.1x |
| `filter_agg_float` | 4.476 | 0.238 | 18.9x |
| `filter_agg_float_wide` | 5.747 | 0.234 | 24.5x |

Unchanged: `cross_field_count` 1.67 ms, `filter_agg_empty` 0.17 ms, and
`filter_agg_int_pref` 5.28 ms (that shape is answered by the older scalar path
before the columns are asked; `min`/`max` over one column is its slow part).
`group_by_int_having` stays on the row path at 17.12 ms.

## Cold and warm

The first aggregate after a write pays the column build. 100k rows, three
fields, prefixed table, embedded SQLite session:

| | first query | second query |
| --- | --- | --- |
| `GROUP BY` with `count`, `sum`, `avg` | 132 ms | 1.0 ms |

The 132 ms includes the payload-index build the planner already needed. A
build is one pass over the payloads, so a cold aggregate is at parity with the
row path and every later one is two orders of magnitude faster. `prof.py`-style
p50 over 20 queries is therefore 1 ms, while a single ad-hoc query on a fresh
process sees no regression.

## Verification

- `tests/test_sql_column_aggregates.py` compares the column answer with the row
  answer for 17 shapes (group keys, two group columns, five aggregates, nulls,
  `WHERE` equality/range/`IN`/`OR`/`NOT NULL`, alias and aggregate `ORDER BY`,
  `LIMIT`/`OFFSET`, empty match, prefixed table, mixed kinds, two spellings,
  text extremes, MySQL text group key) and asserts the column path answers each
  grouped shape.
- The 100k harness refuses a run whose fast and fallback answers differ.
- `tests/test_sql_column_aggregates.py` also pins float sums bit for bit
  against the row path, because both accumulate in store id order.
- SQL corpora and shared conformance: PostgreSQL 88/88, MySQL 88/88, SQLite
  56/56, conformance 15/15.
- Full suite: 3,548 passed, 79 skipped (sidecar suite included).

## Not done

- `HAVING` still falls back; a `GROUP BY ... HAVING count(*) > N` keeps its
  posting-path cost (5-17 ms at 100k).
- `count(DISTINCT x)` and `DISTINCT` aggregates still walk rows.
- `filter_agg_int_pref` shows the scalar path, not this one; `min`/`max` over a
  single column is where that path spends its time.
- The views are rebuilt after every write, so a write-heavy loop pays the build
  per revision. Grouped aggregates interleaved with single-row writes are
  therefore not faster than before.
- A pre-existing row-path defect: `sum()` over a column holding both numbers
  and text raises `TypeError` in the PostgreSQL dialect instead of a SQL error.
  Out of scope here and left as found.
