# SQL ordered-page OFFSET reads and literal-prefix LIKE pushdown

Date: 2026-12-22
Base: `hypha/next-wins` `8ef2fce`

## Changes

### 1. Ordered-index OFFSET pages read only the returned rows

`Engine._order_index_rows` previously collected `offset + limit` keys and read
all of them with `_get_many_refs`, even though the caller later sliced the
page. It now walks the same null/value/tie order, skips the first `offset`
matching keys, collects only `limit` keys, and reads only those rows. The
outer projection skips its second offset slice when the ordered index already
returned the page. The `want >= visible` and ranged-page decline checks keep
their old behavior.

Tests in `tests/test_sql_order_limit.py` prove OFFSET pages read exactly the
returned keys for ascending, descending, filtered, range, tiebreak, and
explicit NULLS FIRST/LAST pages on the applicable dialects. A zero-limit page
reads no rows.

Benchmark: `experiments/sql_order_limit.py --count 100000` on the same host,
baseline `8ef2fce` vs this branch:

| Case | Baseline | Candidate | Speedup |
| --- | ---: | ---: | ---: |
| `ORDER BY n LIMIT 10` | 1.750 ms | 1.753 ms | 1.00x |
| `ORDER BY n DESC LIMIT 10` | 1.823 ms | 1.806 ms | 1.01x |
| `ORDER BY n LIMIT 10 OFFSET 5000` | 15.845 ms | 2.530 ms | 6.26x |

The OFFSET page now reads 10 rows instead of 5010 rows on a 100k-row table.

### 2. Literal-prefix LIKE queries use the loaded payload index

`Engine._like_prefix_filter` translates a plain `LIKE` tree into an exact
payload-index filter before execution. For a case-sensitive, plain-compare
text column whose payload index is already loaded and whose values are strings
or null, `literal%` becomes the half-open range `literal <= s < next` and a
wildcard-free pattern becomes an exact equality. The existing
`_like_prefix_literal` wildcard/escape rules are reused, including the refusal
of ESCAPE clauses and failing patterns.

Count uses the existing exact range count (`_ordered_count` bisect) without
materializing keys or reading rows. Ordered pages use the ordered-index range
path and the new OFFSET read fix. Plain scan pages use the pushed range filter
and read at most one lookahead row past the page.

It falls back to the normal scan when the payload index is missing, the column
is not text, the field has mixed kinds, the dialect folds LIKE (MySQL/SQLite),
the adapter folds text, the store has key prefixes/separators, the query is a
transaction overlay, or the predicate has wildcards/escapes that cannot be
proved exact.

`tests/test_sql_like_prefix.py` covers safe count/page/order/limit/offset,
parameter patterns, combined AND/OR filters, wildcard/escape fallbacks, folding
dialects, unindexed stores, prefixed/shared stores, transactions, and mixed
payload kinds. Every case compares with the normal scan path.

Benchmark: `experiments/sql_like_prefix_speed.py --count 50000 --repeats 5`
(50 distinct `name<i>` strings, so `name1%` matches 11,000 rows), baseline
`8ef2fce` vs this branch, matching result digests:

| Case | Baseline best | Candidate best | Speedup | Digest |
| --- | ---: | ---: | ---: | --- |
| `count(*) WHERE s LIKE 'name1%'` | 46.1242 ms | 0.0599 ms | 770.0x | match |
| ordered page `ORDER BY s LIMIT 3 OFFSET 2` | 49.8176 ms | 0.1115 ms | 446.8x | match |
| scan page `LIMIT 3` | 45.3044 ms | 6.0631 ms | 7.47x | match |

## Reproduce

```bash
# Baseline source at 8ef2fce
mkdir -p /tmp/offset-like-base
git archive 8ef2fce mycelium mycelium_ext | tar -x -C /tmp/offset-like-base

PYTHONPATH=/tmp/offset-like-base python3 experiments/sql_order_limit.py --count 100000
PYTHONPATH=. python3 experiments/sql_order_limit.py --count 100000

PYTHONPATH=/tmp/offset-like-base python3 experiments/sql_like_prefix_speed.py \
  --count 50000 --repeats 5 --out /tmp/like-base.json
PYTHONPATH=. python3 experiments/sql_like_prefix_speed.py \
  --count 50000 --repeats 5 --out /tmp/like-candidate.json
```

## Verification

- `python3 -m pytest -q tests/test_sql_like_prefix.py tests/test_sql_order_limit.py`:
  195 passed, 2 skipped.
- `python3 -m pytest -q tests/test_sql*.py`: 1712 passed, 6 skipped, 1 warning.
- `python3 -m compileall -q mycelium_ext/adapters/sql/executor.py tests/test_sql_like_prefix.py tests/test_sql_order_limit.py`: passed.
- `git diff --check`: passed.

## Limits

- Measurements are one shared host; the LIKE scan page still pays the
  existing scan-page candidate-set heuristic for a 22%-wide prefix (6 ms vs
  0.11 ms for the ordered page). Count and ordered pages are the main wins.
- LIKE pushdown requires an already loaded payload index. A store without one
  keeps the old scan.
- LIKE on folding dialects (MySQL/SQLite), `ILIKE`, `NOT LIKE`, `ESCAPE`,
  patterns with `_` or a wildcard before the end, prefixed/shared stores, and
  transactions keep the old scan.
