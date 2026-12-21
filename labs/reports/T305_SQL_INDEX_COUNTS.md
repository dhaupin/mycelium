# T305-SQL-WXK5N: GROUP BY counts and count(DISTINCT col) from the index

## The gap

`SELECT s, count(*) FROM t GROUP BY s` built every row to increment a
counter, and `count(DISTINCT s)` built every row to fill a set. The payload
index already holds one posting list per value: the group count is the posting
length, and the distinct count is the number of non-null values.

## The change

- `Engine._index_counts(table, db, field, where)` returns
  `(counts, candidates)`: a canonical value to row-count map, plus the exact
  filtered key set. It refuses a missing index, a key prefix, a multi-table
  store, a non-exact filter, and a list or object value.
- `_fast_distinct_count` answers `count(DISTINCT col)` (values with a non-zero
  count) and `count(col)` (non-null rows) for one item with no group, order,
  limit, or offset.
- `_fast_group_counts` answers a one-column `GROUP BY` whose items are the
  group column and/or `count(*)`/`count(col)`. Explicit nulls and rows that
  never carried the field share one NULL group; `count(col)` reports 0 for it,
  `count(*)` reports its size. `LIMIT`/`OFFSET` evaluate through
  `_limit_value`, so the MySQL negative-limit rule still applies.
- Group order: the row path emits a group when a key-ordered scan first meets
  it, which is the order of each group's smallest storage key. The fast path
  sorts groups by `min(posting)` and reproduces that order exactly.

## Results

100,000 rows, 8 dimensions, 50 text values, 1,000 integer values, payload index
built, PostgreSQL grammar, best of 10 runs, each answer compared with the row
path:

| Statement | Fast | Row path | Speedup |
| --- | --- | --- | --- |
| `SELECT s, count(*) ... GROUP BY s` | 4.621 ms | 251.614 ms | 54x |
| `SELECT n, count(*) ... GROUP BY n` | 5.591 ms | 254.361 ms | 46x |
| `SELECT count(DISTINCT s) FROM t` | 0.047 ms | 384.463 ms | 8,233x |
| `SELECT count(DISTINCT n) FROM t` | 0.199 ms | 405.677 ms | 2,039x |
| `SELECT count(s) FROM t` | 0.050 ms | 374.529 ms | 7,501x |

`SELECT count(*) FROM t` is unchanged at 0.033 ms; T290 already answered it.

Receipt: `labs/data/sql_index_counts_t305.json`; reproduce with
`python -m experiments.sql_index_counts --count 100000 --out labs/data/sql_index_counts_t305.json`.

## What it refuses

- A filtered `GROUP BY`. The row path visits a filtered scan's candidates in
  set order, so its group order is not key order; answering from the index
  would change the row order of an unordered query. The bench keeps
  `SELECT s, count(DISTINCT n) FROM t GROUP BY s` as a control at 1.0x.
- `sum`, `avg`, `min`, `max` beside a count, `HAVING`, `ORDER BY`, `DISTINCT`,
  a second group column, `count(DISTINCT col)` inside a group, and an argument
  that is not the group column.
- A group column that is the primary key (the storage key is not a payload
  value) or the vector column, and any store whose keys are prefixed or shared
  between declared tables.
- A transaction: the index does not hold staged rows, so the check is
  `hasattr(db, "count")` plus the store's own index, and a staged write is
  invisible until the commit updates the index (pinned by a test).

## Tests

`tests/test_sql_group_counts.py`: 78 cases. Twenty-two statements run on three
dialects against a database with the index and one without and must return
identical rows, including the refused shapes (`ORDER BY`, two group columns,
`HAVING`, `GROUP BY id`, `count(DISTINCT id)`). The rest pin the merged NULL
group, a filtered group falling back, `count(col)` versus `count(*)` on the
NULL group, and the commit visibility rule.

The differential fuzz now toggles both methods, so `PROJECTIONS`' `count(n)`,
`count(DISTINCT n)`, and `GROUP BY` statements compare the shortcut with the
row path: 1,350 statements, 0 differences.

Full suite: 2,663 passed, 53 skipped.
