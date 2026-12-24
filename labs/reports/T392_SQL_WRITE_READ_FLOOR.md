# T392-SQL-T98SW: the SQL write and read floors, one row at a time

Task: `T392-SQL-T98SW`. Branch `staging`. Date 2026-12-24.

The 1v1 harness (`experiments/sql_1v1.py`) runs the same 100,000-row schema and
the same 200-query plan against Mycelium's embedded SQL engine and SQLite. This
pass works on the three lanes where the gap was still wide and the cost was
clearly ours, not the storage format:

- `bulk_insert` / `bulk_insert_batch`: the per-row cost of staging a row and
  turning it into one WAL frame.
- `order_limit`: the row-projection cost of an ordered page.
- `point_get`: the row-projection cost of a primary-key read.

Every lane digest is unchanged, so the answers are byte-identical; only the
work to produce them moved.

## Result

Mycelium, 100k rows, 200 queries, 4-core sandbox. `after` is
`labs/data/sql_1v1_t392_after.json`; `repeat` is
`labs/data/sql_1v1_t392_repeat.json`, a second quiet run used to separate signal
from noise.

| lane | before | after | repeat | SQLite | gap before | gap after |
| --- | --- | --- | --- | --- | --- | --- |
| `point_get` (ops/s) | 69,134 | 90,543 | 86,155 | 109,833 | 1.59x | 1.21-1.28x |
| `order_limit` (ops/s) | 9,939 | 15,107 | 15,498 | 49,111 | 4.94x | 3.01-3.25x |
| `bulk_insert` (rows/s) | 64,251 | 73,406 | 71,638 | 400,342 | 6.23x | 5.45-5.51x |
| `bulk_insert_batch` (rows/s) | 91,477 | 112,704 | 115,028 | 951,422 | 10.40x | 8.44-9.14x |
| `update` (ops/s) | 11,770 | 12,325 | 12,227 | 25,045 | 2.13x | 1.95-2.03x |
| `txn_100` (ops/s) | 95 | 90 | 97 | 205 | 2.16x | 1.99-2.28x |

`update` and `txn_100` were not touched; both moved inside their own run-to-run
spread (the first after-run put `txn_100` at 90, the repeat at 97). The lanes
that were already won (`filter_agg` 0.32x, `group_by` 0.02x, `delete` 0.56x) and
`range_count` / `join` / `filter` are unchanged within noise.

Carried over from the same session's earlier work and included here: the WAL
small-vector path, the empty-vector short circuit, the cached payload encoder,
and the `(payload, storage_key) -> tuple` projectors for `ORDER BY ... LIMIT`
and primary-key point reads.

## What changed

1. `mycelium/store/wal.py`
   - `_write_vector` writes the four-byte empty frame without touching NumPy,
     packs vectors up to 64 wide with one `struct.Struct` per width (no
     float32 cast: `struct` rounds the doubles the same way), and guards the
     pack so a float64 coordinate past the float32 range stays the store's
     normal non-finite `ValueError` instead of an `OverflowError`.
   - The flat payload writer caches one encoder per payload key order, binds the
     `(part, key)` pairs and the list `append` locally, and spells integers and
     floats with `str` (identical output to the bound `__repr__`, ~50 ns less
     per number).
2. `mycelium/store/kv.py`
   - `_write_batch` no longer builds two dicts per row: it prepares
     `(is_put, key, vector, payload)` tuples and hands them to
     `_apply_prepared`, which encodes the frame and applies the rows.
   - `_write_put_rows` is the owned-triple door: a transaction stages exactly
     `(key, vector, payload)`, so committing a put-only batch skips the mapping
     round-trip entirely.
   - `_payload_refs` reads payloads without copying vectors for projections
     that cannot see them.
3. `mycelium/transactions.py` / `mycelium/db.py`
   - `Transaction.commit` hands owned triples to `_commit_puts_owned` when every
     staged operation is a put, and keeps the mapping path (and its `batch`
     frame with deletes) otherwise. The change feed is still fed through the
     one `_record_change` hook, and only when a feed is configured.
