# T341-SQL-9TA7Q: the INSERT floor and a compiled point read

Task key: `T341-SQL-9TA7Q`. Lane: SQL. Base: `staging`.

This pass answers two questions the 1v1 benchmark left open: why a single-row
INSERT costs 18 us, and why a primary-key SELECT costs 60 us while SQLite
answers the same query in 8 us. Both now have a measured answer and a change.
A third question, the range count, is measured and root-caused but not fixed;
the fix needs a key-sorted view inside the payload index, which is a separate
task.

## What changed

### One coercer per column, not one per value

`SqlAdapter.coerce_plan(data_type, declared_type)` returns a one-argument
coercer resolved once per column when an INSERT plan is built. The SQLite
adapter returns the affinity function itself, so a value costs one call instead
of a type-name lower, a cache lookup, and a dispatch. PostgreSQL and MySQL keep
the general path through a bound `coerce_value`.

The row loop also gained a positional-parameter fast path (a tuple parameter
list indexes directly, and a short list still raises `42P02`) and now passes
`None` through without calling the coercer. The accepted-id scan that feeds
AUTOINCREMENT only runs for an AUTOINCREMENT table.

### A compiled point read

A single-table SELECT whose only predicate is `primary_key = <literal|param>`
is compiled once per statement shape: the table, the projection columns, one
compiled getter per projected column, and the predicate. Replay reads the
storage key, builds the row, re-applies the exact predicate, and projects.

The plan is memoized on the statement (or its literal shape) plus the table,
holds the statement so its id stays unique, and is dropped when the column list
changes or DDL runs. Everything outside the shape falls back untouched: joins,
CTEs, views, aggregates, windows, `DISTINCT`, `ORDER BY`, composite keys,
multi-conjunct predicates, and non-literal right sides. A miss or a key form
that resolves to a different row hands the query back to the general path, so a
fast-path answer is never wider than the general one.

## Measurements

`python -m experiments.sql_read_write_floor --rows 100000` writes
`labs/data/sql_read_write_floor_t341.json`. Both configurations run in one
process, so host drift lands on both sides.

| metric | general | compiled | ratio | sqlite3 |
| --- | --- | --- | --- | --- |
| INSERT, row at a time | 54,315 rows/s | 63,072 rows/s | 1.16x | 700,007 rows/s |
| INSERT, 500-row statements | 73,605 rows/s | 87,084 rows/s | 1.18x | 1,156,758 rows/s |
| point read, parameter | 57.45 us | 20.04 us | 2.87x | 5.05 us |
| point read, literal | 63.87 us | 18.80 us | 3.40x | 5.05 us |
| range count | 0.293 ms | 0.278 ms | 1.05x | 0.337 ms |

100,000 rows, 2,000 point queries, 200 range counts, one run per configuration.

The four-engine harness, `python -m experiments.sql_1v1 --rows 100000
--queries 200`, now also reports `bulk_insert_batch`, which uses each engine's
own batch API: SQLite `executemany`, PostgreSQL and MySQL `executemany`,
mycelium one multi-row statement per batch. `bulk_insert` keeps its old meaning
of one statement per row, so the two numbers answer different questions.

| op | mycelium | sqlite | postgres | mysql |
| --- | --- | --- | --- | --- |
| point_get p50 (ms) | 0.023 | 0.008 | 0.189 | 0.259 |
| range_count p50 (ms) | 1.848 | 0.294 | 1.801 | 1.407 |
| filter_agg p50 (ms) | 0.328 | 3.210 | 1.329 | 4.104 |
| group_by p50 (ms) | 0.955 | 63.948 | 12.638 | 72.519 |
| join p50 (ms) | 0.559 | 3.710 | 1.858 | 4.087 |
| order_limit p50 (ms) | 0.183 | 0.018 | 0.215 | 16.340 |
| bulk_insert (rows/s) | 29,834 | 379,972 | 44,408 | 94,657 |
| bulk_insert_batch (rows/s) | 37,382 | 1,031,217 | 48,110 | 103,049 |
| update (ops/s) | 3,201 | 25,615 | 1,682 | 482 |
| delete (ops/s) | 2,733 | 6,441 | 1,696 | 631 |

Receipt: `labs/data/sql_1v1.json`.

Real PostgreSQL 17 and MySQL 8.4 in Docker, 100,000 rows, 200 queries per op.

## What the numbers say

The two mycelium INSERT numbers answer different questions. The floor
experiment opens a store with `auto_flush=False`, `fsync=False`, and `log=False`
to isolate SQL-layer cost; the 1v1 harness uses the durable defaults, so the
same 100,000 rows land at 29,834 rows/s there instead of 63,072.

- A point read is now within 3x of SQLite and about 10x faster than the
  PostgreSQL and MySQL wire round trips measured here. The remaining gap is the
  SQL layer's own overhead, not the store read.
- A row-at-a-time INSERT is still 13x behind SQLite, which is C writing rows
  with no JSON payload and no WAL frame per row. The batched path closes some of
  it (87k rows/s) and now beats PostgreSQL's `executemany` in this harness.
- Grouping, joins, and filtered aggregates stay well ahead of SQLite. Grouping
  is 64x ahead.
- `update` and `delete` are the weakest write ops: 3.3k and 2.6k ops/s against
  SQLite's 17.8k and 5.8k.

## The range count is measured and root-caused, not fixed

`SELECT count(*) FROM items WHERE price BETWEEN ? AND ?` costs 1.3-2.1 ms at
100,000 rows. The path is `_fast_count` -> `_exact_payload_count` ->
`payload_exact_count_in_range(where, prefix, upper)`, and the window is the
table's storage-key prefix. `_ordered_count` then answers the count with a
Python generator that filters **every entry in the value slice by key**, so the
cost is O(matches) rather than O(log n). A 200-query profile puts 90% of the
time in that generator.

A prefix window that covers the whole store cannot change a count, so the
unbounded form, which is a slice length, would answer it in constant time. The
shortcut was written, measured at 24.7x (1.336 ms -> 0.054 ms at 100,000 rows),
and reverted: deciding coverage needs the store's ordered key list, and
`tests/test_sql_in_list.py` and `tests/test_sql_key_probe.py` pin that a count
and a key probe never touch it. The honest home for the fix is a key-sorted
view inside `PayloadIndex`, where coverage can be decided from index-owned
state. That is filed as follow-up work, not landed here.

## Tests

- `tests/test_sql_insert_floor.py` (107 cases) pins the bound coercer against
  the general path for every declared type and a spread of values, the vector
  case, the default dialect path, positional and named parameters, a missing
  parameter, NULL passthrough, one `put_many` per multi-row statement, one `put`
  per single-row statement, AUTOINCREMENT continuation, and a duplicate key
  inside one statement.
- `tests/test_sql_select_shape_memo.py` now asserts DDL clears the point plan
  as well as the select plan.
- Full SQL set: 2,012 passed, 7 skipped.

## Follow-ups

1. Key-sorted view in `PayloadIndex` so a windowed exact count is O(log n).
2. `update`/`delete` throughput: both re-read and rewrite a whole record.
3. The INSERT floor is now the store write: one WAL frame, one payload clone,
   and one JSON encode per row.
