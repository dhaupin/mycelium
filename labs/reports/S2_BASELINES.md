# S2 external baselines: FAISS on SIFT1M

**Status:** first slice measured; pgvector and Qdrant are not run yet
**Date:** 2026-12-12
**Code:** `0.2.0+7b32005`
**Data:** [`labs/data/s2_baselines.json`](../data/s2_baselines.json)
**Harness:** `python -m experiments.baselines`

## Contract

| item | value |
| --- | --- |
| corpus | SIFT1M, ann-benchmarks HDF5 |
| SHA-256 | `dd6f0a6ed6b7ebb8934680f861a33ed01ff33991eaee4fd60914d854a0ca5984` |
| base | 1,000,000 vectors, 128D |
| evaluation queries | first 1,000 test queries |
| tuning queries | test queries 1000-1199, disjoint from evaluation |
| ground truth | ann-benchmarks exact neighbors, recall@10 |
| hardware | AMD EPYC 9B14, 4 threads, 15.6 GB RAM, local NVMe |
| FAISS | 1.16.1, `faiss-cpu` |
| timing | one query at a time; FAISS warms one query before timing |

The tuning split matters. Each approximate FAISS index picks its `nprobe` or
`efSearch` on the 200 tuning queries, then is measured once on the 1,000
evaluation queries. The tuning trials are in the JSON, not just the selected
point.

## Results

| engine | index | bytes / vector | recall@10 | p50 ms | p95 ms | p99 ms | QPS | build s | RSS MB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Mycelium | flat exact | 149.4 | 0.9994 | 334.76 | 349.68 | 365.45 | 2.95* | 83.6 | 4,886 |
| FAISS | flat exact | 512.0 | 0.9991 | 47.44 | 61.73 | 72.72 | 20.24 | 0.3 | 2,033 |
| FAISS | IVF-Flat, nlist 1024, nprobe 32 | 520.5 | 0.9751 | 0.58 | 0.78 | 0.90 | 1,660 | 6.8 | 2,263 |
| FAISS | IVF-PQ, m 16, nbits 8, nprobe 128 | 24.7 | 0.5639 | 1.64 | 1.90 | 2.22 | 605 | 9.3 | 2,263 |
| FAISS | IVF-PQ, m 64, nbits 8, nprobe 256 | 72.7 | 0.8748 | 8.54 | 9.45 | 10.70 | 116 | 11.0 | 908 |
| FAISS | IVF-PQ, m 128, nbits 8, nprobe 64 | 136.7 | 0.9630 | 4.48 | 5.51 | 5.99 | 219.45 | 171.5 | 1,178 |
| FAISS | HNSW, M 32, efConstruction 200, efSearch 64 | 784.1 | 0.9752 | 0.22 | 0.27 | 0.29 | 4,685 | 179.1 | 3,329 |
| Mycelium | E8-IVF, nprobe 8 | 149.4 | 0.9962 | 151.45 | 239.47 | 259.48 | 2.49* | 82.5 | 9,851 |

`*` The Mycelium harness times the first query cold. Flat has a 2.9 s first
query, so its QPS is close to the warm value; E8-IVF has a 229 s first query
from lazy index materialization, so its QPS is not a warm-throughput number.
Use p50/p95/p99 for the latency comparison.

## What this means

1. **Mycelium flat is not competitive on query latency.** FAISS flat is 7.1x
   faster at the same recall and uses 2.4x less RSS. The Mycelium snapshot is
   3.4x smaller because it stores codes, not float32 vectors, but the Python
   flat scan pays for that in time.
2. **The gap is the query path, not the codec.** FAISS IVF-Flat and HNSW reach
   0.975 recall in 0.22-0.58 ms. Mycelium E8-IVF reaches 0.996 recall but
   p50 151 ms in the Python path, and its lazy first query is 229 s. The
   compressed bytes are competitive; the candidate scan and rerank are not.
