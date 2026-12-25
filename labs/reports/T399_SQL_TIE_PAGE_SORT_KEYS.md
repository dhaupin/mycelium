# T399-SQL-FSW77: a tie run is selected from precomputed sort keys

## The measurement that decided the design

Profiling `ORDER BY qty DESC, id ASC LIMIT 10` over 100k rows with seven distinct
`qty` values put ~45% of the query in `tie_sort`, called once per key of a 14,300
key tie run, with `heapq.nsmallest` and the run walk taking most of the rest. The
cost was decorating 14,300 keys to keep ten, not the ordering rule.

That ruled out the two designs on the table. Zero-padding storage keys would make
key-text order numeric, but storage keys are user visible and pinned by the
frozen format digests, and it does nothing for text keys. A persisted numeric
key order would work but changes the snapshot to save work the index can do in
memory.

## What changed

`PayloadIndex.sort_keys(field, entries, make_key)` returns one precomputed sort
key per ordered entry, cached against the entries list identity and dropped in
`_invalidate_kinds()`, which every mutation and load path already calls.

The page walk carries a run as entry positions when those keys are available, so
`heapq.nsmallest` indexes the ranks instead of calling a Python sort key per key,
and only the chosen positions map back to keys.

## Measured

100k rows, `qty` in 0..6, 30 executions per case, same rows before and after.

| case | before | after | speedup |
| --- | --- | --- | --- |
| `ORDER BY qty DESC, id ASC LIMIT 10` | 4.472 ms | 2.363 ms | 1.89x |
| same, `id DESC` | 4.322 ms | 2.261 ms | 1.91x |
| same, `OFFSET 100` | 5.524 ms | 3.411 ms | 1.62x |
| same, no filter | 4.455 ms | 2.307 ms | 1.93x |
| `ORDER BY id ASC LIMIT 10` (unique) | 3.315 ms | 3.106 ms | 1.07x |
| `LIMIT 2000` (larger than the run) | 17.386 ms | 14.531 ms | 1.20x |

The first attempt selected from `zip(ranks, run)`, which allocated 14,300 tuples
per execution and regressed `LIMIT 2000` to 22.5 ms. Carrying positions removed
the allocation and turned that case into a 1.20x gain.

The low-cardinality page is now within 0 ms of the unique-key page (2.36 vs
3.11 ms, and the unique-key case pays no tie work at all), so the outlier is
gone rather than merely reduced.

## Gates

`tests/test_sql_order_page_plan.py` compares every row of 19 page shapes between
the compiled page and the general machinery; a new case proves a cached sort key
set is dropped by INSERT, UPDATE, and DELETE. Full suite: 4112 passed, 79
skipped. Receipt: `labs/data/sql_tie_page_t399.json`.

## Next

The remaining floor is common to every ordered page, not the tie rule. The write
lanes are a separate question and are recorded as `T400-SQL-XD6J6`, to be decided
by profiling encode, frame build, and fsync before any `MYCW2` change.
