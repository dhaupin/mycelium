# T437: partial AND pushdown

## The gap T434 left

`to_json_filter()` is all-or-nothing: one conjunct it cannot express makes the
whole predicate unpushable, so `WHERE tenant = 't1' AND lower(title) = 'alpha'`
scanned every row. Dropping the untranslatable conjunct is safe as long as the
caller still applies the compiled predicate — the kept conjuncts form a
superset. T434 tried that and reverted, because the *consumers* could not tell a
superset filter from the predicate: `_scan_rows` stops after `offset + limit`
rows, the `DISTINCT` stop stops at `offset + limit` distinct values, and the
`count`/aggregate fast paths count index entries. Any of those on a superset
returns a wrong answer.

## The `partial` bit

The plan now carries the bit as a separate field instead of a flag:

- `SelectPlan.where_partial` (default `None`) holds the `AND` of the conjuncts
  that translated, and `where` keeps its old meaning: the field that stands in
  for the predicate. A consumer that only reads `where` therefore falls back to
  a correct full scan instead of trusting a superset, which is a stronger
  guarantee than a boolean that every call site must remember to check.
- `planner.to_json_filter_parts()` splits the top-level `AND` tree, translates
  each conjunct on its own, and returns `(filter, complete)`. `to_json_filter()`
  is unchanged, so `where_pushdown` and every exact answer stay where they were.
  An `OR` is one conjunct: dropping a branch of an `OR` would lose rows.
- `build_select_plan()` fills `where_partial` only when `where` is `None`.

## Where it is used, and where it is refused

- `_scan_rows()` reads `plan.where_partial` when `plan.where` is `None` and
  passes it to the page scan. Every caller keeps `scan_all=True` for that shape
  (`statement.where is not None and plan.where is None`), so `wanted` stays
  `None` and no early stop happens; `stop` (the `DISTINCT` stop) already
  requires `plan.where`, and the ordered-key shortcut requires `where is None`.
- `_homogeneous_range_filter()` and `_like_prefix_filter()` replace the plan
  with an exact filter; they now clear `where_partial` so `EXPLAIN` cannot show
  a partial beside a complete predicate.
- `_payload_filter(..., partial=True)` is used only by `_pushdown_chunks()`,
  which feeds `_collection_rows()`: that loop applies `keep()` to every row, so
  a superset candidate list is safe there. Counts and key-range bounds keep
  `partial=False`, because `db.count(where=...)` reads the filter as the
  predicate.
- The count, aggregate, `DISTINCT`-value, and index fast paths are unchanged and
  still require `plan.where`, so a partial plan takes the row path.

## The selectivity rule

Candidates are not free: the executor materializes them and the page scan walks
them. The first benchmark run showed that on its own:

| case (50k rows) | before | partial, no rule |
| --- | --- | --- |
| `tenant = 't7' AND n + 0 >= 0 ORDER BY n DESC LIMIT 10 OFFSET 5` | 99.2 ms | 6.6 ms |
| `n >= 10 AND n + 0 >= 0 ORDER BY n DESC LIMIT 10 OFFSET 5` | 231.2 ms | 320.3 ms |

The second predicate keeps ~100% of the table, so building its candidate set
costs more than the plain ordered scan it replaced — a 0.72x regression. The
planner now keeps a partial filter only when `_scan_candidates(where_partial)`
is at most half the table (`PARTIAL_SCAN_DIVISOR = 2`); below that it keeps the
old plan. The wide case is back to the baseline shape (1.009x with the rule),
and it is kept in the harness as a control.

## Evidence

`experiments/sql_partial_pushdown.py` builds one deterministic 50k-row corpus
per worker, alternates a baseline worktree (`ffcf970`, the T435 merge base) with
the candidate tree over five rounds, and compares result digests. Receipt:
`labs/data/sql_partial_pushdown_t437.json`.

| case | baseline | candidate | speedup | same answer |
| --- | --- | --- | --- | --- |
| `partial_scan_page` | 259.4 ms | 14.6 ms | 17.74x | yes |
| `partial_count` | 263.5 ms | 14.2 ms | 18.61x | yes |
| `partial_order_page` | 100.0 ms | 6.6 ms | 15.20x | yes |
| `partial_distinct` | 99.1 ms | 7.5 ms | 13.21x | yes |
| `wide_partial_order_page` (control, rule drops it) | 236.2 ms | 234.1 ms | 1.009x | yes |
| `full_scan_count` (control) | 368.6 ms | 369.9 ms | 0.997x | yes |
| `pushed_count` (control) | 0.073 ms | 0.070 ms | 1.043x | yes |

Tests:

- `tests/test_sql_order_limit.py`: six partial statements across PostgreSQL,
  MySQL, and SQLite, each compared with the row sort *and* with the same
  statement run with `where_partial` forced to `None`, so the narrowed scan and
  the full scan must agree.
- `tests/test_sql_planner.py`: the partial field in `EXPLAIN`, its absence for a
  complete predicate and for a non-selective one, and `to_json_filter_parts()`
  keeping only top-level `AND` keys (`OR` is opaque, no conjunct means no
  filter).
- `experiments/sql_path_fuzz.py` gained an `and_predicates()` pool (one pushable
  conjunct beside `n + 0`, `lower(s)`, `n * 1`, or an inner `OR`) and feeds it
  to queries, joins, and writes. `tests/test_sql_path_fuzz.py` passes for three
  seeds across three dialects.
- `sql/corpus/postgres/corpus.json` gains `postgres-partial-pushdown` (a filtered
  page, a filtered count, an ordered page with `OFFSET`, a `DISTINCT` page, and
  a no-match case). PostgreSQL corpus 109/109.

## Not in this slice

- A partial filter still does not feed the count, aggregate, or `DISTINCT`
  fast paths; they would need their own guard, and a wrong count is worse than a
  slow one.
- The `ORDER BY` payload-index page (`_order_index_rows`) is only used for a
  complete `where`; a partial plan takes the scan. A selective partial plus
  `ORDER BY` still improved 15.2x here because the scan shrank, not because the
  ordered list was used.
- Correlated subqueries and window frames do not use the partial filter.
