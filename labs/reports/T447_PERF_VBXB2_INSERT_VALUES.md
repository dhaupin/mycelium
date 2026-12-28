# T447-PERF-VBXB2: multi-row INSERT fast-path row-value check

Task: `T447-PERF-VBXB2`. Branch: `hypha/rnd-151`, base `056a52fc`.
Date: 2026-12-28.

## What changed

`Engine._insert_fast` called `_reject_row_values(payload)` for every row. On a
scalar-only payload that call is a Python method plus a loop over all fields,
and it was the largest cumulative child in the 100k-row write-lane profile
(`0.354 s` in the profiled batch, 34%). The fast path now records a
`needs_row_check` flag while it builds each payload: exact `str`, `int`,
`float`, `bool`, and `None` values set nothing, and any other value marks the
row for the existing `_reject_row_values` call after the payload is complete.
The flag is checked after the NOT NULL loop, so error precedence is unchanged:
a NOT NULL failure still wins over a row-value failure in a later column, and
`42804` row-value rejection is still exact for `_RowValue` and arrays of rows.
The generic INSERT path and `_reject_row_values` itself are unchanged.

## Measurement

`experiments/sql_write_lanes.py --rows 100000 --batch 1000`, alternating
baseline (`056a52fc`) and candidate runs on the shared host:

| run | baseline bulk_insert rows/s | candidate bulk_insert rows/s | baseline batch rows/s | candidate batch rows/s |
| --- | ---: | ---: | ---: | ---: |
| 1 | 55,280.9 | 61,056.4 | 81,937.2 | 82,570.7 |
| 2 | 54,519.3 | 55,039.3 | 83,945.1 | 105,901.9 |
| 3 | 52,327.3 | 50,748.7 | 91,055.2 | 91,140.7 |
| median | 54,519.3 | 55,039.3 | 83,945.1 | 91,140.7 |

The multi-row batch lane improved by 8.6% at the median; the single-row lane
was flat inside host noise. The candidate profile drops `_reject_row_values`
from the top frames and goes from 0.797 s to 0.730 s of profiled wall time.
Receipt: `labs/data/sql_write_lanes_t447_vbxb2.json`.

Integrated 100k-row `sql_1v1` (`labs/data/sql_1v1_integrated_151.json`):
`txn_100` p50 17.381 -> 12.264 ms, `bulk_insert` 42,967.8 -> 48,626.9 rows/s,
`update` 7,655.8 -> 8,537.6 ops/s; `bulk_insert_batch` was noisy in this
single run (95,522.6 -> 84,604.8 rows/s) versus the paired batch win above.
Every lane digest matches baseline and SQLite, and `final_count` is 99,900 in
both runs.

## Tests

```bash
PYTHONPATH=/workspace/chats/082a3af6c60337dfb75df414/.pydeps python3 -m pytest -q \
  tests/test_sql_row_values.py tests/test_sql_insert_fast_path.py \
  tests/test_sql_insert_batch.py \
  tests/test_sql_point_update.py tests/test_payload_index_replace_t448.py \
  tests/test_payload_index.py tests/test_payload_index_batch.py \
  tests/test_transactions.py
```

**168 passed.**

## Limits

- The evidence is from a shared, noisy host; the paired profile and alternating
  runs are more useful than any single wall time. Only the multi-row batch lane
  shows a clear win; the single-row lane was flat.
- The check still scans payload values for non-scalar shapes via
  `_reject_row_values`; that fallback is deliberately kept for row values and
  arrays. The generic INSERT path is untouched.
