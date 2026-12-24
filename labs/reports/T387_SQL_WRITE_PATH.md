# T387-SQL: the write path, from SQL row to WAL frame

The read lanes were ahead of sqlite and the write lanes were behind, which is
the wrong way around for adoption: a store nobody can load is not fast. This
pass measured a single-row `INSERT` from the statement text down to the WAL
frame and removed the work that was being done twice.

Receipt: `labs/data/sql_1v1_t387_2eng.json`. Baseline: `labs/data/sql_1v1_t383_2eng.json`.

## Where the 27.8 µs went

One `INSERT` inside a transaction, 20k rows, 100k-row board. Time split evenly
between staging the row and committing the batch:

| phase | µs/row |
| --- | --- |
| SQL staging (`_insert_fast` → `Transaction.put`) | 13.4 |
| commit (`write_batch` → WAL) | 14.4 |

Two structural findings, both the same mistake in different places: the row was
validated and cloned twice.

1. `Transaction.put` called `_vector(..., copy=True)` and `clone_payload`, and
   then `commit` handed the same rows to `write_batch`, which called
   `_vector(..., copy=True)` and `clone_payload` again. Every row was checked
   and copied twice on its way to disk.
2. A vectorless table stores a zero vector per row. The SQL layer allocated
   `np.zeros(dim)` per row, and both call sites then ran the full vector
   validation over it, including two numpy dispatches (`np.all(np.isfinite)`)
   to prove that an array it had just filled with zeros contained no NaN.

`_insert_fast` was also gated to one row per statement, so a 1000-row `INSERT`
fell through to the general row loop. That is why `bulk_insert_batch` cost the
same per row as `bulk_insert`: the batch lane was not reaching a batch path.

## What changed

- `kv._all_finite` checks a short vector in Python (`all(map(math.isfinite,
  array.tolist()))`, 0.31 µs at dim 4) and keeps numpy above 32 elements, where
  it wins. `np.isfinite(a).all()` replaces `np.all(np.isfinite(a))`; the second
  numpy dispatch was pure overhead at every size.
- `MyceliumKV._write_batch(operations, owned=)` and
  `MyceliumDB._write_batch(...)`: `owned` promises the caller already validated
  and cloned. `Transaction.commit` passes `owned=True` because that is exactly
  what `_prepare_put` did. The public `write_batch` is unchanged and still
  validates, clones, and type-checks; the changefeed hook still runs.
- `Transaction._stage_owned` / `_stage_owned_many`: the SQL executor builds the
  key, the vector, and the payload for a row and drops its references, so
  cloning them copies data nobody else can reach.
- `_insert_fast_plan` accepts a repeated shape. A multi-row statement numbers
  its parameters across every row, so row `n` is row 0's slots plus `n * arity`;
  the descriptor carries `row_count` and the fast path reads each row's slice.
  Anything else keeps the general path: a literal, a `DEFAULT`, a gap in the
  numbering, a second vector column, or an arity that does not match the column
  count.
- Every row of a batch is validated before any is written, and the rows are
  applied with one `put_many`/`_stage_owned_many`, so a statement that collides
  part-way leaves nothing behind.

## Results

100k rows, 200 queries, same host, same seed. sqlite numbers move between runs
(the row-at-a-time lane measured 378k rows/s at T383 and 236k here), so the
gain column is the honest one.

| lane | T383 | T387 | sqlite | vs sqlite | gain |
| --- | --- | --- | --- | --- | --- |
| bulk_insert | 34,916 rows/s | 46,082 rows/s | 235,720 | 5.12x | 1.32x |
| bulk_insert_batch | 37,441 rows/s | 78,408 rows/s | 1,058,555 | 13.50x | 2.09x |
| txn_100 | 9.888 ms | 9.142 ms | 4.057 | 0.44x | 1.08x |
| join | 0.648 ms | 0.540 ms | 3.687 | 6.83x | 1.20x |
| order_limit | 0.206 ms | 0.090 ms | 0.018 | 0.20x | 2.29x |

`filter_agg` 9.69x, `group_by` 69.53x, `range_count` 5.14x, and `point_get`
0.67x are unchanged. Every lane digest is identical to T383 and still equal to
sqlite's.

`bulk_insert_batch` moved from 28.3x behind sqlite to 13.5x, and it is now
2.2x faster than the row-at-a-time lane, which is what a batch lane is for.
Before this pass the two lanes were indistinguishable.

## What is left, and why it is structural

After the changes the per-row floor is the store commit (~9.7 µs) and the SQL
row build (~5 µs). sqlite's whole insert is 2.6 µs. Closing the rest is not
another micro-optimization:

- The WAL encodes one JSON payload, one key, and one float32 vector per row
  through Python (`json.dumps`, `struct.pack`, `tobytes`). A batch frame writes
  the rows one at a time into one `bytearray`. Making this competitive means a
  columnar or length-prefixed bulk encoding, which is a `MYCW` format change.
- `_write_batch` builds a `prepared` dict per row and then a second `items` dict
  per row before encoding.
- The in-memory store appends to a Python list per row; a preallocated matrix
  with a count would remove the per-row append but changes how rows are read.

None of these are safe to do inside a perf pass. They are format and layout
decisions, and the durability gate applies to all of them.

## Note on scope

`mycelium/store/kv.py`, `mycelium/db.py`, and `mycelium/transactions.py` are
core files, not SQL files. The two owned paths are additive (`owned=False`
default, public API unchanged) and the finite check is a strict micro-optimization
of an existing validation, but the write floor lives in the store, so this is
where the time was. Worth a main-thread review with that in mind.
