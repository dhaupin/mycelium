# T448-PERF-9HTKV: payload-index batch replacement and changed-field hints

Task: `T448-PERF-9HTKV`. Branch: `hypha/engine-wins-5`, based on `origin/staging`
at `056a52f`. Date 2026-12-28.

## What changed

- **Single ordered replacement pass.** `PayloadIndex.replace_many_delta` used to
  run `_apply_flat_prepared(removals, add=False)` and then
  `_apply_flat_prepared(additions, add=True)`. Each pass copied the whole sorted
  ordered list, so a sparse 100-key update on a 100,000-row field moved the list
  twice. The new `_apply_flat_delta` updates the `_values` and `_exists` postings
  in the same order as before, then calls `_replace_sorted_entries` (or the
  existing one-sided helpers) once per affected `(field, kind)`. The helper
  merges sorted removals and additions by entry order and copies each slice of
  the old list once. Equal entries are removed before an insertion at the same
  position, so two-pass remove-then-add semantics are preserved.
- **Cheaper canonical scalar checks.** `_canonical_and_kind` checks exact
  `str`/`int`/`float`/`bool` types first and keeps the existing branches for
  subclasses and containers. `replace_many_delta` skips a field whose old and new
  values are the same object.
- **Changed-field hints through owned transaction puts.**
  - `Transaction._stage_owned(key, vector, payload, changed=None)` and
    `_stage_owned_many(rows, changed=None)` accept an optional field-name hint.
    Rows may also carry a fourth tuple item for a per-row hint.
  - `Transaction.put_many(..., changed=None)` now accepts the same hint as
    `MyceliumDB.put_many` and the SQL executor's multi-row UPDATE call.
  - Staged operations keep the old three-item tuple unless a hint is present;
    hinted puts are `("put", vector, payload, changed)`. Savepoint clones keep
    the hint, `put`/`put_many` without a hint clears it, and `delete` clears it.
  - `commit()` passes `(key, vector, payload, changed)` rows to
    `_commit_puts_owned`; `MyceliumDB._commit_puts_owned` and
    `MyceliumKV._write_put_rows` accept both three- and four-item rows.
  - `MyceliumKV._apply_prepared(..., changed_by_key=...)` forwards per-row hints
    to `_apply_payload_index_batch`. Rows with a hint use `replace_many_delta`
    with that field set; a row without a hint gets `set(old) | set(new)`, so
    mixed hinted and unhinted commits remain exact. New keys still use
    `add_many` with the full payload.
- The main thread wired the hint at the SQL executor's single-row
  `_stage_owned` call and in the compiled point-UPDATE stage call
  (`changed=tuple(column.name for column, _ in assignments if column.name !=
  table.vector)` / `plan.changed_names`). Integrated paired total for 1,000
  point UPDATEs at 100k rows: 54.85 -> 32.51 us/op (1.69x), digests agree
  (`labs/data/sql_update_plan_integrated_151.json`).

## Measurement

`python3 -m experiments.payload_index_replace_speed --trials 9` drives
`PayloadIndex` directly, builds a fresh index outside the timed region for every
trial, and records a deterministic digest of the final index state. Baseline is
`origin/staging` at `056a52f`; the candidate has the changes above.

| case | baseline median | candidate median | median speedup | baseline best | candidate best | digests |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `patch_100k` (100 scattered rows, `changed=("price",)`) | 9.4679 ms | 4.9097 ms | **1.93x** | 6.7141 ms | 3.9321 ms | match |
| `patch_full_100k` (same patch through `replace_many`) | 11.8280 ms | 4.3140 ms | **2.74x** | 9.0512 ms | 4.0909 ms | match |
| `delta_merge_5k` (all 5,000 rows change `n`) | 23.2965 ms | 23.6305 ms | 0.99x | 18.8819 ms | 18.4374 ms | match |

The shared host is noisy; the sparse patch is the win. The all-rows merge is
flat because removals and additions are both full-size and the combined walk
still visits every entry. All final-index digests match across baseline and
candidate and across every trial. Receipt:
`labs/data/payload_index_replace_t448_9htkv.json`.

## Tests

```bash
PYTHONPATH=/workspace/chats/082a3af6c60337dfb75df414/.pydeps \
  python3 -m pytest -q \
  tests/test_payload_index_replace_t448.py \
  tests/test_payload_index.py tests/test_payload_index_batch.py \
  tests/test_transactions.py tests/test_transaction_owned_batch.py \
  tests/test_transaction_search_fast.py tests/test_sql_search_refs.py \
  tests/test_sql_point_update.py tests/test_sql_engine.py \
  tests/test_sql_insert_batch.py tests/test_sql_update_bulk_path.py \
  tests/test_write_batch.py
```

**170 passed, 1 existing fit-saturation warning.**

`tests/test_payload_index_replace_t448.py` covers:

- interleaved field additions, removals, numeric/text changes, and unchanged
  listed fields against both per-row `replace` and a fresh rebuild;
- repeated randomized rounds of sparse updates against a rebuild;
- tie ordering when keys swap values in one batch;
- owned transaction hints keeping unchanged postings intact;
- `Transaction.put_many(..., changed=...)` and `_stage_owned_many` hints;
- mixed hinted and unhinted rows in one commit;
- savepoint cloning retaining a hint and a later public `put` clearing it;
- hinted puts mixed with a delete, which takes the mapping/full-diff path.

## Limits

- A hint is a caller invariant: an unlisted changed field leaves a stale posting
  until an index rebuild, as the existing `replace_many_delta` contract states.
- Rows with no hint still pay the full field diff; per-row hints do not accelerate
  new-key insertion, which uses `add_many`.
- The benchmark measures the payload index directly, not SQL wall time. The
  main integration should re-measure `experiments/sql_point_update.py` after it
  wires the executor hint.
