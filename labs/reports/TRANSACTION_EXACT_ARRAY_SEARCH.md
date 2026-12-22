# Transaction search over exact base arrays

Date: 2026-12-22
Base: `staging` `c5560be`

## Change

Transaction search still returns the exact squared-L2 scan and still reports
`fallback: "transaction_scan"`. It no longer builds a row page and copies every
stored vector on each query.

- `mycelium/transactions.py` reads the base store's contiguous vector matrix
  and overlays staged puts and deletes. Base payloads stay as references; public
  `get()`, `search()`, and `search_with_budget()` still return owned copies.
- Exact distances use the same formulas as before: squared L2 for `search()`
  and L2 norm for `search_with_budget()`. Threshold selection and key tie-break
  preserve the old `(distance, key)` order without sorting every candidate row.
- The staged overlay excludes a replaced or deleted base key before ranking and
  adds staged puts. Filtered candidate counts also come from the exact overlay.
- If the store has no internal vector arrays, or the query is not finite, the
  existing row-scan path remains the fallback. No payload index or approximate
  lane is used.
- `tests/test_transaction_search_fast.py` covers vector-matrix search with
  `_records_refs` disabled, staged put/delete overlays, tie order, payload
  references versus public copies, exact transaction counts, exact results on an
  `e8ivf` store, and the row-scan fallback.

## Results

`experiments/sql_vector_search_refs_speed.py`, 50,000 rows x 8D, 3 alternating
rounds, best of 2 trials, one repeat, SQL result digest checked each round. The
transaction case includes SQL projection and row construction:

| Case | Baseline median CPU | Candidate median CPU | Speedup | Digest |
| --- | ---: | ---: | ---: | --- |
| `transaction_vector_search` (5,000 rows) | 145.579 ms | 55.8769 ms | 2.61x (2.38-2.66x) | match |

The other three cases (`vector_search_plain`, `vector_search_filtered`,
`vector_join`) were unchanged and all digests matched.

A direct transaction microbenchmark on the same 50,000 x 8D corpus, 3
alternating subprocess rounds with the median of 3 CPU trials per round,
measured:

| Transaction path | Baseline | Candidate | Speedup | Digest |
| --- | ---: | ---: | ---: | --- |
| `search(k=10)` with staged put/delete | 114.88 ms | 14.42 ms | 7.97x | match |
| `search_with_budget(k=5000)` with staged put/delete | 117.35 ms | 30.12 ms | 3.90x | match |
| `search_with_budget(k=1000, where=tenant)` with staged put/delete | 94.16 ms | 31.99 ms | 2.94x | match |

The digest covers keys, exact `repr(distance)`, and payloads.

Reproduce the SQL harness:

```bash
mkdir -p /tmp/next-wins-base
git archive c5560be mycelium mycelium_ext | tar -x -C /tmp/next-wins-base
python3 experiments/sql_vector_search_refs_speed.py --count 50000 --dim 8 \
  --trials 2 --repeats 1 --alternating-median --rounds 3 \
  --baseline-source /tmp/next-wins-base --candidate-source . \
  --out /tmp/w1_speed.json
```

## Verification

- `tests/test_transaction_search_fast.py`, `tests/test_transactions.py`,
  `tests/test_0_4_core_safety.py`, `tests/test_sql_search_refs.py`,
  `tests/test_search_budget.py`, and `tests/test_sql_calibration.py`:
  46 passed.
- A parity script compared baseline and candidate results bit-for-bit across
  `float64`/`float32` vectors, compact on/off, `flat`/`e8ivf`, duplicate-vector
  ties, staged overlays, filters, `k` from 1 to more than the row count, and
  explain fields. All matched.
- `compileall` and `git diff --check` passed.

## Limits

- Filtered transaction search still evaluates the compiled predicate over base
  payloads. The payload index stays out of transaction search by contract.
- Transaction search remains exact even when the base store uses an approximate
  vector index.
- Measurements come from one shared host. The direct microbenchmark is
  supporting evidence; the SQL harness is the committed comparison path.
