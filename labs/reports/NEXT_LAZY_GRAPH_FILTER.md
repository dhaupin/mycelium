# Lazy compact-graph filtered search

Date: 2026-12-22
Base: `hypha/next-wins` `8ef2fce`

## Change

A compact graph snapshot opened with `load_vectors=True` keeps vectors in
`_LazyDecodedVectors`. Filtered `nearest(keys=...)` and `nearest_batch_keys()`
called `_vector_matrix()`, which materialized every vector before ranking only
the selected keys.

- `mycelium/store/kv.py`: `_LazyDecodedVectors.rows_at(indices)` decodes only
  the requested row ids in chunks of `_CHUNK` (8,192), validates bounds and
  missing codes, preserves index order and dtype casting, and returns a
  contiguous matrix.
- `MyceliumKV._lazy_subset_matrix(ids)` builds the small candidate matrix and
  its row norms without materializing or changing `_vectors` or the full-matrix
  cache.
- `_nearest` / `_nearest_refs` and `_nearest_batch_keys` /
  `_nearest_batch_keys_refs` use the candidate matrix for lazy stores when
  `keys` is supplied. `l2.nearest_arrays` / `l2.nearest_batch_arrays` rank it
  in sorted candidate-id order, so distances and `(distance, key)` tie order
  match the eager subset path.
- Non-lazy stores, `keys=None`, unfiltered search, code search, mutations, and
  cache semantics are unchanged. Public results still own cloned payloads;
  internal reference methods still return stored references.

## Tests

New `tests/test_lazy_filtered_search.py` covers:

- lazy and eager filtered single and batch search match exactly across
  `float32` and `float64`, including ties, duplicate/missing/empty keys,
  `k` larger than the candidate set, and both public/internal methods;
- `_vectors` stays `_LazyDecodedVectors` after every filtered call;
- a missing code outside the selected rows does not fail, while a selected
  missing code raises the same `missing compact code for record N` error;
- public payload ownership is preserved for nested values;
- `rows_at` chunking and bounds checks;
- `keys=None` keeps the existing materialization behavior.

Existing tests updated: `tests/test_kv.py` and `tests/test_graph_index.py`
expect filtered search to leave vectors lazy.

Commands and results:

```bash
python3 -m pytest -q tests/test_lazy_filtered_search.py tests/test_kv.py \
  tests/test_graph_index.py tests/test_rd_p2_db_core.py tests/test_portable4.py \
  tests/test_store.py tests/test_index_persistence.py
# 55 passed, 2 skipped (faiss tests skipped: faiss not installed)

python3 -m pytest -q tests/test_snapshot_errors.py tests/test_remote_snapshot.py \
  tests/test_0_4_core_safety.py tests/test_0_4_collection.py \
  tests/test_db_contract.py tests/test_transactions.py
# 49 passed, 1 existing FitSaturationWarning
```

`compileall` and `git diff --check` passed. The native extension was not
installed in this environment (`MYCELIUM_NATIVE=auto`, fallback path), so the
native subset scan was not run directly.

## Benchmark

`experiments/lazy_graph_filtered_speed.py` builds a compact graph-like snapshot
with a fake persisted graph index (no faiss needed), then runs eager and lazy
searches in separate fresh processes. The eager child calls
`_materialize_vectors()` before filtered `nearest(keys=...)`, matching the old
path. The lazy child calls the new path. A codec wrapper counts decoded rows.
CPU time (`process_time`) is reported because the host was shared and noisy.

50,000 rows x 64D, float64, 2,500 candidate keys, k=10, 2 alternating rounds,
snapshot 4,770,773 bytes. Receipt:
`labs/data/lazy_graph_filtered_50k.json`.

| Metric | Eager materialize | Lazy candidate decode |
| --- | ---: | ---: |
| Decoded rows | 50,000 | 2,500 |
| Median CPU | 845.95 ms (rounds 626.95, 1064.95) | 15.54 ms (rounds 13.18, 17.90) |
| Median live RSS increase | 61,728 KB | 2,194 KB |
| Result digest | match | match |
| Still lazy after search | no | yes |

Median speedup: **54.44x**. Live RSS increase is about **28x lower**. Both
children reported the same result digest.

Reproduce:

```bash
python3 -m experiments.lazy_graph_filtered_speed --count 50000 --dim 64 \
  --candidates 2500 --rounds 2 --out labs/data/lazy_graph_filtered_50k.json
```

## Limits

- Measurements use a synthetic compact snapshot and a fake persisted graph
  index; this is not a real HNSW search benchmark and not a 10M run.
- The host was shared during the run, so both CPU times and the speedup range
  moved; the median and both round values are recorded.
- `keys=None` and unfiltered batch search keep the existing behavior, and
  mutations still materialize the full vector matrix.
- Memory scales with the number of candidate keys decoded; the candidate matrix
  is not cached between calls.
