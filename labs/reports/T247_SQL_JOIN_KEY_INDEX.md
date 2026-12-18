# T247 - SQL - Join-key payload-index pruning

## Verdict

A filtered inner or left join no longer has to materialize the whole other
side. When the left side is already small and the right side has no pushed
predicate, the executor sends the distinct left join values to the right
payload index as an `$in` candidate filter before it reads the right rows. The
exact hash join still runs on the returned rows.

This is the join-key counterpart to T246. T246 prunes a join side from its own
`WHERE` predicate; T247 - SQL prunes the unfiltered side from the filtered side's
join values.

On 50k rows at d8:

| Query | Before | After | Speedup |
| --- | ---: | ---: | ---: |
| Left-filtered join, `LIMIT 100` | 67.92 ms | 7.96 ms | 8.53x |
| Left-filtered join count | 29.01 ms | 5.70 ms | 5.09x |
| Right-filtered join control | 45.02 ms | 46.25 ms | unchanged |

A left range that matches 25,000 rows stays at 160.03 -> 160.46 ms because the
executor skips the prefilter rather than scanning the left side twice.

## Implementation

- `mycelium_ext/adapters/sql/executor.py`
  - `_join_payload_filter()` validates a join key against the catalog and
    builds `{column: {"$in": values}}` only for payload fields. Primary keys,
    `rowid`, and the vector column are rejected.
  - `_join_index_filter()` accepts inner and left joins with two base tables,
    a filtered left side, no right-side pushed predicate, at most 10,000 left
    rows, and at most 4,096 distinct join values. It rejects non-finite or
    non-scalar values and string values when the adapter has no text pushdown.
  - `_relation_rows()` passes that filter to the right `_collection_rows()`
    call through a new `extra_filter` argument. The filter is combined with
    any existing payload pushdown with `$and`; the exact SQL predicate and the
    exact join condition still run.
  - `_fast_join_count_direct()` collects the filtered left join values once,
    uses them as the same right-side `$in` prefilter, then counts from the
    cached left value keys. It consults `payload_candidates()` first and skips
    the prefilter when the left candidate set is above 10,000 rows, so a broad
    range does not add an extra left scan.
- `experiments/sql_bench.py` adds `join_left_filter` and
  `join_left_filter_count` to the fixed 50k-row benchmark.
- `tests/test_sql_c4.py` covers filtered inner and left joins, the filtered
  count, and a right join that must keep unmatched right rows.
- `tests/test_sql_dialects.py` covers MySQL case-insensitive text join keys so
  the fallback stays correct when the payload index cannot represent the
  collation.

## Bounds and fallbacks

The optimization is deliberately narrow:

- inner and left joins only; right and full joins need unmatched right rows;
- single-column equality or single-column `USING` keys only;
- both sides must be base tables, not CTEs, views, virtual tables, or nested
  joins;
- the left side must already have a pushed predicate;
- the right side must have no pushed predicate;
- at most 10,000 left rows and 4,096 distinct join values;
- scalar finite values only;
- text values only when the adapter supports text pushdown, which excludes
  MySQL's case-insensitive and accent-insensitive collation;
- primary-key, `rowid`, and vector keys are skipped because the payload index
  does not own them.

Any failed check returns `None` and the executor keeps the T246 path or the
full materialization path. The exact join always runs, so a conservative
candidate set cannot change results.

## Measurements

Receipts:

- `labs/data/sql_join_probe_t247.json` - before/after, 5 repeats.
- `labs/data/sql_bench_t247.json` - full 50k-row benchmark.

The baseline was measured on `fba1d77` in a detached worktree with the same
benchmark queries. Best-of-5:

```text
join_left_filter          67.92 -> 7.96 ms   (8.53x)
join_left_filter_count    29.01 -> 5.70 ms   (5.09x)
join_filter               45.02 -> 45.24 ms  (control)
```

Full benchmark after T247 - SQL:

```text
count_all              1.8 ms
filter_eq              2.5 ms
filter_range          24.8 ms
like_prefix           79.6 ms
group                 55.1 ms
order_top10           60.6 ms
join_count            58.4 ms
join_filter           46.3 ms
join_filter_count     28.5 ms
join_left_filter       8.0 ms
join_left_filter_count 5.6 ms
project_100            0.2 ms
expression           142.3 ms
concat_unordered     164.0 ms
concat_ordered       271.4 ms
```

## Verification

- PostgreSQL corpus: 88/88
- MySQL corpus: 88/88
- SQLite corpus: 56/56
- Focused SQL tests: `tests/test_sql_c4.py` 18 passed;
  `tests/test_sql_dialects.py` 26 passed
- Full Python suite: recorded in `labs/TASKS.md`

## Remaining work

- Per-left-row join-key probes when the left side is large and the right side
  is selective.
- Right/full join key pruning that preserves unmatched right rows.
- Composite join keys and non-equality join predicates.
- Cases where both sides have pushed predicates; the current pass deliberately
  skips those to avoid adding a second candidate filter.
