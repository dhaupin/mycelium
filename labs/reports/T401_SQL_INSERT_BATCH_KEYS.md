# T401-SQL-RTYPK: the write lane drops its per-row bookkeeping

T400 measured the batch lane as `_insert_fast` (32%), affinity coercion (24%),
duplicate-key checks (11%), and an empty-vector `ndarray.copy` (6%). This task
takes the last three.

## What changed

- **One key check per statement.** `_insert_fast` called `storage_key in target`
  for every row, which entered `Transaction.__contains__`, re-checked the open
  state, looked in the staged operations, then entered `MyceliumDB.__contains__`,
  re-checked the open state again, and finally read the store mapping.
  `MyceliumDB.key_checker()` and `Transaction.key_checker()` now resolve that
  chain once: the transaction closure keeps reading its live operations dict, so
  a key staged by an earlier statement is still seen and a staged delete still
  reports the key absent; otherwise it answers from the store's committed mapping.
  `MyceliumKV.key_membership()` exposes that mapping read-only.
- **One zero-vector buffer per statement.** Every row without a vector value
  copied the plan's zero vector. The plan hands the array to the store by
  reference, so rows must not share one object, but they can share one buffer:
  a single `(row_count, dim)` allocation hands each row its own contiguous view.
  A single-row statement keeps the `copy()`, which is cheaper than allocating a
  matrix for one row.
- **A text key is not re-stringified.** When the key column has no coercer and
  the value is already a `str`, the key is used as is.

## Measured

100k rows, batch 1000, three runs per side on an idle machine:

| lane | T400 baseline | T401 | change |
| --- | --- | --- | --- |
| `bulk_insert` (row at a time) | 81,296 rows/s | 79,843-81,296 rows/s | flat |
| `bulk_insert_batch` (multi-row) | 123,636 rows/s | 131,797 rows/s | +6.6% |

Against the pre-T400 baseline (119,325 rows/s) the multi-row lane is 10.4%
faster. The profiled batch falls from 1.5M calls and 0.648 s to 0.91M calls and
0.466 s; `ndarray.copy` and both `__contains__` frames leave the top twelve.
`_insert_fast` own body is now 55% of what remains, which is the row loop itself.

The row-at-a-time lane is flat rather than improved: it pays a `copy()` per
statement and no per-statement checker saves anything when there is one row.

## Gates

`tests/test_sql_insert_batch.py` had nine cases covering batch atomicity, the row
count, the last rowid, vectors, and transaction visibility; four are added for
the checker's semantics (a key staged by an earlier statement still collides, a
staged delete frees the key, a part-way collision writes nothing, and a store
without a transaction still rejects a stored key). All 13 pass, full suite 4116
passed / 79 skipped. Receipt: `labs/data/sql_write_lanes_t401.json`.

## Note

`tests/test_sql_insert_batch.py` already existed; this task appended to it. An
earlier draft overwrote it, which the collected-test count caught before the
change was committed.
