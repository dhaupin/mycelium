# T315-SQL-K9GV3: an ORDER BY page inside a range

## The gap

`WHERE n >= 500 ORDER BY n LIMIT 10` is how a cursor or time window is paged.
T309 read the page from the ordered index but always started at the first entry
and skipped non-candidates one at a time, and it built the whole exact candidate
set first. For a half-table range that is a 50,000-key set plus a 50,000-entry
walk to find ten rows.

## The change

`_ordered_range_bounds` reduces the filter to `(low, low_inclusive, high,
high_inclusive)` when every conjunct compares the ordering column and nothing
else. `_ordered_bound_index` bisects the ordered list, so the walk begins at the
first matching value and stops after the last one:

- `$gt`/`$gte`/`$lt`/`$lte`/`$eq` in any combination, flat or under `$and`;
- a contradictory range (`n > 40 AND n < 5`) yields an empty page, not an error;
- no candidate set is built and no membership test runs, and the `NULL` group is
  skipped, since a range never matches `NULL`;
- a bound of the wrong type for the column, a bool, a comparison on another
  column, `$or`, `$ne`, `$in`, or `$exists` all keep the candidate-set path.

The `want >= rows_in_range` guard now measures the range, so a page covering its
whole range still declines to the row path.

## Results

Same 100,000-row table as T309, values 0-999 with 100 rows each, best of five,
every answer compared with the row path:

| Case | Index page | Row path | Speedup |
| --- | --- | --- | --- |
| `WHERE n >= 500 ORDER BY n LIMIT 10` | 0.160 ms | 324.665 ms | 2,030x |
| `WHERE n >= 500 ORDER BY n DESC LIMIT 10` | 0.171 ms | 324.809 ms | 1,896x |
| `WHERE s >= 's45' ORDER BY s LIMIT 10` | 0.167 ms | 119.540 ms | 714x |
| `WHERE n >= 990 ORDER BY n LIMIT 10` | 0.167 ms | 5.586 ms | 33.4x |
| `WHERE n >= 400 AND n < 600 ORDER BY n LIMIT 10` | 15.101 ms | 198.229 ms | 13.1x |

The window case keeps a 15 ms floor that is not the page: `build_select_plan`
spends 16.9 ms materializing both candidate sets to estimate a two-condition
`$and`, while a single range plans in 0.05 ms, and the page itself answers in
0.055 ms. The row path pays the same planning cost, so the comparison stands;
removing it is a separate planner change.

## Evidence

- `tests/test_sql_order_limit.py` grows to 134 cases: thirteen new filtered
  statements run on three dialects against the row path (`>=`/`<`, `>`, `=`, an
  out-of-range bound, a contradictory range, a string range, a tiebreak, and
  shapes that must keep the candidate set), `_ordered_range_bounds` is checked
  against seven accepted and nine refused filters, and
  `test_a_range_starts_the_walk_at_its_first_value` proves the page reads exactly
  the two rows it returns.
- The differential fuzz already generates range filters with `ORDER BY` and
  `LIMIT`, so it now exercises this start: 1,350 statements across three
  dialects, 0 differences.
- `experiments/sql_order_limit.py`; receipt `labs/data/sql_order_limit_t315.json`.
- Full suite: 3,157 passed, 55 skipped.
