# Bounded estimate gate for filtered scans

Date: 2026-12-22
Base: `staging` `c5560be`

## Change

`MyceliumDB._scan_page()` and `MyceliumDB.scan_view()` used
`payload_candidate_count()` as the selectivity gate. For cross-field `$or` and
other shapes that count could not bound cheaply, that method called
`candidate_keys()`. A broad scan therefore built and sorted a near-full key set
only to throw it away and walk key order.

Both scan paths now call a shared `_scan_candidates(where, span)` helper:

- `store.payload_estimate_count(where)` is the upper-bound estimate.
- An estimate of `0` exits early with an empty page or view. This is sound
  because every estimator branch returns an upper bound.
- Candidate keys are built only when `estimate * 4 < span`.
- A missing estimate or a broad estimate walks ordered keys and applies the
  predicate until `LIMIT` is full.
- Key order, reverse order, cursors, `has_more`, and payload clone ownership are
  unchanged.

No payload-index estimator change was needed.

## Item #5 verification: exact payload range counts

Fresh staging already contains `payload_exact_count()`,
`payload_exact_count_in_range()`, and the cached
`MyceliumKV.has_key_separator()`. No code change was made for item #5.

Baseline measurement with `python3 -m experiments.sql_key_probe
--single-rows 50000 --repeats 3` (50,000 rows):

| Case | T290/T291 report | Current staging |
| --- | ---: | ---: |
| `count(*) WHERE n > 500` (`single_count_payload`) | 7.25 ms | 0.16 ms |
| `count(*) WHERE id > ... AND n > 500` (`single_count_residual`) | 6.85 ms | 3.12 ms |
| `count(*) WHERE n IN (1, 2, 3)` | 0.08 ms | 0.10 ms |

The exact unbounded payload count no longer builds a key set. The residual
count stays on the exact range path and no longer calls the row path.

## Benchmark

`experiments/scan_filter_gate_speed.py` builds a deterministic 100,000-row
table (`n = (row * 7919) % 1000`, `s = s{row % 50}`), compares baseline
`c5560be` and the candidate in alternating subprocesses, and hashes every
returned row or scan item. Four rounds, best of three trials, CPU time.

| Case | Baseline median (ms) | Candidate median (ms) | Speedup | Digest match |
| --- | ---: | ---: | ---: | --- |
| `sql_or_broad_limit`: T317 `WHERE n > 10 OR s = 's3' LIMIT 5` | 24.6202 | 0.1947 | 118.07x | yes |
| `sql_and_broad_limit`: `WHERE n > 10 AND s <> 's3' LIMIT 5` | 42.1101 | 0.2006 | 202.59x | yes |
| `sql_and_selective_limit`: `WHERE n = 757 AND s = 's3' LIMIT 5` | 0.3065 | 0.2619 | 1.19x | yes |
| `scan_or_limit` | 24.5066 | 0.0490 | 503.64x | yes |
| `scan_or_reverse_limit` | 25.3448 | 0.0452 | 560.66x | yes |
| `scan_and_broad_limit` | 31.6143 | 0.0537 | 616.27x | yes |
| `scan_and_selective_limit` | 0.1858 | 0.1059 | 1.71x | yes |
| `scan_view_or_prefix` (990 rows) | 31.2467 | 5.4805 | 5.63x | yes |

All eight digest rows matched between baseline and candidate. The broad T317
SQL case also dropped from 29.957 ms to 0.158 ms in
`experiments.sql_plan_cost --count 100000` on the same host.

Reproduce:

```bash
mkdir -p /tmp/next-wins-base
git archive c5560be mycelium mycelium_ext | tar -x -C /tmp/next-wins-base
PYTHONPATH=. python3 experiments/scan_filter_gate_speed.py \
  --count 100000 --trials 3 --rounds 4 \
  --baseline-source /tmp/next-wins-base --candidate-source . \
  --out /tmp/scan_filter_gate_100k.json
```

## Verification

- `tests/test_scan.py`, `tests/test_payload_index.py`,
  `tests/test_sql_scan_limit.py`, `tests/test_sql_plan_estimate.py`,
  `tests/test_count_delete_where.py`, and `tests/test_sql_count_plan.py`:
  190 passed.
- `tests/test_sql_filter_scan_refs.py` and `tests/test_sql_planner.py`:
  17 passed.
- New tests cover broad cross-field `$or`, broad `$and`, selective `$and`
  candidate use, zero-estimate early exit, reverse order, cursor pagination,
  `LIMIT`, `scan_view`, clone ownership, and the SQL cross-field `$or` page.
- `git diff --check` and `py_compile` passed.

## Limits

- Measurements are from one shared sandbox host. The four-round medians are
  shown; individual rounds were noisy for the slow baseline path.
- The benchmark uses synthetic data and one PostgreSQL-dialect SQL query per
  shape. It does not cover approximate indexes or all filter operators.
- This is not a full-suite run. CI covers the complete Python matrix.
- Item #5 was verified with the existing 50k key probe and needed no change.
  The residual count case remains measurably slower than an unbounded exact
  count because it intersects key bounds with the exact payload plan.
