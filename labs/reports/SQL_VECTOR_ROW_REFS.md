# SQL vector-search rows without point reads or unneeded vector copies

Date: 2026-12-22
Base: `staging` `c5560be`

## Change

`mycelium_ext/adapters/sql/executor.py` built every vector-search hit through
`_match_row()`:

- `_match_row()` called `_get_ref(db, match.key)`, re-reading the payload and
  copying the stored vector for each row. SQL vector search and vector join
  already receive payload references from `_search_with_budget_refs()`.
- `_match_row()` always placed the vector copy into the row, even when the
  query projected only `id`, `n`, and `s`.

Changes:

- `_match_row()` now builds the row from `match.payload`. If the vector is not
  needed, the vector column stays in the row with `None`, so row keys, rowid,
  qualified names, and missing-column filling are unchanged. Projection still
  owns nested payload values at `_result_value()`.
- `_vector_search_needs_vector()` reads the vector only when the statement
  selects `*`, projects the vector column, or mentions it in `WHERE`, `HAVING`,
  `GROUP BY`, or `DISTINCT ON`. The vector that ranks `ORDER BY v <-> ...` is
  not read back into the row.
- `_vector_join_needs_vector()` also checks join conditions and `USING` names.
- When the row does need the vector, `_get_vector_copy()` reads the internal
  reference from `MyceliumDB.store._vector_ref()` and returns a `.copy()`.
  Wrappers and transactions keep using `_get_ref()` so staged overlays still
  work.

## Measurements

50,000 rows, d8, default index selection, 4 alternating rounds, best of 3
trials with 2 repeats per trial, CPU 0, seed 20261222. Values are CPU time
(`process_time`) medians across rounds. Baseline is `c5560be`; candidate is this
branch. A separate worker subprocess runs each side with a digest of every
result column and row. All four digests match.

| Case | Rows | Baseline median (ms) | Candidate median (ms) | Speedup | Round range |
| --- | ---: | ---: | ---: | ---: | --- |
| `vector_search_plain` (`SELECT id, n, s`) | 300 | 2.8574 | 2.4691 | 1.16x | 1.00-1.26x |
| `vector_search_filtered` (`WHERE tenant = 't7'`, 2,000 rows) | 2,000 | 19.6502 | 16.2250 | 1.21x | 1.05-1.36x |
| `vector_join` (`docs JOIN tenants`) | 300 | 3.8727 | 3.6178 | 1.10x | 0.97-1.26x |
| `transaction_vector_search` (overlay) | 5,000 | 144.5085 | 137.8545 | 1.05x | 1.01-1.12x |

Reproduce:

```bash
git archive c5560be mycelium mycelium_ext | tar -x -C /tmp/w3-base
PYTHONPATH=. python3 experiments/sql_vector_search_refs_speed.py \
  --count 50000 --dim 8 --trials 3 --repeats 2 --seed 20261222 --cpu 0 \
  --alternating-median --rounds 4 \
  --baseline-source /tmp/w3-base --candidate-source . \
  --out /tmp/w3-vector-row-reads-50k.json
```

## Verification

- New `tests/test_sql_vector_row_reads.py`: blocks `_get_ref()` and proves
  plain, filtered, and joined vector-search projections still match the old
  always-read-vector outputs; verifies zero-point-read behavior; verifies
  selected vectors are owned copies; verifies unread vector columns stay in
  the row as `None` with key, payload, and SQLite rowid intact.
- Focused suite:
  `tests/test_sql_vector_row_reads.py`, `tests/test_sql_search_refs.py`,
  `tests/test_sql_read_refs.py`, `tests/test_sql_vector_join.py`,
  `tests/test_sql_planner.py`, `tests/test_sql_engine.py`, and
  `tests/test_sql_calibration.py`: 157 passed.
- `python3 -m compileall -q mycelium_ext/adapters/sql/executor.py`: passed.

## Limits

- Measurements come from one shared sandbox host. The join row had one round
  below 1x (0.97x) and the median is 1.10x.
- The vector copy is still required when the query projects the vector column
  or references it in a predicate/grouping expression; this change only skips
  it when the row does not need it.
- This does not change the transaction exact-scan cost (the transaction case
  moves only 1.05x here); the transaction search path is separate work.
- Rows still contain the full payload and qualified copies internally. The
  projection edge continues to own nested payload values; the vector copy is
  owned when selected.
