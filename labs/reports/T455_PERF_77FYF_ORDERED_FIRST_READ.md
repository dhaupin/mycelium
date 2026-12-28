# T455-PERF-77FYF: lazy ordered page read over pending index deltas

Task: `T455-PERF-77FYF`. Branch: main `rnd-151` integration on `cb2172a2`.
Date: 2026-12-28.

## What changed

- `PayloadIndex` now exposes `has_ordered_field`, `has_single_ordered_kind`,
  and `ordered_page_view`. The page view returns the base sorted list, a set
  of queued removals, and the sorted queued additions. Sorted additions and the
  removal set are cached per pending view and cleared when a delta is queued or
  materialized.
- `Engine._order_limit_select` and `Engine._order_index_rows` use the lazy view
  for single-column `ORDER BY ... LIMIT` pages with no `WHERE`. The page
  generator merges the base list and pending additions while skipping pending
  removals, so the first ordered read does not copy the full sorted list.
- Statements with a `WHERE`, two-key tie ordering, or mixed ordered kinds keep
  the existing materialized fallback. `PayloadIndex._materialize_ordered`,
  range helpers, `ordered_extreme`, snapshots, and direct `_ordered` readers
  keep their existing semantics.

Files changed: `mycelium/payload_index.py`,
`mycelium_ext/adapters/sql/executor.py`,
`tests/test_payload_index_ordered_t455.py`.

## Paired measurements

Both drivers alternate baseline and candidate worker processes so both trees
see the same shared-host noise. All runs produced SQL digest
`99118f802ee7efb3`; direct rebuild/state digests matched.

### Against the pre-fix T453 tree (`t455-prefix` at `cb2172a2`)

Receipt: `labs/data/payload_index_ordered_t455_77fyf_vs_prefix.json`.
Seven SQL trials and three direct trials.

| metric | pre-fix median (range) | fixed median (range) | timing claim |
| --- | ---: | ---: | --- |
| SQL first ordered read | 9.629 ms (8.870-20.035) | 4.582 ms (4.067-12.781) | no claim (ranges overlap) |
| SQL `txn_100` median | 2.945 ms (2.540-3.377) | 2.883 ms (2.495-3.814) | no claim (ranges overlap) |
| SQL 20-transaction total | 98.622 ms (84.854-112.711) | 96.488 ms (83.895-138.532) | no claim (ranges overlap) |
| SQL total + first read | 107.822 ms (93.915-132.746) | 101.070 ms (90.042-151.314) | no claim (ranges overlap) |
| Direct write only | 1.726 ms (1.531-2.322) | 1.534 ms (1.492-1.663) | no claim (ranges overlap) |
| Direct write + ordered read | 5.266 ms (4.833-14.291) | 4.554 ms (4.468-6.314) | no claim (ranges overlap) |

The first-read medians are lower (9.629 -> 4.582 ms), but the ranges overlap at
the tail: one candidate trial hit 12.781 ms while the baseline range was
8.870-20.035 ms. The write and total rows also overlap. **No speedup ratio is
claimed for any row in this table.** The structural receipt is
`tests/test_payload_index_ordered_t455.py`: the page reads the lazy view and
asserts pending deltas stay unmaterialized, so the first read no longer copies
or sorts the full ordered list. That is the supported fix; timing remains noisy
on this shared host.

### Against the original `82d71b04` baseline

Receipt: `labs/data/payload_index_ordered_t455_77fyf_vs_base.json`.
Seven SQL trials and three direct trials.

| metric | original baseline median (range) | fixed median (range) | timing claim |
| --- | ---: | ---: | --- |
| SQL first ordered read | 8.616 ms (3.696-11.236) | 6.390 ms (4.700-9.350) | no claim (ranges overlap) |
| SQL `txn_100` median | 8.006 ms (5.173-11.565) | 3.304 ms (2.877-6.116) | no claim (ranges overlap) |
| SQL 20-transaction total | 162.401 ms (134.227-231.977) | 108.499 ms (93.887-198.124) | no claim (ranges overlap) |
| SQL total + first read | 168.440 ms (143.014-243.214) | 114.102 ms (100.277-207.474) | no claim (ranges overlap) |
| Direct write only | 13.030 ms (7.299-13.231) | 1.427 ms (1.419-1.517) | **9.13x** |
| Direct write + ordered read | 13.032 ms (7.299-13.232) | 6.125 ms (4.189-9.635) | no claim (ranges overlap) |

Only direct write-only separates cleanly vs the original baseline. The first-read,
`txn_100`, total, and write+read ranges overlap, so those speedup ratios are not
claimed. The 23.50 ms T453 first-read regression is not present in these paired
samples and the lazy view avoids full-list materialization on the first page
(see the structural test), but timing alone does not support a first-read
speedup claim on this host. The T453 write path keeps its clean write-only win.

## Tests

```bash
PYTHONPATH="$PWD:/workspace/chats/082a3af6c60337dfb75df414/.pydeps" \
  python3 -m pytest -q \
  tests/test_payload_index_ordered_t455.py \
  tests/test_payload_index_ordered_t453.py \
  tests/test_sql_order_limit.py \
  tests/test_sql_order_page_plan.py \
  tests/test_payload_index.py \
  tests/test_payload_index_batch.py \
  tests/test_payload_index_replace_t448.py \
  tests/test_sql_point_update.py
```

**347 passed, 2 skipped** on the full T453/T455/order suite. The focused final
T455/order run after the view-cache addition passed 249 selected tests (2
skipped); the full final integration suite is recorded in the merge receipt.

New `tests/test_payload_index_ordered_t455.py` tests the lazy view against the
materialized list in both directions, mixed-kind fallback, and an end-to-end
SQL page (ascending, descending, offset) that asserts pending deltas are still
unmaterialized, then checks a range query materializes and returns the expected
rows.

## Limits

- Only no-`WHERE` single-column ordered pages use the lazy overlay. `WHERE`
  ranges, two-key tie ordering, mixed kinds, and direct `_ordered` helper users
  still materialize pending deltas.
- Pending deltas still live in memory until materialization; snapshot export
  and read helpers materialize them as before.
- The host is shared and noisy. First-read and transaction timing ranges
  overlap in both paired receipts, so no speedup ratio is claimed for those
  rows. The lazy-view test is the structural receipt; only direct write-only
  vs the original baseline has non-overlapping ranges.