4. `mycelium_ext/adapters/sql/executor.py`
   - `_insert_fast` hoists the plan-derived values (plain payload slots, NOT
     NULL names, table prefix, separator guard) out of the row loop, builds the
     payload with one comprehension when no column needs coercion, and checks
     NOT NULL as each value is read instead of in a second pass. Both walk the
     columns in declared order, so the reported offence is the same one.
   - `_order_page_projector` builds the ordered page straight from
     `(payload, storage_key)`, and `_run_point_select` projects from the stored
     payload for a typed key equality. A key the index lists but the store no
     longer holds still answers one NULL-filled row.

## Why not the obvious alternatives

- **Emit `put_many` for a put-only `write_batch`.** It replayed identically and
  was worth ~2% of the insert lane, but six places pin the batch record shape
  (`tests/test_update_where.py`, `tests/test_update_range.py`, and the two
  update receipts under `experiments/`). A format-visible change for 2% is the
  wrong trade; the frame stays `batch`.
- **Cache the payload encoder by key count and check the keys on the fly.**
  `{"a": 1, "b": 2}` and `{"b": 2, "a": 1}` are different byte streams because
  the canonical writer keeps insertion order. Resolving the key tuple per row
  is the price of byte-exact output, and it stays.
- **Fuse the SQL row loop into per-column slices.** The remaining `execute`
  cost is dominated by building one payload dict per row; that dict is what the
  store and the payload index need, so the slice trick moves work rather than
  removing it.

## Where the insert time goes now

One transaction, 100 inserts of 1,000 rows, one commit, 100,000 rows
(`/tmp/bench/split4.py` shape, wall clock):

| phase | before | after |
| --- | --- | --- |
| `execute` (build + stage a row) | 4.37 us | 4.05 us |
| `commit` (`_write_batch`) | 7.25 us | 6.13 us |
| `_append_log` (frame build + write + one fsync) | 3.28 us | 3.14 us |
| `_put_array` (apply one row) | 1.08 us | 1.06 us |

Both columns are wall clock, unprofiled, on the same sandbox. The run also
reads 86,057 rows/s before and 98,148 rows/s after for the single-transaction
shape, which is the lane `bulk_insert_batch` measures.

The commit side is where the mapping round-trip lived: `Transaction.commit`
built 100,000 dicts, `_write_batch` re-validated them into 100,000 more, and a
third list followed. `execute` is unchanged because the row build was already
tight after T391; its remaining cost is the payload dict, the string key, and
the zero vector.

## Verification

- `python -m pytest -q`: 4054 passed, 79 skipped on the final tree.
  `node --test tests/*.test.mjs`: 343 tests, 342 passed, 1 skipped.
  `python scripts/check_docs.py`: 426 files, 0 missing. `task_ids.py check`:
  277 rows, max T392. `check_release.py`: 0.5.0. `npm run check`: coreforge 40
  gates, 0 fail.
- Every lane digest matches the pre-change receipt, which is the pass/fail
  condition for a query-path change.
- New tests: `test_payload_encoder_matches_canonical_json_for_scalars` pins the
  `str` spelling of exponents, `-0.0`, and 64-bit integers against
  `json.dumps`; `test_small_vector_path_rejects_coordinates_past_float32` pins
  the overflow guard;
  `test_transaction_commit_keeps_the_mapping_path_for_deletes` pins the
  fallback for a transaction that deletes.
- `tests/test_transaction_owned_batch.py` now spies on `_write_put_rows` for the
  put-only commit; `tests/test_http_sql_paths.py` traces both `_get_many_refs`
  and `_payload_refs` when it asserts the HTTP page reads only its rows.
- `labs/data/search_perf_baseline_20k.json` is refreshed: the T379 provenance
  guard fails closed when `mycelium/db.py` or `mycelium/store/kv.py` change, and
  both did here. The refresh keeps the same chosen plan (`nprobe=2`,
  `candidates=50`), the same recall (0.982), and the same corpus hash; only the
  timings and the source fingerprint moved. `experiments/search_gate.py` passes
  against the refreshed baseline.

## Reproduce

```bash
python -m experiments.sql_1v1 --engines mycelium sqlite --rows 100000 \
  --queries 200 --out labs/data/sql_1v1_t392_after.json
python -m pytest tests/test_wal.py tests/test_sql_order_limit.py \
  tests/test_sql_point_read.py tests/test_transaction_owned_batch.py -q
```
