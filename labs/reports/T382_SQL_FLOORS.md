# T382-SQL-945Z0: SQL write-path floors after issue #233

The four gaps in issue #233 measured on the same SQL write path. This pass
hardens the INSERT plan cache, documents the durability choice, halves the
transaction commit's copy work, and closes the point delete floor with deferred
ordered compaction. Host timings are noisy on the shared box; ratios and call
counts are the stronger evidence.

## 1. INSERT prepared-plan cache (done, extended)

The tree already had `_insert_plan_memo` and `_insert_fast_plan` from the T350
row-plan work, so issue #233's "no prepared INSERT plan cache" was partly
outdated. The cache was incomplete though: it keyed only on column names and
length, so creating a trigger, changing `PRAGMA foreign_keys`, or other DDL
could leave a stale fast plan (an INSERT after `CREATE TRIGGER` could skip the
trigger). The entry also rebuilt a tuple of every column name on every row.

- `_insert_plan()` now keys on a monotonic `_schema_generation` instead of
  rebuilding the column tuple each row. `_invalidate_schema_plans()` bumps the
  generation and clears the select/insert/point/autoincrement memos on table
  DDL, trigger create/drop, and `PRAGMA foreign_keys`.
- The fast plan now carries whether the single primary key is `bigint` and
  sets `last_insert_rowid` without the extra `_rowid_value`/`_display_key` call
  on every row. Integer and text key values match the general path.
- `_write_batch_owned()` lets a transaction commit hand its already cloned
  staged vectors and payloads to the store instead of cloning them a second
  time. The public `write_batch()` path still copies at its boundary, and the
  owned path still learns the store's `vector_dtype` once.

Tests: `tests/test_sql_prepared_insert_cache.py` (7) proves parameterized and
literal plan reuse, DDL drop/recreate and add-column invalidation, trigger
invalidation, `PRAGMA foreign_keys = ON` invalidation, and rowid values.
`tests/test_transaction_owned_batch.py` (6) proves the owned commit path is
used by transactions only, staged copies stay isolated, the payload index and
dtype are updated, and public `write_batch` still uses the copying boundary.

Measured in one process with the old copying path forced through
`db._write_batch_owned = None` (median of three trials per path, 20,000 rows):

| workload | old copying commit | owned commit |
| --- | --- | --- |
| transactional INSERT, us/row | 35.71 | **31.53** |
| transactional UPDATE, us/op (with payload index) | 94.85 | **98.84** |

The UPDATE SQL number is within noise; the direct 500-op commit benchmark with
a loaded payload index shows the copy saving clearly: **7.42-12.46 us/op**
owned against **17.02-20.82 us/op** copying, about half. The floor experiment
also improved the row-at-a-time insert lane from 46,161 to a 61,986 rows/s
median in two after runs, while the batch insert lane moved with host load.
A 5,000-row cProfile run dropped from 1,086,012 to 711,460 function calls and
`_insert_plan` left the top-25 hot spots.

## 2. `auto_flush=True` decision (documented, not changed)

No default changed. `docs/SQL.md` now states next to the write numbers that
they use `auto_flush=False` (and the SQL WAL journal), that the default
`auto_flush=True` writes a snapshot per statement (about 1,069 us per point
insert at 20,000 rows with fsync versus about 75 us with the WAL on and no
flush in the T349 measurement), and how to choose. The floor receipt also
carries `write_durability` so the choice travels with the numbers.
`experiments/sql_read_write_floor.py` opens stores with `auto_flush=False`.

## 3. Point delete O(n) in the position map (done)

A point `DELETE` on a prefixed table used to remove the row from five parallel
lists and rewrite the key-to-position suffix on every statement. The store now
uses deferred ordered compaction, with no on-disk format change:

- `MyceliumKV._mark_deleted_indices()` removes the row from `_key_to_id`, the
  payload index, and the caches in O(1), adds its dense position to
  `_tombstones`, and leaves the row arrays untouched. Re-putting a deleted key
  appends a new live row at the end, matching the old row order.
- `_compact_deleted()` rebuilds the arrays once in original order, drops dead
  positions, rebuilds `_key_to_id`, and invalidates the vector/code caches.
  `_maybe_compact_deleted()` runs it when the dead fraction reaches
  `max(1024, len(rows) // 4)`; wide delete batches compact immediately.
- Dense reads compact before work: vector/code matrices, index builds, fit
  reports, refit, snapshots/flush, portable export, payload columns, payload
  index builds, row-id searches, searches, `verify`, and transaction base
  views. `keys()`, `items()`, `iter_payloads()`, and `ordered_keys()` iterate
  only the live key map, and `len()` counts live keys.
