# T226 - graph lane, batch search, and larger IVF lists

Status: results complete; PR #120, merged at `f0099a0`.

## Question

The T216 q8 cache removed the cold first query and the memory-driven p99 tail,
but the warm p50 stayed at 35 ms. The next four levers were a graph lane, a
larger IVF list count, a batch query path, and a way to opt out of q8
persistence when bytes matter more than restart speed.

## Graph lane

`mycelium/store/graph.py` adds an optional HNSW graph index. It is backed by
`faiss-cpu` and is not imported by `import mycelium`; the base install stays
numpy/scipy only.

```bash
pip install "mycelium-db[graph]"
python -m experiments.stream_scale ... --index graph \
  --graph-m 16 --graph-ef-construction 200 --graph-ef-search 256
```

The graph is serialized into `idx_index_blob` in the snapshot. Reopening a
read-only database restores it instead of rebuilding. The exact vectors remain
in the snapshot for reads, rerank, export, and recovery, so a graph snapshot is
larger than an IVF snapshot.

### True SIFT 10M (8 compact shards, 100 queries)

| lane | recall@10 | p50 | p95 | p99 | max | QPS | RSS | index bytes | build wall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| e8ivf nlist 256, nprobe 40, q8 | 0.990 | 35.35 ms | 43.20 ms | 45.27 ms | 46.77 ms | 27.76 | 3.39 GB | 2.84 GB | 573 s |
| e8ivf nlist 1024, nprobe 80, q8 | 0.990 | 24.62 ms | 32.87 ms | 34.52 ms | 34.99 ms | 39.14 | 3.38 GB | 2.90 GB | 626 s |
| graph M16 efC200 efS256 | **0.998** | **5.37 ms** | 6.63 ms | 7.74 ms | 10.55 ms | 187.17 | 4.01 GB | 4.11 GB | 2,446 s |
| graph, batch queries | **0.998** | **2.01 ms** | 2.01 ms | 2.01 ms | 2.01 ms | **498.52** | 4.02 GB | 4.11 GB | 0 s (resume) |

Batch percentiles are amortized: the harness measures the whole per-shard batch
and divides by the query count, so every query gets the same per-query value.
The non-batch run is the percentile reference.

Graph is **6.6x faster at p50** than the q8 IVF lane and has better recall. It
costs **45% more index bytes**, **18% more search RSS**, and about **4.3x the
build wall**. The batch path is another **2.7x** on p50 and **2.7x** on QPS.

### 1M SIFT ef sweep

| efSearch | recall@10 | p50 | QPS |
| ---: | ---: | ---: | ---: |
| 128 | 0.984 | 0.37 ms | 2,722 |
| 256 | 0.998 | 0.62 ms | 1,646 |
| 512 | 1.000 | 1.10 ms | 927 |

`efSearch=256` is the useful knee for a 0.998 floor. The 10M run uses that
setting.

## Larger IVF lists

`nlist=1024, nprobe=80` is a low-risk IVF tuning point. It keeps recall at
0.990, cuts p50 from 35.35 to 24.62 ms, cuts p99 from 45.27 to 34.52 ms, and
raises QPS from 27.76 to 39.14. Index bytes rise 2.3% and build wall rises 9%.
This is a candidate for the default 10M IVF profile; the graph lane remains
the latency choice.

## Batch queries

`MyceliumKV.nearest_batch()` and `MyceliumDB.search_batch()` now share one
warmed index. The graph lane sends the batch to FAISS in one call; the IVF
lanes keep their per-query path. `experiments.stream_scale --batch-queries`
exposes it and records `latency_basis: sum_shard_batch_ms`.

## q8 opt-out

`MyceliumKV(..., persist_q8=False)` (also through `MyceliumDB`) omits `q8` and
`q8_scale` from the snapshot. The next open falls back to the legacy float32
decode. The default remains `True`. The T216 micro measurement is 282.22 MB
without q8 versus 354.93 MB with q8 per 1M shard; the opt-out restores the
smaller file at the cost of the cold decode.

## Tests

- `tests/test_graph_index.py`: graph search, batch, persistence, and option
  validation; skipped when `faiss-cpu` is absent.
- `tests/test_index_persistence.py`: q8 opt-out snapshot and reopen.
- `tests/test_stream_scale.py`: graph and batch argument plumbing.
- Full Python suite: 1,338 passed, 23 warnings. Docs link check: 242 files,
  0 missing.

## Receipts

- `labs/data/stream_sift10m_graph_ef256.json`
- `labs/data/stream_sift10m_graph_ef256_batch.json`
- `labs/data/stream_sift10m_n1024_np80.json`

All validate against `mycelium-scale-run@1`.
