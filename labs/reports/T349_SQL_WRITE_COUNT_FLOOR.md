# T349-SQL-GYH67: the write and count floors

T341 closed the INSERT dispatch cost and the point read, and measured three
remaining gaps: the insert floor, the update/delete cost, and a `range_count`
that scanned every match. This task fixes all three where the fix belongs in
the store, and reports what is left.

## What changed

### 1. `range_count` answers from the payload index

`_ordered_count()` filtered every entry of a value slice by key, so a
`count(*)` over a `BETWEEN` cost O(matches). Two changes replace that:

- `PayloadIndex.window_count(field, bounds, low, high)` filters the ordered
  values for one table key window **once per write** and caches the sorted value
  list; each count is then a pair of `bisect` calls, O(log n). The cache is
  keyed on `(field, kind, low, high)` — the table window, not the value bounds,
  because the window repeats across every count on that table. It is capped at
  8 entries and cleared by `_invalidate_kinds()`, which every index mutation
  calls.
- `MyceliumKV.key_bounds()` returns the lowest and highest stored key, cached
  until the next write. `_exact_payload_count()` uses it to skip the table
  window entirely when every key in the store belongs to that table.

`key_bounds()` exists so the covering test does not read `ordered_keys()`,
which `tests/test_sql_in_list.py` and `tests/test_sql_key_probe.py` pin as
untouched on the count path. The bounds are a store accessor, not the sorted
key list.

100,000 rows, two tables, 200 queries (the 1v1 lane):

| | before | after |
| --- | --- | --- |
| `range_count` p50 | 1.856 ms | **0.056 ms** |

Against the other engines at the same size: SQLite 0.288 ms, PostgreSQL
1.890 ms, MySQL 1.419 ms.

### 2. A point delete costs one compaction pass, not a rebuild per row

`_delete_keys()` rebuilt the whole `key -> position` map once per deleted row,
so `DELETE ... WHERE id = ?` in a loop was O(n) map writes per statement. It is
now one pass: pop the keys, delete the positions in reverse order, then rewrite
the map once from the lowest hole.

| | before | after |
| --- | --- | --- |
| `DELETE` a middle key, 20k rows | 4,158 us | **1,336 us** |
| 1v1 `delete`, 100k rows | 2,733 ops/s | **4,938 ops/s** |

The 1v1 lane batches its deletes through one transaction, so the win there is
1.8x rather than 3.2x. SQLite is 6,281 ops/s at that size; PostgreSQL 2,011,
MySQL 650.

A swap-with-last variant (move the tail row into each hole) would make a delete
O(1) in the position map. It was prototyped and **rejected**: it changes the
physical row order, which an unordered `SELECT ... LIMIT` observes, and it
breaks four tests that compare the fast paths against the row path and pin DDL
rename results. Physical order stays stable.

### 3. A WAL append no longer re-stats and re-opens the log per record

`wal.append_records()` did a `mkdir`, an `exists` + `stat`, an `open`/`read` of
the frame magic, and a second `stat` on **every** append. The store holds the
one-writer lock for its path, so those facts cannot change under it.

`WalAppendState` caches "the parent directory exists" and the frame magic, and
`_append_bytes()` takes the known start offset. The cached magic is trusted
only while the file is exactly the length this writer left it, so a replaced,
truncated, or rotated log is re-read and re-detected — that is what
`tests/test_wal_append_state.py` covers, including the legacy JSON case.

| | before | after |
| --- | --- | --- |
| `wal.append_records`, one record | 89.5 us | **45.6 us** |
| point `INSERT`, WAL on, no flush | 127 us | **75 us** |
| 1v1 `bulk_insert`, 100k rows | 29,834 rows/s | **30,706 rows/s** |

The 1v1 insert moves little because that lane spends most of its per-row time
in the parse and plan, not the append; the floor experiment isolates the append.

## Where the floors stand

20,000 rows, one table, `experiments/sql_read_write_floor.py`, one run per
configuration interleaved in one process (`labs/data/sql_read_write_floor_t349.json`):

| op | mycelium | sqlite | |
| --- | --- | --- | --- |
| `range_count` | **0.056 ms** | 0.084 ms | mycelium faster |
| `point_update` | **194 us** | 1,099 us | mycelium 5.7x faster |
| `point_delete` | 1,590 us | 453 us | sqlite 3.5x faster |
| `point_get` (param) | 20.1 us | 4.9 us | sqlite 4.1x faster |
| `bulk_insert` | 57,176 rows/s | 714,727 rows/s | sqlite 12.5x faster |
| `bulk_insert_batch` | 67,826 rows/s | 1,305,200 rows/s | sqlite 19.2x faster |

Host timing on this shared box varies run to run (the same batch insert measured
83.8k and 67.8k rows/s in two runs of the same tree), so read the ratios as
order-of-magnitude, not as a stable constant.

## What is left, and why

- **The insert floor is the parse-and-plan path, not durability.** With the WAL
  on and no flush, one `INSERT` is 74 us; the remaining 60 us is per-statement
  parsing, planning, key encoding, and the payload index update. SQLite's
  714,727 rows/s is a prepared statement in C. The next honest step is a
  prepared-statement plan cache for `INSERT` (the point read already has one),
  not another store change.
- **`DEFAULT` durability is a full snapshot write per statement.** With
  `auto_flush=True` (the default) and `fsync=True`, a point insert measures
  1,069 us because every write rewrites the snapshot. That is the documented
  durability model, not a bug; a caller that wants throughput opens with
  `auto_flush=False` or wraps writes in a transaction. Changing the default is a
  durability decision, so it stays out of this task.
- **A point delete is still O(n) in the position map.** 1,590 us at 20k rows is
  the shift; at 100k it is the 4,938 ops/s above. Closing it needs a store that
  does not keep positional arrays (tombstones plus compaction), which is a
  storage-format change.
- **The transactional update is 296 us/op** (3,382 ops/s) against 194 us/op
  outside a transaction, because staging a row and applying one `write_batch`
  frame costs more than one in-place put. Outside a transaction mycelium is
  5.7x faster than SQLite at this size.

## Receipts

- `labs/data/sql_read_write_floor_t349.json` — the floor experiment.
- `labs/data/sql_1v1.json` — the four-engine 1v1 at 100,000 rows / 200 queries.
- Tests: `tests/test_sql_count_window.py` (4),
  `tests/test_wal_append_state.py` (4); the existing count, range, payload
  index, WAL, and SQL suites stay green.
