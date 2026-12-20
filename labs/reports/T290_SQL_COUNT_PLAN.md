# T290-SQL-09BCN: count a range or an exact payload plan without building rows

## The gap

T284 and T287 made the *predicate* and the *page* cheap. `count(*)` was left
behind: it always went through the row path, so it built a dict per matching row
and then counted the dicts.

On 50,000 rows:

| statement | before | after |
| --- | --- | --- |
| `count(*) WHERE id > 'k045833'` (8%) | 185.35 ms | 1.81 ms |
| `count(*) WHERE id > 'k025000'` (50%) | 183.47 ms | 1.81 ms |
| `count(*) WHERE id >= ''` (all) | 183.80 ms | 1.83 ms |
| `count(*) WHERE id BETWEEN 'k020833' AND 'k024999'` | 489.38 ms | 1.84 ms |
| `count(*) WHERE n > 500` | 146.99 ms | 7.25 ms |
| `count(*) WHERE id > 'k025000' AND n > 500` (control) | 211.58 ms | 210.32 ms |
| `count(*) WHERE n IN (1, 2, 3)` (control) | 0.08 ms | 0.08 ms |

The control rows matter as much as the wins: a predicate that is not a key bound
and not an exact index plan still reads every row, and a payload `IN` list of
three values was already cheaper to check than to plan.

## The design

Two independent shortcuts, both only for a statement that is one `count(*)`
(`_counts_rows`: one item, no `GROUP BY`/`HAVING`/`DISTINCT`/`ORDER BY`/
`LIMIT`/`OFFSET`/CTE/set operation, and a `*`, a literal `1`, or a primary-key
column as the argument — a key column is never null, so `count(key)` counts
rows).

**A key range is counted, not read.** When the predicate is nothing but bounds
on the one key column (`_key_bound_expressions`), `_key_range_count` turns those
bounds into the same `(start, end)` a range read uses (`_key_range_bounds`,
factored out of `_key_range_rows`) and asks the store for the count. The T284
quarter-table guard does not apply: counting a range never walks it, so a count
over the whole table is as cheap as a count over 8%.

**An exact payload plan is counted, not checked.** `_fast_count` already
accepted `plan.where` and then re-checked every candidate payload against the
compiled filter. When the payload index can answer that filter *exactly*
(`store.payload_plan(where)` returns an exact match set instead of conservative
candidates), `_exact_payload_count` counts the match set and skips the payload
reads. A conservative plan keeps the candidate loop, so nothing about the
existing fidelity model changes: the same filter, the same semantics, only the
count is taken from the index.

Both shortcuts count only the keys of the table being queried. A prefixed table
filters by its prefix; the `documents` namespace has no prefix, so it must
exclude keys that carry another table's separator. `_visible_count` scans the
store key list once when the exact set is large (above
`EXACT_COUNT_VISIBILITY_LIMIT`), which is cheaper than a per-key test, and falls
back to the per-key test otherwise. `_key_range_count` declines when the
documents namespace shares the store with prefixed keys, because a key range
cannot express "no separator".

## Measurements

`python -m experiments.sql_key_probe --single-rows 50000`, 50,000 rows,
`docs(id TEXT PRIMARY KEY, n INTEGER)`:

| case | rows | probe | forced scan | |
| --- | --- | --- | --- | --- |
| `id > 'k045833'` | 4,166 | 1.81 ms | 185.35 ms | 102x |
| `id > 'k025000'` | 24,999 | 1.81 ms | 183.47 ms | 101x |
| `id >= ''` | 50,000 | 1.83 ms | 183.80 ms | 101x |
| `id BETWEEN 'k020833' AND 'k024999'` | 4,167 | 1.84 ms | 489.38 ms | 266x |
| `n > 500` | 49,499 | 7.25 ms | 146.99 ms | 20x |
| `n IN (1, 2, 3)` | 3 | 0.08 ms | 0.08 ms | 1.0x |
| `id > 'k025000' AND n > 500` | 24,749 | 210.32 ms | 211.58 ms | 1.0x |

At the 12,000-row default: 8% range 45.94 -> 0.55 ms (84x), 25% 41.39 ->
0.54 ms (77x), full 42.22 -> 0.55 ms (77x), 100-row window 111.97 -> 0.56 ms
(200x), `n > 500` 29.69 -> 1.66 ms (18x), and the residual and composite
controls at 0.98-1.02x.

The T287 page cases and the T280-T284 range cases are unchanged in the same
runs, and the composite-key control stays at 1.0x.

Receipts: `labs/data/sql_key_probe_t290.json` (12,000 rows) and
`labs/data/sql_key_probe_t290_50k.json` (50,000 rows).

## A transaction count was stale

The fast paths read the store's key list and payload index. A `Transaction`
overlay stages rows without touching either, so `SELECT count(*)` inside a
transaction returned the committed count: a staged `INSERT` of `c` left
`count(*)` at 2 of 3 rows. This predates the shortcuts (the old `_fast_count`
read the same store), but the new `count` surface made it worth closing. Both
shortcuts now decline when `db` has no `count` of its own, which is what marks
an overlay, and the row path answers from `db.scan`, so staged rows are counted.
That matches the T178 contract that SQL reads see staged rows.

## Verification

- `tests/test_sql_count_plan.py` (23 tests): every fast count is compared with
  the row count of the same predicate, `_key_range_rows` is spied to prove the
  range count reads no rows, `_visible_count` is spied to prove the payload
  count uses the index, a conservative plan and a residual predicate are proved
  to fall back, and two-table and mixed-prefix stores are proved to count only
  their own keys.
- `tests/test_sql_key_range.py` (59 tests) keeps the range and page coverage;
  the wide-range count test now asserts that no rows are read at all.
- Full suite: 2372 passed, 48 skipped.
- Corpora unchanged (PostgreSQL 88/88, MySQL 88/88, SQLite 57/57) and shared
  conformance 15/15.

## Next

The remaining costs in this area are core-side, not executor-side:

- `count(*) WHERE n > 500` is 7.25 ms, of which about 5 ms is
  `payload_plan` itself; a cheaper exact range count in the payload index would
  remove it.
- `count(*) WHERE id > ? AND n > 500` is 210 ms because the residual payload
  predicate forces a full range read. Intersecting a key range with exact
  payload matches is the next shape, and it would need the page order and the
  exact predicate to survive the intersection.
