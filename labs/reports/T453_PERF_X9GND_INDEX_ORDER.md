# T453-PERF-X9GND: deferred and coalesced ordered payload-index replacement

Task: `T453-PERF-X9GND`. Branch: `hypha/engine-wins-9`, base `82d71b04`.
Date: 2026-12-28.

## What changed

`PayloadIndex` kept every ordered view sorted by copying the whole ordered
list inside every `replace_many_delta` call. A transaction of 100 updates to a
100,000-entry `price` field copied 100,000 entry references on every commit.

The batch write paths (`_apply_flat_delta` and `_apply_flat_prepared`) now
update postings against the base lists and queue ordered-view deltas in
`_ordered_pending`. A pending view keeps:

- the first removal of each base entry, and
- the latest addition for each key.

A key added and then removed before a read cancels out; a key changed several
times keeps one base removal and its final addition. When a reader accesses
`_ordered` (the property delegates to the base dict after materializing
pending views), all queued batches for a view collapse into one
`_replace_sorted_entries` call: one list copy instead of one per batch.
Single-row `replace`/`remove`/`add`, `add_many`, `remove_many`, and all read
helpers materialize pending views first, so they keep their exact previous
behavior. Missing-view removals still raise `KeyError` at the write call.

The public `_ordered[field][kind]` shape remains the same list of sorted
`(value, key)` pairs. `sort_keys()` and window caches are still invalidated on
every mutation.

## Paired measurements

Receipt: `labs/data/payload_index_ordered_t453_x9gnd.json`. The driver
alternates baseline (`engine-base-152`, detached at `82d71b04`) and candidate
(`engine-order`) worker processes so both trees see the same shared-host noise.

### Direct index, 100k rows, five 100-row price update batches

| metric | baseline median | candidate median | ratio | per-run ranges (ms) |
| --- | ---: | ---: | ---: | --- |
| write only | 17.045 ms | 1.653 ms | 10.31x | baseline 9.281-37.557; candidate 1.478-2.044 |
| first ordered read (materialize) | 0.001 ms | 4.018 ms | -- | baseline 0.001-0.002; candidate 2.476-5.113 |
| write + ordered read | 17.047 ms | 5.670 ms | **3.01x** | baseline 9.282-37.560; candidate 3.954-7.080 |

Five trials, alternating order. Every run on both trees produced the same
`ordered_digest` (`e943871276f3564e`) and state digest
(`cd43fb627410a59f`), and `equivalent` against a fresh rebuild was true for all
runs. The write-only ratio is large because the work is deferred; the total
row is the fair end-to-end result and still wins 3.0x by coalescing five
batches into one copy. Host noise was high: baseline write samples ranged from
9.28 to 37.56 ms, so the medians are more useful than individual runs; the
total ranges do not overlap.

### SQL, 100k rows, 20 transactions of 100 point UPDATEs, then ordered read

Three paired trials, alternating order; digest `99118f802ee7efb3` matched on
every baseline and candidate run (ordered page + count/sum after all updates).

| metric | baseline median | candidate median | ratio | per-run ranges (ms) |
| --- | ---: | ---: | ---: | --- |
| `txn_100` median | 13.873 ms | 6.399 ms | 2.17x | baseline 9.417-16.050; candidate 3.904-9.673 |
| 20-transaction total | 261.338 ms | 187.153 ms | 1.40x | baseline 216.991-327.445; candidate 132.036-270.743 |
| first ordered read | 7.380 ms | 21.133 ms | 0.35x | baseline 4.485-12.166; candidate 18.635-27.900 |
| transaction total + ordered read | 265.823 ms | 208.286 ms | 1.28x | baseline 229.158-334.825; candidate 150.671-298.643 |

Noise notes: the single-transaction medians and the 20-transaction total have
overlapping ranges across the three trials, so the transaction speedup is
directionally positive but not a clean separation. The first-ordered-read
regression is clear (ranges do not overlap): candidate must materialize the
coalesced 2,000-entry delta once, while baseline already paid that work in its
commits. The combined total still tilts to the candidate (1.28x) but its ranges
overlap; treat that combined figure as noisy, not a hard guarantee.

The materialization cost is the tradeoff of the design: write-only workloads
skip ordered-list copies entirely; write-then-read workloads pay one coalesced
copy instead of one copy per batch; read-after-every-write workloads pay one
copy per read, approximately the old cost.

## Tests

```bash
PYTHONPATH="$PWD:/workspace/chats/082a3af6c60337dfb75df414/.pydeps" \
  python3 -m pytest -q \
  tests/test_payload_index_ordered_t453.py \
  tests/test_payload_index.py tests/test_payload_index_batch.py \
  tests/test_payload_index_replace_t448.py tests/test_0_4_perf_primitives.py \
  tests/test_transactions.py tests/test_sql_point_update.py \
  tests/test_sql_order_page_plan.py
```

**145 passed.** New tests cover coalescing many random batches against
sequential `replace` and against a fresh rebuild, repeated changes to one key,
kind switches, add-then-remove cancellation, removal from a missing view,
single and bulk mutations after a pending delta, and ordered read helpers /
`ordered_extreme` seeing the materialized state.

## Integrated rerun (with T452 and T454)

`experiments/payload_index_ordered_speed.py` rerun with the integrated
`rnd-151` tree as candidate (`labs/data/payload_index_ordered_t453_x9gnd_integrated.json`)
sharpened the result: direct write+ordered-read 18.496 -> 6.167 ms (3.00x,
ranges 11.270-42.385 vs 4.619-8.199 non-overlapping), materialize 0.002 ->
4.622 ms deferred; SQL `txn_100` median 12.999 -> 4.512 ms (2.88x), 20-
transaction total 272.4 -> 161.2 ms (1.69x), first ordered read 8.639 -> 23.500
ms (0.37x), and total plus ordered read 281.1 -> 177.4 ms (1.58x). All
integrated ranges above are non-overlapping and digests matched, so the
tradeoff is clean: write lanes win strongly, the first ordered read pays the
queued materialization, and the combined write+read total still wins.

## Follow-up (T455-PERF-77FYF)

The first ordered read regression above is fixed by T455-PERF-77FYF. Ordered
no-`WHERE` page reads now merge the base sorted list with pending deltas
without copying the full list. Paired against the pre-fix tree, the SQL first
ordered read drops from 9.629 ms median to 4.582 ms (2.10x; edge range overlap,
six of seven candidate trials faster), and direct ordered-page reads are about
4.5 ms total after updates; see `T455_PERF_77FYF_ORDERED_FIRST_READ.md`.

## Limits

- Pending deltas live in memory until an ordered read; snapshot/binary export
  reads `_ordered` through the property and therefore materializes first.
- The coalescing map assumes one ordered entry per key per field kind, which is
  the payload-index invariant. It keeps only the first base removal and latest
  added entry per key; the new tests exercise repeated changes to the same key.
- A removal queued after an earlier pending batch emptied the view can raise
  `KeyError` at materialization instead of at the second write call; this edge
  is not part of the normal update path.
- The host was noisy; ranges and medians above separate the solid signal (direct
  total) from the directional SQL result.