- WAL replay applies deletes as tombstones and compacts once at the end;
  snapshots write only live dense rows. Payload indexes remove keys on delete
  and stay live without waiting for compaction.

The committed floor receipt (`labs/data/sql_read_write_floor_t382.json`,
20,000 rows) measures **161.65 us** fast-lane and **208.08 us** general-lane
point delete against 325.07 us for `sqlite3`; before this change the same box
measured **2,288.13 us** fast and **1,652.55 us** general. The earlier
swap-with-last and full-map-zip alternatives remain rejected; this keeps the
unordered `SELECT ... LIMIT` physical row order pinned by
`tests/test_sql_point_delete_compaction.py` and the existing DDL/rename tests.

## 4. Transactional UPDATE overhead (done for the duplicate-copy path)

`Transaction.put()` already copies the vector and clones the payload when it
stages a row. `Transaction.commit()` used to call public `write_batch()`,
which validated and copied them again. `commit()` now uses
`MyceliumDB._write_batch_owned()` -> `MyceliumKV._write_batch_owned()`, which
still validates at staging time and still checks the store's vector dtype,
but does not copy again. Isolation, last-write-wins, savepoints, rollback, WAL
encoding, change-feed recording, and read-only rejection are unchanged.

`experiments.sql_1v1` at 20,000 rows / 100 queries (`labs/data/sql_1v1_t382.json`)
reports mycelium `update` 5,185 ops/s (about 193 us/op), `delete` 9,492 ops/s,
`txn_100` p50 23.1 ms; SQLite reports `update` 20,364 ops/s, `delete` 5,356
ops/s, `txn_100` p50 2.02 ms. The transactional path is not slower than the
copying commit in the direct benchmark, and issue #233's 296-vs-194 us gap was
not reproduced on this host (autocommit with fsync writes a snapshot per
statement, measured at 758 us/op in a 20,000-row probe). The delete ops/s rise
from 6,567 to 9,492 on the same 20,000-row 100-query recipe after deferred
compaction; host noise still moves the transaction p50.

## Checks and receipts

- `tests/test_sql_prepared_insert_cache.py` (7 passed)
- `tests/test_transaction_owned_batch.py` (6 passed)
- Focused SQL/store suite (20 files, including the two new test files and
  `tests/test_sqlite_triggers.py`, `tests/test_sqlite_foreign_keys.py`,
  `tests/test_transactions.py`, `tests/test_write_batch.py`,
  `tests/test_0_4_core_safety.py`, `tests/test_sql_bulk_insert.py`,
  `tests/test_sql_update_bulk_path.py`, `tests/test_sql_ddl.py`, and
  `tests/test_sqlite_rename.py`): **305 passed, 1 skipped**; dialect/
  conformance/fuzz slice (`tests/test_sql_path_fuzz.py`,
  `tests/test_sql_conformance.py`, `tests/test_sql_dialects.py`): **59
  passed**.
- `python -m experiments.sql_read_write_floor` receipt:
  `labs/data/sql_read_write_floor_t382.json`.
- `python -m experiments.sql_1v1 --engines mycelium sqlite --rows 20000
  --queries 100` receipt: `labs/data/sql_1v1_t382.json`.
- `docs/SQL.md` updated for the durability decision and the point-delete
  compaction design.
- `tests/test_sql_point_delete_compaction.py` (5 passed) covers unordered SQL
  row order before/after reopen, deferred delete/re-put order, payload index
  and grouped column views, WAL replay/verify, compact code alignment, and
  direct portable export after a deferred delete.
- Follow-up validation: `tests/test_kv.py`, `tests/test_store.py`,
  `tests/test_payload_index.py`, `tests/test_transactions.py`,
  `tests/test_write_batch.py`, `tests/test_filtered_batch_rowids.py`,
  `tests/test_transaction_search_fast.py`, `tests/test_incremental_compact.py`,
  `tests/test_db_lifecycle.py`, `tests/test_high_recall_indexes.py`,
  `tests/test_sql_write_path.py`, `tests/test_sql_read_refs.py`,
  `tests/test_sqlite_rename.py`, `tests/test_sql_ddl.py`, `tests/test_sql_*`
  write/portable suites and `tests/test_wal*.py` all passed (191 + 227 + 160 +
  111 + 69 focused tests across runs, with skips).

All four issue #233 items are now addressed on this tree.
