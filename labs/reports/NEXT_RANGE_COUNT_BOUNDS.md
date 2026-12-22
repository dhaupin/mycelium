# Exact counts for same-field `$and` range clauses

Date: 2026-12-22
Base: `staging` `f2743a2`
Branch: `hypha/range-count-next`

## Gap

`exact_candidate_count()` counted a single field mapping such as
`{"n": {"$gte": 0, "$lt": 5000}}` from the ordered index, but returned `None`
for the `$and` shape the SQL planner emits for `n >= 0 AND n < 5000`:

```python
{"$and": [{"n": {"$gte": 0}}, {"n": {"$lt": 5000}}]}
```

SQL count therefore fell through to `payload_plan()`, built the exact
candidate key set from the shared ordered slice, and counted its length.

## Change

`mycelium/payload_index.py` now has one `_range_slice()` helper shared by
range candidate construction and range counts. It validates bounds, merges
same-kind bounds into one `[start, end)` ordered slice, and treats mixed
number/string or empty intervals as an empty slice.

`_exact_and_range_count()` counts that slice through `_ordered_count()`:
- it flattens nested `$and` nodes;
- accepts range clauses on one field, including combined operators in one
  child mapping;
- accepts same-field `$ne` clauses and subtracts their ordered subranges
  from the range count, deduplicating equal canonical values;
- supports optional key bounds (`low <= key < high`) for `db.count()` and
  prefixed SQL tables;
- returns `None` for different fields, non-range operators, empty `$and`,
  invalid operands, and shapes handled by `_exact_and_ne_count()`.

`exact_candidate_count()` and `exact_candidate_count_in_range()` call the new
helper after single-field counts and before the `$ne`-chain count. No key set
is built on these paths. Candidate planning, fallback rules, snapshots, WAL,
SQL, and JSON formats are unchanged.

## Tests

- `tests/test_payload_index.py::test_exact_candidate_count_handles_same_field_range_and`
  checks counts and key-bounded counts against brute-force `matches()` for
  numeric and string ranges, repeated bounds, combined mapping operators,
  nested `$and`, `$ne` exclusions (including `None`, duplicate equal values,
  and out-of-range values), mixed number/string bounds, empty intervals, and
  unsupported fallbacks.
- `tests/test_sql_count_plan.py::test_sql_same_field_range_count_uses_bounds_without_candidates`
  makes `payload_plan()` and `PayloadIndex.ordered()` fail, then checks real
  SQL counts for `n >= 20 AND n < 40`, the same query with `AND n <> 30`,
  repeated bounds, an `m` range, and a key-bounded residual. It spies
  `payload_exact_count()` / `payload_exact_count_in_range()` to confirm the
  `$and` shape reached the bounds count.

Focused run:

```bash
python3 -m pytest -q tests/test_payload_index.py tests/test_sql_count_plan.py \
  tests/test_sql_range_pushdown.py tests/test_count_delete_where.py
# 72 passed
```

## Benchmark: direct count

`experiments/exact_range_count_speed.py` builds a 50,000-row `PayloadIndex`
with unique `n` and repeating `m` and `name<number>` values. It compares the
old key-set count (`len(exact_candidate_keys(...))`) against the new bounds
count. Each case is warmed once and timed over 7 CPU trials. All results match.
Receipt: `labs/data/exact_range_count_50k.json`.

| Case | Matches | Key-set median | Bounds median | Speedup |
| --- | ---: | ---: | ---: | ---: |
| `count_n_range_and` | 5,000 | 0.2897 ms | 0.0058 ms | 50.0x |
| `count_n_range_and_ne` | 4,999 | 1.9123 ms | 0.0134 ms | 142.7x |
| `count_m_range_and` | 5,000 | 0.2812 ms | 0.0055 ms | 51.1x |
| `count_s_range_and` | 5,000 | 0.3289 ms | 0.0062 ms | 53.1x |
| `count_n_range_and_key_window` | 5,000 | 0.9547 ms | 0.4700 ms | 2.0x |
| `count_n_single_bound_keys_reference` | 5,000 | 0.2317 ms | 0.0035 ms | 66.2x |

The single-bound row is a reference for key-set cost only; that shape already
used the exact bounds count before this change. The key-window row still walks
the ordered slice to check key bounds, so its gain is smaller.

## Benchmark: real SQL end to end

`experiments/sql_range_candidates_e2e_speed.py` builds a 50,000-row SQL table
and runs real PostgreSQL-dialect SQL counts and an ordered range scan. Baseline
is `staging` `f2743a2` (which already had the shared ordered slice); candidate
is this branch. Each case is warmed once and timed over 7 CPU trials. All result
digests match. Receipt: `labs/data/sql_range_count_bounds_e2e_50k.json`.

| SQL case | Baseline median | Candidate median | Speedup |
| --- | ---: | ---: | ---: |
| `SELECT count(*) ... WHERE n >= 45000 AND n < 50000` | 0.3567 ms | 0.0646 ms | 5.5x |
| same + `AND n <> 47500` | 3.7588 ms | 0.0775 ms | 48.5x |
| `WHERE m >= 500 AND m < 600` count | 0.4732 ms | 0.0576 ms | 8.2x |
| `WHERE s >= 'name0500' AND s < 'name0600'` count | 0.4997 ms | 0.0571 ms | 8.8x |
| `WHERE m range ORDER BY n LIMIT 10` | 1.7162 ms | 1.6600 ms | 1.03x |
| `WHERE m range ORDER BY id LIMIT 10` (key-order control) | 0.4065 ms | 0.4334 ms | 0.94x |

The ordered scan and key-order control stay in the same range because they do
not use the count path.

Reproduce:

```bash
rm -rf /tmp/range-count-base && mkdir -p /tmp/range-count-base
git archive f2743a2 mycelium mycelium_ext | tar -x -C /tmp/range-count-base

PYTHONPATH=. python3 experiments/exact_range_count_speed.py \
  --count 50000 --repeats 7 --out labs/data/exact_range_count_50k.json

PYTHONPATH=/tmp/range-count-base python3 experiments/sql_range_candidates_e2e_speed.py \
  --count 50000 --repeats 7 --out /tmp/range-count-base.json
PYTHONPATH=. python3 experiments/sql_range_candidates_e2e_speed.py \
  --count 50000 --repeats 7 --out /tmp/range-count-candidate.json
```

## Limits

- Measurements use one shared host and the pure-Python/NumPy fallback. The
  50k corpus is synthetic and timings moved between runs, especially the SQL
  scan controls.
- Ranges must be on one field. Different-field `$and`, cross-field `$or`,
  range combined with equality/`$in`, and nested `$or` still fall back to the
  candidate-set planner.
- Key-bounded counts still walk the ordered slice to test key bounds; there is
  no secondary key-ordered view.
- No snapshot, WAL, SQL, or JSON format changed.

🤖 Generated with Freebuff

Co-Authored-By: Freebuff <noreply@freebuff.com>
