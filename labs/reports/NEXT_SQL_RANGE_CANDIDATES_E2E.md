# SQL range counts and ordered scan confirm the shared ordered slice

Date: 2026-12-22
Base: `00b81d8` (before the shared ordered slice)
Candidate: `hypha/next-wins-2` with commit `6be9de0`

## Goal

The focused candidate benchmark showed a 25-40x drop in exact range candidate
construction. This benchmark checks that the win reaches real SQL queries end
to end.

## Query paths

- `SELECT count(*) FROM t WHERE n >= 45000 AND n < 50000` plans to a same-field
  `$and` of two range clauses. `exact_candidate_count` returns `None` for this
  shape, so `_fast_count()` falls through to `payload_plan()` /
  `exact_candidate_keys()` and counts the exact key set. Before the shared
  slice, that built one set per bound and intersected them.
- The `m` and `s` range counts use the same `$and` shape.
- `SELECT id, n, m FROM t WHERE m >= 500 AND m < 600 ORDER BY n LIMIT 10`
  walks the ordered `n` index and asks `payload_plan()` for the exact `m` range
  candidates. Before the shared slice, the `m` bounds built two sets.
- `ORDER BY id LIMIT 10` is a key-order control that does not use the range
  candidate set.

## Benchmark

New script: `experiments/sql_range_candidates_e2e_speed.py`. It builds a
50,000-row SQL table with unique `n = 0..49999`, repeating `m = i % 1000`,
and 1,000 repeating `name<number>` strings. Each range covers about 10% of the
rows. Each case is warmed once and timed over 7 CPU-time trials. All result
digests match.

| Case | Rows | Baseline median | Candidate median | Speedup | Candidate best |
| --- | ---: | ---: | ---: | ---: | ---: |
| `sql_range_count_n_and` | 1 | 3.7562 ms | 0.3668 ms | 10.2x | 0.3408 ms |
| `sql_range_count_m_and` | 1 | 5.9292 ms | 0.4101 ms | 14.5x | 0.3780 ms |
| `sql_range_count_s_and` | 1 | 7.2183 ms | 0.3891 ms | 18.6x | 0.3573 ms |
| `sql_range_scan_order_m` | 10 | 7.5912 ms | 1.2678 ms | 6.0x | 1.1660 ms |
| `sql_range_scan_key_control` | 10 | 0.4258 ms | 0.4064 ms | 1.05x | 0.3921 ms |

The key-order control stays in the same range. Receipt:
`labs/data/sql_range_candidates_e2e_50k.json`.

Reproduce:

```bash
rm -rf /tmp/range-e2e-base && mkdir -p /tmp/range-e2e-base
git archive 00b81d8 mycelium mycelium_ext | tar -x -C /tmp/range-e2e-base

PYTHONPATH=/tmp/range-e2e-base python3 experiments/sql_range_candidates_e2e_speed.py \
  --count 50000 --repeats 7 --out /tmp/range-e2e-base.json
PYTHONPATH=. python3 experiments/sql_range_candidates_e2e_speed.py \
  --count 50000 --repeats 7 --out /tmp/range-e2e-candidate.json
```

## Test

New end-to-end test:
`tests/test_sql_count_plan.py::test_sql_range_routes_use_one_shared_ordered_slice`.
It builds a 60-row indexed table, makes `PayloadIndex.ordered` fail, and runs
real SQL range counts on `n` and `m` plus an ordered range scan filtered by
`m`. It checks the returned rows and that no per-bound key set was built.

Focused run with the index and SQL range tests:

```bash
python3 -m pytest -q tests/test_sql_count_plan.py tests/test_payload_index.py \
  tests/test_sql_order_limit.py tests/test_sql_scan_limit.py \
  tests/test_sql_range_pushdown.py
# 324 passed, 2 skipped
```

## Limits

- Measurements use one shared host and the pure-Python/NumPy fallback. The
  50k table is synthetic.
- The count cases use the `$and` shape that falls through to exact candidates.
  A `BETWEEN` count uses the earlier exact bisect count and was already faster.
- The ordered scan still walks the ordered index and membership set; the win
  is from building that candidate set once instead of once per bound.
- No snapshot, WAL, SQL, or JSON format changed.

🤖 Generated with Freebuff

Co-Authored-By: Freebuff <noreply@freebuff.com>
