# T317-SQL-JTXZJ: a plan estimate without a key set

## The gap

Every statement asks the planner for `estimated_candidates`. A single field was
counted from the index, but a filter with two conditions was not: `_scan_candidates`
fell through to `candidate_keys()`, which materializes the whole intersection or
union as a set of keys just to call `len()` on it. On 100,000 rows a two-range
window spent 13.3 ms planning, and the row path paid the same cost, so
`WHERE n >= 400 AND n < 600` was 15.1 ms even after the page read itself became
0.055 ms (T315).

## The change

`estimate_candidate_count` bounds a filter without building a key set:

- a single field is counted exactly, including range, `$ne`, `$in`, and `$exists`;
- `$and` takes the smallest child count, which bounds the intersection;
- `$or` adds the child counts, which bounds the union;
- an implicit top-level conjunction is treated like `$and`.

`MyceliumKV.payload_estimate_count()` exposes it, and `_scan_candidates()` tries
it before `payload_candidate_count()`/`payload_candidates()`. The result is
clamped to the table size.

The plan field is an estimate and stays one: for a two-range window it reports
60,000 where 20,100 rows match. `EXPLAIN` therefore shows an upper bound for a
multi-condition filter instead of an exact count. Nothing in the engine branches
on the value; the only reader is the plan report.

## Results

100,000 rows, best of five, from `experiments/sql_plan_cost.py`:

| Case | Plan now | Plan before | Query |
| --- | --- | --- | --- |
| `WHERE n >= 400 AND n < 600` | 0.029 ms | 13.267 ms | 0.233 ms |
| `WHERE n > 10 OR s = 's3'` | 0.028 ms | 12.786 ms | 13.384 ms |
| `WHERE n >= 500` | 0.016 ms | 0.014 ms | 0.192 ms |
| no filter | 0.004 ms | 0.004 ms | 0.087 ms |

The two-range window is the case T315 could not fix: 198.2 ms as a row path,
15.10 ms with the range start, 0.233 ms now. A single-condition filter is
unchanged, so this adds no cost to the common case.

The `$or` query still spends 13.4 ms after planning because the executor needs
the union as a real key set to filter rows. That is a separate shape.

## Evidence

- `tests/test_sql_plan_estimate.py`: seven bounded filters, four shapes with no
  bound (`$and: []`, `$or: []`, an empty filter, a non-mapping), a plan that
  refuses to materialize a key set (the store's `payload_candidates` and
  `payload_candidate_count` are replaced with a raiser), and an `EXPLAIN` check
  that the estimate is an upper bound of the rows returned.
- `tests/test_http_sql_paths.py`: seven statements answered through `/v1/query`
  match the row path with the shortcuts disabled, and an HTTP page reads only
  the rows it returns. This is the path a connector consumer uses.
- `experiments/sql_plan_cost.py`; receipt `labs/data/sql_plan_cost_t317.json`.
- Full suite: 3,178 passed, 55 skipped. Differential fuzz: 1,350 statements,
  0 differences.
