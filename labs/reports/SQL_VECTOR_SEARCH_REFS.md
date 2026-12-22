# SQL vector search without boundary payload copies

Date: 2026-12-22
Base: `staging` `b3fe8f1`

## Change

SQL vector search and vector join reached public `db.search_with_budget()` and
copied every returned match payload before the executor built its own rows at
the projection edge. Non-`MyceliumDB` wrappers, including transactions, also
reached public `get()` and `scan()` because the SQL read helpers checked for an
exact `MyceliumDB` type.

- `mycelium/store/kv.py`: public `nearest()` delegates to a shared
  `_nearest(..., owned=True)` implementation. New internal `_nearest_refs()`
  uses the same subset, flat, and index paths, copies vectors as before, and
  returns stored payload references instead of clones.
- `mycelium/db.py`: public `search()` delegates to `_search(..., owned=True)`
  and public `search_with_budget()` delegates to
  `_search_with_budget(..., owned=True)`. New internal `_search_refs()` and
  `_search_with_budget_refs()` keep the same filtering, candidate accounting,
  budgets, fallback records, and explain fields while returning payload
  references. `_search_codes()` now honors the same owned/reference split.
- `mycelium/transactions.py`: new internal `_get_ref()`, `_get_many_refs()`,
  `_records_refs()`, `_scan_ref_page()`, `_search_refs()`, and
  `_search_with_budget_refs()` read the base store through its internal helpers
  when present and return staged or stored payload references. Public `get()`,
  `scan()`, `search()`, and `search_with_budget()` still return owned payload
  copies. The transaction exposes the base database `path`.
- `mycelium_ext/adapters/sql/executor.py`: `_scan_ref_page()`,
  `_get_many_refs()`, and `_get_ref()` now duck-type the internal methods and
  keep the public fallback for stores without them. New
  `_search_with_budget_refs()` serves both SQL vector search and vector join.
  The wrapper paths for `_scan_rows()`, `_collection_rows()`, key-range scan,
  fast join counts, and collection extra-key probes now use the internal
  methods when available, including transactions.
- `mycelium_ext/adapters/sql/catalog.py`: `Catalog.from_store()` uses the
  internal sample scan when available and keeps the public `db.scan()`
  fallback otherwise.
- Result ownership stays at the projection edge: `_result_value()` still
  copies nested dict/list/tuple values for normal, filtered, joined, grouped,
  distinct, and `RETURNING` results. Write paths still clone payloads, and
  vectors from internal reads are still copies.

`tests/test_sql_search_refs.py` adds 5 focused tests: internal search references
versus public copies for flat and filtered searches, codes-source references,
SQL vector search and join with public `search_with_budget()`, `search()`,
`get()`, `get_many()`, `scan()`, `nearest()`, `payload_for_key()`, and
`iter_payloads()` set to fail; a non-`MyceliumDB` wrapper using internal reads;
and transaction SQL reads and `UPDATE ... RETURNING` with public transaction and
database boundaries set to fail and staged put/delete overlays verified.

`experiments/sql_vector_search_refs_speed.py` builds a deterministic 50k x 8D
corpus with nested payload fields, times plain vector search, filtered vector
search, vector join, and transaction vector search, and compares baseline and
candidate source trees in alternating subprocesses. Every round records a
SHA-256 digest of all result columns and rows.

## Results

50,000 rows, d8, default index selection, 6 alternating rounds, best of 3
trials with 3 repeats per trial, CPU 0. Values are CPU time (`process_time`)
medians across rounds; speedup is the median of per-round baseline/candidate
ratios. All digests matched. At 50,000 rows the default `auto` index selects
`e8ivf`, so the plain and join cases return 300 approximate matches; the
filtered case returns 2,000 exact key-subset matches, and the transaction scan
returns 5,000 exact matches.

| Case | Rows | Baseline median (ms) | Candidate median (ms) | Speedup | Range |
| --- | ---: | ---: | ---: | ---: | --- |
| `vector_search_plain`: `ORDER BY emb <-> ... LIMIT 5000` | 300 | 4.2353 | 3.2048 | 1.28x | 1.02-1.50x |
| `vector_search_filtered`: same with `WHERE tenant = 't7'` | 2,000 | 29.5925 | 23.029 | 1.28x | 0.98-1.53x |
| `vector_join`: docs join tenants, `ORDER BY emb <-> ... LIMIT 5000` | 300 | 5.2851 | 4.3604 | 1.16x | 0.75-1.40x |
| `transaction_vector_search`: transaction overlay, same limit | 5,000 | 400.8381 | 162.1209 | 2.37x | 2.09-3.14x |

Receipt: `labs/data/sql_vector_search_refs_50k.json`.

Reproduce:

```bash
python3 experiments/sql_vector_search_refs_speed.py --count 50000 --dim 8 \
  --trials 3 --repeats 3 --cpu 0 --alternating-median --rounds 6 \
  --baseline-source ../vector-refs-base --candidate-source . \
  --out labs/data/sql_vector_search_refs_50k.json
```

## Verification

- `tests/test_sql*.py`, `tests/test_transactions.py`,
  `tests/test_get_many*.py`, `tests/test_scan.py`, `tests/test_ranges.py`,
  `tests/test_0_4_core_safety.py`, `tests/test_search_budget.py`, and
  `tests/test_search_calibration.py`: 1696 passed, 6 skipped.
- `scripts/check_docs.py`, `scripts/check_release.py`,
  `scripts/check_extensions.py`, `scripts/task_ids.py check`,
  `git diff --check`, and `compileall`: passed.
- `experiments/sql_conformance.py`: 15/15 shared cases passed for PostgreSQL,
  MySQL, and SQLite.

## Limits

- Measurements are one shared sandbox host. Per-round variance is visible in
  the speedup ranges; the alternating harness uses CPU time and disables GC
  during each timed trial to reduce allocator and scheduler noise.
- Plain and join cases use the default `auto` index, which is approximate at
  50,000 rows; the benchmark proves equal outputs and measures the copy savings
  on that path, not exact flat recall.
- Wrappers without internal read methods still fall back to public `get()`,
  `get_many()`, `scan()`, and `search_with_budget()`. Transactions provide the
  internal methods.
- Public `search()`, `search_with_budget()`, and `nearest()` still clone payloads
  for their callers; vectors from internal reads are still copies.
- This is not a full-suite local run; CI runs the full Python matrix.
