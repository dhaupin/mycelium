# Compound-filter pages: count candidates instead of materializing them

## The gap

A range or negative compound filter such as `WHERE bucket <> 'b1'` has no exact
index count. `planner._scan_candidates` and `MyceliumDB.scan` therefore called
`payload_candidates`, which builds and sorts the whole candidate key set before
a page can start. On 50,000 rows, a `LIMIT 10` page took 15 ms and every
filtered `DISTINCT` page paid the same cost even though it reads only a few
matches.

## The change

`mycelium.payload_index.candidate_count(where, index)` now counts conservative
candidates for the shapes that can be counted without a key set:

- single-field exact filters, ranges, `$exists`, `$in` / `$nin` and `$ne`;
- a same-field `$and` of `$ne` tests, which covers SQL `<>`;
- a same-field `$or` of null and missing shapes, plus disjoint scalar equality
  unions.

All other shapes still fall back to `candidate_keys`, so estimates do not
change.

`PayloadStore.payload_candidate_count` uses the counter. It caches the lazily
built payload index when a count is returned, but does not call `mark_dirty`,
so store state and snapshot behavior keep their previous contract. The planner
uses the count for `estimated_candidates` and never materializes candidates for
these filters. `_TransactionStore` returns `None`, so transaction planning
keeps scanning exact rows.

`MyceliumDB.scan` and `scan_view` use the count only to decide a path:

- count 0 returns an empty page or view without reading keys;
- a selective filter (`count * 4 < range size`) still builds and sorts its
  candidate set as before;
- a broad filter scans keys in order and stops at the `limit`, with the
  compiled predicate checking each payload.

Visibility, cursors, prefixes, key ranges, reverse order and residual
predicates are unchanged.

## Measurements

50,000 rows, PostgreSQL dialect, minimum
(`experiments/sql_scan_limit_bench.py`; baseline from
`labs/data/sql_scan_limit_t295.json` and `labs/data/sql_scan_limit_t297.json`):

| Statement | Before | After |
| --- | --- | --- |
| `SELECT id FROM documents WHERE bucket <> 'b1' ORDER BY id LIMIT 10` | 15.17 ms | **0.17 ms** |
| `SELECT id FROM documents WHERE bucket <> 'b1' LIMIT 10` | 15.08 ms | **0.15 ms** |
| `SELECT id FROM documents WHERE bucket = 'b1' ORDER BY id LIMIT 10` | 1.27 ms | **0.14 ms** |
| `SELECT id FROM documents WHERE bucket = 'b1' ORDER BY id DESC LIMIT 10` | 1.28 ms | **0.17 ms** |
| `SELECT DISTINCT bucket FROM documents WHERE bucket <> 'b1' LIMIT 3` | 15.33 ms | **1.12 ms** |
| `SELECT DISTINCT bucket FROM documents LIMIT 2` | 0.06 ms | 0.05 ms |

All eight benchmark shapes report zero reference failures. Receipt:
`labs/data/sql_scan_limit_range_candidates.json`.

## What is pinned

- `test_candidate_count_matches_candidate_keys_for_counted_shapes` checks the
  counter against `candidate_keys` for every supported shape and checks that
  unsupported shapes return `None`.
- `test_payload_candidate_count_avoids_compound_candidate_sets` makes
  `candidate_keys` fail and verifies compound counts still work.
- `test_explain_counts_compound_filter_without_materializing_candidates` checks
  the planner estimate and execution with `payload_candidates` disabled.
- `test_a_compound_filter_page_does_not_build_a_candidate_set` covers three
  dialects and three key orders; it makes `payload_candidates` fail, matches
  the full query reference and bounds payload reads to 6 for `LIMIT 4`.
- `test_scan_view_large_compound_filter_never_builds_candidate_set` pins the
  same rule for `scan_view`.

Local checks: 156 passed in the focused index, planner, scan, count and
transaction tests; 190 passed and 3 skipped in the SQL fuzz, corpus, range,
dialect, write, count-plan and filtered-search files.