3. **A compressed baseline at Mycelium's byte budget is strong.** FAISS IVF-PQ
   with 128 bytes/vector reaches 0.963 recall at 4.48 ms p50. Mycelium's default
   93 bytes/vector has no comparable measured query path at 1M yet.
4. **Smaller PQ codes lose recall.** At 16 bytes/vector, IVF-PQ tops out at
   0.564 recall even at 128-256 probes. At 64 bytes/vector it reaches 0.875 at
   256 probes. This is a negative result for aggressive PQ at this corpus and
   k.
5. **Do not claim competitor parity.** The current evidence says the opposite
   for the flat Python path. The next work is the native/IVF query path and
   range-readable sections, not a new codec.

## Tuning

| index | space | selected | tune recall | tune p50 ms |
| --- | --- | --- | ---: | ---: |
| IVF-Flat | nprobe 1, 2, 4, 8, 16, 32, 64, 128, 256 | nprobe 32 | 0.9775 | 0.59 |
| IVF-PQ m16 | same | nprobe 128 | 0.5595 | 1.67 |
| IVF-PQ m64 | same | nprobe 256; no point reached 0.95 | 0.8720 | 8.62 |
| IVF-PQ m128 | same | nprobe 64 | 0.9630 | 4.48 |
| HNSW | efSearch 16, 32, 64, 128, 256, 512 | efSearch 64 | 0.9845 | 0.22 |

The selection rule is the smallest p50 that reaches 0.95 tuning recall. If no
point reaches 0.95, the harness keeps the highest-recall point and records the
failure to reach the target.

## Reproduce

```bash
python -m pip install faiss-cpu h5py
curl -fL -o /workspace/data/sift-128-euclidean.hdf5 \
  http://ann-benchmarks.com/sift-128-euclidean.hdf5
sha256sum /workspace/data/sift-128-euclidean.hdf5

python -m experiments.baselines \
  --data /workspace/data/sift-128-euclidean.hdf5 \
  --eval-queries 1000 --tune-queries 200 --threads 4 \
  --indexes flat ivfflat ivfpq hnsw \
  --out labs/data/s2_baselines.json

python -m experiments.baselines \
  --data /workspace/data/sift-128-euclidean.hdf5 \
  --eval-queries 1000 --tune-queries 200 --threads 4 \
  --indexes ivfpq --ivfpq-m 64 --out /tmp/s2-ivfpq64.json
python -m experiments.baselines \
  --data /workspace/data/sift-128-euclidean.hdf5 \
  --eval-queries 1000 --tune-queries 200 --threads 4 \
  --indexes ivfpq --ivfpq-m 128 --out /tmp/s2-ivfpq128.json

python3 experiments/scale_run.py --corpus sift1m \
  --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --queries 1000 --index flat \
  --out labs/data/scale-run-sift1m-flat-1000.json
python3 experiments/scale_run.py --corpus sift1m \
  --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --queries 1000 --index e8ivf --nprobe 8 \
  --out labs/data/scale-run-sift1m-e8ivf-1000.json
```

The 64-byte and 128-byte IVF-PQ runs are separate because the harness exposes
one `--ivfpq-m` value per invocation; the committed JSON merges all runs.

## Negative results and follow-ups

- IVFPQ at 16 and 64 bytes does not reach the 0.95 recall target on SIFT1M.
- Mycelium E8-IVF nprobe 8 improves p50 from 334.8 ms to 151.5 ms, but the
  229 s cold first query and 9.9 GB RSS are not production-ready. The next slice must warm the index at open, bound
  memory, and expose a native candidate scan.
- pgvector and Qdrant remain unrun. They need a service container, a load path,
  and the same tuning split before they can enter the table.
- This is one host, four threads, and a warm cache. It is an S2 first slice, not
  a million-scale or SLO claim.

## Next

- S3: 10M-vector and 4-shard fanout, with bytes read per query.
- S4: query-service p99/QPS with concurrency and backpressure.
- S5: fault injection, fuzz, and soak before any scale claim.
