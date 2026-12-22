# Close the wide LIKE scan-page candidate-set gap

Date: 2026-12-22
Base: `hypha/next-wins-2` `925b404` (PR #216)

## Gap

The LIKE prefix pushdown turned `s LIKE 'name1%'` into the exact payload range
`s >= 'name1' AND s < 'name2'`. Count and ordered pages were fast, but an
unordered scan page still called `MyceliumDB._scan_candidates()` and built a
candidate key set. On 50,000 rows the prefix matches 11,000 rows (22%). The
estimate passed the `estimate * 4 < span` gate, so the page paid about 7 ms to
build and sort 11,000 keys before reading 3 rows.

## Change

`MyceliumDB._scan_candidates(where, span, limit=None)` now also compares the
expected page walk with the candidate-set size when a page has a `limit`.
The estimate is a row count, so:

- expected key reads to fill the page are about `limit * span / estimate`;
- candidate keys to build are about `estimate`;
- the candidate set is skipped when `estimate * estimate > limit * span`.

The existing quarter-table gate still applies, so broad filters already walked
keys. Selective filters keep the candidate set when it is smaller than the
expected page walk. For example, the 40-row selective test (4 matches, limit 2)
still calls `payload_candidates`. `scan_view()` has no page limit and keeps its
old `estimate * 4 < span` rule.

The limit-aware decision is only about speed. The scan still applies the
compiled predicate and keeps key order, reverse order, cursors, `has_more`,
prefix/range bounds, clone ownership, and payload visibility unchanged.

## Benchmark

New focused script: `experiments/sql_like_scan_page_speed.py`. It builds a
deterministic 50,000-row table with 50 distinct `name<number>` values, so
`name1%` matches 11,000 rows (22%). Every case is warmed once and timed with 7
CPU-time trials. Baseline is `925b404`; candidate includes this change. All
four result digests match.

| Case | Baseline median | Candidate median | Speedup | Candidate best | Digest |
| --- | ---: | ---: | ---: | ---: | --- |
| `like_scan_page` (`LIMIT 3`) | 6.5188 ms | 0.1219 ms | 53.5x | 0.1041 ms | match |
| `like_scan_page_offset` (`LIMIT 3 OFFSET 2`) | 6.6922 ms | 0.1146 ms | 58.4x | 0.1082 ms | match |
| `like_scan_page_limit_50` (`LIMIT 50`) | 7.4753 ms | 0.3003 ms | 24.9x | 0.2868 ms | match |
| `db_scan_reverse_limit` (reverse `db.scan`, limit 3) | 7.0098 ms | 0.0324 ms | 216.3x | 0.0314 ms | match |

The scan page is now about the same cost as the ordered page (0.11-0.12 ms in
the earlier report). Receipt: `labs/data/sql_like_scan_page_50k.json`.

Reproduce:

```bash
rm -rf /tmp/like-scan-base && mkdir -p /tmp/like-scan-base
git archive 925b404 mycelium mycelium_ext | tar -x -C /tmp/like-scan-base

PYTHONPATH=/tmp/like-scan-base python3 experiments/sql_like_scan_page_speed.py \
  --count 50000 --repeats 7 --out /tmp/like-scan-base.json
PYTHONPATH=. python3 experiments/sql_like_scan_page_speed.py \
  --count 50000 --repeats 7 --out /tmp/like-scan-candidate.json
```

## Tests

New test:
`tests/test_sql_like_prefix.py::test_wide_like_scan_page_skips_the_candidate_set`.
It builds 200 rows where `name1%` covers 22% of the rows. It makes
`store.payload_candidates` fail, then checks that SQL `LIMIT 3`, SQL
`LIMIT 3 OFFSET 2`, forward `db.scan`, and reverse `db.scan` return the same
rows and page metadata in key order without building a candidate set.

Focused run:

```bash
python3 -m pytest -q tests/test_sql_like_prefix.py tests/test_scan.py \
  tests/test_sql_scan_limit.py tests/test_sql_filter_scan_refs.py \
  tests/test_sql_plan_estimate.py tests/test_sql_planner.py \
  tests/test_sql_order_limit.py
# 345 passed, 2 skipped
```

## Limits

- Measurements use one shared host and the pure-Python/NumPy fallback because
  the native extension is unavailable. The 50k corpus is synthetic.
- The gate uses the bounded estimate. If an estimate overstates a filter's
  matches, a limited page can walk more keys than expected; results stay exact
  because the compiled predicate still runs.
- `scan_view()` and unlimited full scans keep the selectivity-only gate, since
  they read every match rather than one short page.
- No snapshot, WAL, SQL, or JSON format changed.

🤖 Generated with Freebuff

Co-Authored-By: Freebuff <noreply@freebuff.com>
