# T137 - share exact vectors between the store and the IVF index

## Result

The store owns one vector row per key. The IVF index previously copied the
whole exact matrix for candidate reranking, so a 1M x 128 database held two
float64 copies. The index now accepts the store's existing row list and
reranks directly from it.

Measured on the 1M x 128 SIFT1M compact `e8ivf` database:

| state | T136 RSS | T137 RSS |
| --- | ---: | ---: |
| after open | 3,691,568 KiB | 2,691,584 KiB |
| after `warm_index()` | 3,316,708 KiB | 2,316,744 KiB |
| after a search | 3,316,996 KiB | 2,317,040 KiB |

The change saves about 976 MiB of steady-state RSS. Search latency stays in the
same range because reranking 300 candidates only gathers a small result matrix.
Incremental adds append to the store row list and the index sees the new row;
the cell-order and q8 caches are invalidated as before.

## Contract

- `IVFIndex.set_vector_rows(rows)` switches the index to the store-owned row
  list and drops its own exact matrix.
- `_gather()` returns a small candidate matrix from the shared rows.
- A standalone index keeps the old chunk path.
- Loading a warm snapshot reattaches the store rows after `load_state()`.

## Evidence

- `labs/data/t137_memory.json`
- `labs/data/t137_latency.json`: 200 SIFT queries, nprobe 4/6/8; nprobe 8 is
  p50 5.24 ms, p99 8.64 ms, 173.5 QPS.
- `labs/data/t137_service.json`: HTTP search at concurrency 4; nprobe 4 is
  p99 19.78 ms at 337 QPS and recall@10 0.968, meeting the local 20 ms and
  0.95 recall targets. nprobe 6/8 give p99 24.25/28.76 ms and recall
  0.986/0.994.
- `tests/test_kv.py::test_e8ivf_shares_store_vectors_and_incremental_add`
- `tests/test_ivf_memory.py`
- full suite: `898 passed`
