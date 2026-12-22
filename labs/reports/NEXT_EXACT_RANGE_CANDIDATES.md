# Exact range candidates from one shared ordered slice

Date: 2026-12-22
Base: `00b81d8` (PR #216 branch `hypha/next-wins-2`)

## Gap

`_exact_field_candidates` built one key set per range operator and then
intersected them. `{"n": {"$gte": 0, "$lt": 5000}}` called `index.ordered()`
twice: once for the large lower-bound tail and once for the upper-bound head.
`$and` of two range clauses did the same through two child calls. The final
intersection was one contiguous slice of the same ordered list, so the extra
sets and intersection were wasted work.

## Change

One helper, `_range_candidates(index, field, bounds)`, now validates the bounds,
calls `ordered_bounds()` for each, takes the largest lower bound and the
smallest upper bound, and builds one key set from `entries[start:end]`.

It is used in three places:

- `_exact_field_candidates`: all range operators in one field mapping share a
  slice, including when combined with `$ne` or other checks.
- `_exact_node_candidates`: nested exact `$and` nodes are flattened, same-field
  range-only clauses are grouped, and each field gets one slice. This covers the
  `$and` shape the SQL planner emits for `n >= x AND n < y`.
- `_field_candidates`: the conservative planner shares the same range helper.

Semantics are unchanged: invalid operands still return `None` for fallback,
mixed number/string bounds return an empty set, reversed or empty intervals
return an empty set without slicing, and a single-bound range still builds one
set. Existing non-range operators, `$or` behavior, fallback rules, and payload
index formats are unchanged.

## Tests

New test:
`tests/test_payload_index.py::test_exact_range_candidates_use_one_shared_ordered_slice`.
It replaces `index.ordered` with a function that fails, then checks
`exact_candidate_keys` and `candidate_keys` against brute-force `matches` for:

- combined numeric and string ranges;
- repeated lower bounds;
- empty intervals;
- mixed number/string bounds;
- range plus `$ne`;
- `$and` of same-field ranges;
- nested `$and` of same-field ranges;
- `$and` with ranges on two fields.

It also checks that invalid operands still return `None`.

Focused run:

```bash
python3 -m pytest -q tests/test_payload_index.py \
  tests/test_filtered_batch_rowids.py tests/test_scan.py \
  tests/test_sql_like_prefix.py tests/test_sql_order_limit.py \
  tests/test_sql_range_pushdown.py tests/test_sql_planner.py \
  tests/test_sql_plan_estimate.py tests/test_count_delete_where.py \
  tests/test_transaction_search_fast.py
# 308 passed, 2 skipped
```

## Benchmark

New focused script: `experiments/exact_range_candidates_speed.py`. It builds a
50,000-row `PayloadIndex` with unique `n = 0..49999` and 1,000 repeating
`name<number>` strings. Each range covers about 10% of the rows. Cases are
warmed once and timed over 7 CPU-time trials. Baseline is `00b81d8`; all
candidate counts and digests match.

| Case | Keys | Baseline median | Candidate median | Speedup | Candidate best |
| --- | ---: | ---: | ---: | ---: | ---: |
| `exact_n_range` (`$gte` + `$lt`) | 5,000 | 6.0573 ms | 0.2360 ms | 25.7x | 0.1864 ms |
| `exact_n_range_and` (`$and` of two bounds) | 5,000 | 7.9055 ms | 0.2330 ms | 33.9x | 0.1856 ms |
| `exact_n_range_nested_and` (nested `$and`, three bounds) | 4,000 | 5.3017 ms | 0.1312 ms | 40.4x | 0.1143 ms |
| `exact_s_range` (`$gte` + `$lt` on strings) | 5,000 | 9.1463 ms | 0.2835 ms | 32.3x | 0.2757 ms |
| `exact_n_single_bound` (control) | 5,000 | 0.2920 ms | 0.2242 ms | 1.30x | 0.1742 ms |

The single-bound case already built one set and stays in the same range.
Receipt: `labs/data/exact_range_candidates_50k.json`.

Reproduce:

```bash
rm -rf /tmp/exact-range-base && mkdir -p /tmp/exact-range-base
git archive 00b81d8 mycelium mycelium_ext | tar -x -C /tmp/exact-range-base

PYTHONPATH=/tmp/exact-range-base python3 experiments/exact_range_candidates_speed.py \
  --count 50000 --repeats 7 --out /tmp/exact-range-base.json
PYTHONPATH=. python3 experiments/exact_range_candidates_speed.py \
  --count 50000 --repeats 7 --out /tmp/exact-range-candidate.json
```

## Limits

- Measurements use one shared host and the pure-Python/NumPy fallback. The
  50k corpus is synthetic.
- Ranges on one field share one slice. Ranges on different fields still build
  one set per field, which is the minimum needed for an exact intersection.
- A combined mapping that mixes range bounds with non-range operators keeps the
  range bounds in one shared slice but still intersects with the other checks.
- No snapshot, WAL, SQL, or JSON format changed.

🤖 Generated with Freebuff

Co-Authored-By: Freebuff <noreply@freebuff.com>
