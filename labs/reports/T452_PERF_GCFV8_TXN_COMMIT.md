# T452-PERF-GCFV8: staged all-put transaction commits

Task: `T452-PERF-GCFV8`. Branch: `hypha/engine-wins-8`, base `82d71b04`.
Date: 2026-12-28.

## What changed

The transaction commit path used to build three full-size row containers for
an all-put transaction: `Transaction.commit` built a list of `(key, vector,
payload[, changed])` tuples, `MyceliumKV._write_put_rows` built a second
`prepared` list, and `_apply_prepared` built a `puts` list plus a list of WAL
item dictionaries and called `_put_array` once per row (including a cache
invalidation and revision bump per row). The new path removes those extra
passes without changing the WAL frame or payload-index contract:

- `Transaction.commit` tracks `_all_puts` and passes the staged mapping
  directly to the new `MyceliumDB._commit_staged_puts` / `MyceliumKV._write_staged_puts`
  path. Existing `_commit_puts_owned` and `_write_put_rows` list callers keep
  their old interfaces. Stores without the new method fall back to the old
  path.
- `_write_staged_puts` validates and normalizes owned rows once, captures old
  payloads for replacements, builds the WAL item dictionaries, appends one
  `batch` frame, and calls `_apply_put_mapping_items`. That helper updates the
  arrays in one loop (one `mark_dirty`, one cache invalidation, and the same
  total revision increment) and runs one payload-index batch update. When the
  table has no existing keys it calls `add_many` directly instead of copying
  the whole payload dict first.
- Compact stores keep the existing prepared path; no WAL bytes, codec codes,
  or compact semantics change.
- `Transaction.key_checker` reuses its closure while the staged map and the
  committed key mapping are the same objects, and clears it on savepoint
  restore and close. `_stage_owned` and `_record_put` inline the common
  no-hint case, and `_stage_owned_many` has a tight branch for triple rows
  with no uniform hint.
- `Transaction.commit` keeps the general put/delete path when any delete was
  staged; after a savepoint restore it conservatively uses that general path.

## Measurement

`experiments/txn_commit_speed.py` ran five alternating baseline (`82d71b04`,
`engine-base-152`) and candidate (`engine-commit`) rounds at 100,000 rows,
1,000-row batches, and 20 blocks of 100 point UPDATEs. Each worker ran in a
fresh process; digests matched in every round for all three workloads.
Receipt: `labs/data/txn_commit_t452_gcfv8.json`.

Shared-host ranges are wide, so use the medians and ranges together:

| workload | metric | baseline median (range) | candidate median (range) | median speedup |
| --- | --- | ---: | ---: | ---: |
| `bulk_insert` (100k single-row, one txn) | total | 1,941.6 ms (1,835–2,270) | 1,434.5 ms (1,134–1,767) | **1.35x** |
| | commit | 901.7 ms (797–1,072) | 505.9 ms (418–667) | **1.78x** |
| | stage | 1,038.1 ms (1,019–1,198) | 879.0 ms (716–1,194) | 1.18x (ranges overlap) |
| | rows/s | 51,503 (44,046–54,482) | 69,708 (56,597–88,200) | **1.35x** |
| `bulk_insert_batch` (100 batches) | total | 1,240.3 ms (1,026–1,552) | 915.2 ms (798–1,108) | **1.36x** |
| | commit | 885.0 ms (680–1,070) | 537.9 ms (480–630) | **1.65x** |
| | stage | 355.3 ms (298–482) | 377.3 ms (318–509) | 0.94x (noise) |
| | rows/s | 80,628 (64,423–97,436) | 109,263 (90,243–125,289) | **1.36x** |
| `txn_100` (20 txns of 100 point UPDATEs) | median txn | 10.884 ms (7.56–19.69) | 9.529 ms (7.84–15.74) | 1.14x (overlap) |
| | median commit | 9.397 ms (6.05–17.41) | 7.532 ms (6.29–13.15) | 1.25x (overlap) |

The bulk insert commit results are the clear win: commit ranges do not
overlap for `bulk_insert_batch` and almost do not for `bulk_insert`; the
row-at-a-time stage result overlaps and is partly noise. `txn_100` moves in
the right direction but its ranges overlap heavily; treat it as weak/noisy
evidence on this shared host. Single-row `bulk_insert` staging improved from
the cached key checker and inline stage path, though the ranges overlap.
The 99,392-row gap in `bulk_insert_batch` commit is consistent with removing
the per-row tuple lists and per-row `_put_array` overhead; WAL encoding itself
was not changed.

## Tests

```bash
PYTHONPATH=/workspace/chats/082a3af6c60337dfb75df414/.pydeps python3 -m pytest -q \
  tests/test_transaction_staged_puts_t452.py tests/test_transactions.py \
  tests/test_write_batch.py tests/test_wal.py tests/test_db.py \
  tests/test_sql_insert_batch.py tests/test_sql_insert_fast_path.py \
  tests/test_sql_update_bulk_path.py tests/test_sql_point_update.py \
  tests/test_payload_index_replace_t448.py
```

**140 passed, 1 existing fit-saturation warning.** The transaction spy test
now targets `_write_staged_puts`; the lifecycle and DB contract suite also
passed with the workspace venv (`47 passed`), covering crash recovery and WAL
contracts around the changed transaction path.

`tests/test_transaction_staged_puts_t452.py` covers bulk replacements plus
new keys with payload-index rebuild parity, changed-field hints through
`_stage_owned` and `_stage_owned_many`, one WAL frame for a staged batch,
key-checker cache invalidation after delete/savepoint restore, compact-store
fallback, and a store without the fast writer falling back to
`_write_put_rows`.

## Integrated rerun (with T453 and T454)

`experiments/txn_commit_speed.py --rounds 5` rerun with the integrated
`rnd-151` tree as candidate (`labs/data/txn_commit_t452_gcfv8_integrated.json`)
gave non-overlapping ranges on the main lanes: `bulk_insert` total 1,893.2 ->
1,269.6 ms (1.49x), commit 967.9 -> 598.3 ms (1.62x), rows/s 52,820 -> 78,768;
`bulk_insert_batch` total 1,220.1 -> 952.3 ms (1.28x), commit 867.4 -> 533.7 ms
(1.63x), rows/s 81,963 -> 105,007; `txn_100` median 8.832 -> 4.187 ms (2.11x),
commit 7.559 -> 2.982 ms (2.54x). The batch staging difference (382.7 -> 374.8 ms)
still overlaps and is noise. All digests matched.

## Limits

- WAL encoding (`mycelium/store/wal.py`) and payload-index code
  (`mycelium/payload_index.py`) were outside this task and not changed.
- The staged mapping path is used only when every staged operation is a put
  and the store is not compact; all other cases keep the existing path.
- Shared-host timings are noisy; repeat the paired receipt if a smaller
  difference matters. The `txn_100` and single-row staging ranges overlap.
