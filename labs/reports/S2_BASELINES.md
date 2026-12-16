# S2 external baselines: FAISS, pgvector, and Qdrant on SIFT1M

**Status:** first slice measured; all three engines ran
**Date:** 2026-12-12
**Code:** `0.2.0+7b32005`
**Data:** [`labs/data/s2_baselines.json`](../data/s2_baselines.json),
[`labs/data/s2_services.json`](../data/s2_services.json)
**Harness:** `python -m experiments.baselines`,
`python -m experiments.baselines_services`

> **Update 2026-12-16:** these are 0.2.0-era baselines. T121/T132/T133/T141
> later added warm-open index loading, decoded storage, the int8 candidate
> scan, and the native scan; T164 re-ran 1M SIFT1M on 0.3.0 at p50 5.60 ms and
> p99 6.65 ms. See `T164_1M_P99.md` and `docs/FINDINGS.md`.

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
| Mycelium | flat exact | 149.4 | 0.9994 | 319.82 | 328.04 | 334.06 | 3.12 | 82.5 | 4,888 |
| FAISS | flat exact | 512.0 | 0.9991 | 47.44 | 61.73 | 72.72 | 20.24 | 0.3 | 2,033 |
| FAISS | IVF-Flat, nlist 1024, nprobe 32 | 520.5 | 0.9751 | 0.58 | 0.78 | 0.90 | 1,660 | 6.8 | 2,263 |
| FAISS | IVF-PQ, m 16, nbits 8, nprobe 128 | 24.7 | 0.5639 | 1.64 | 1.90 | 2.22 | 605 | 9.3 | 2,263 |
| FAISS | IVF-PQ, m 64, nbits 8, nprobe 256 | 72.7 | 0.8748 | 8.54 | 9.45 | 10.70 | 116 | 11.0 | 908 |
| FAISS | IVF-PQ, m 128, nbits 8, nprobe 64 | 136.7 | 0.9630 | 4.48 | 5.51 | 5.99 | 219.45 | 171.5 | 1,178 |
| FAISS | HNSW, M 32, efConstruction 200, efSearch 64 | 784.1 | 0.9752 | 0.22 | 0.27 | 0.29 | 4,685 | 179.1 | 3,329 |
| pgvector | IVFFlat, lists 1024, probes 32 | 550.6 | 0.9728 | 4.53 | 6.56 | 7.26 | 214.46 | 36.2 | 1,249 |
| pgvector | HNSW, M 16, efC 200, efS 64 | 819.9 | 0.9752 | 5.39 | 6.51 | 7.17 | 192.84 | 343.6 | 2,129 |
| Qdrant | HNSW, M 16, efC 200, efS 64 | 763.4 | 0.9668 | 1.14 | 1.22 | 1.28 | 880.37 | 261.1 | 726 |
| Mycelium | E8-IVF, nprobe 8 | 149.4 | 0.9962 | 156.03 | 239.32 | 251.30 | 5.65 | 82.9 | 7,662 |

The Mycelium harness warms one query before timing, like the FAISS harness. The
cold first query is recorded in `warmup_ms`: 1.0 s for flat and 224 s for
E8-IVF. The E8-IVF cold query is a full lazy index build, not a query. Use
p50/p95/p99 and the warm QPS for the comparison; treat the cold build as a
separate startup cost.

The service rows run in local Docker containers on the same host: pgvector
1.0.0 and Qdrant 1.20.3. pgvector loads by binary COPY; `build_s` includes load
plus index build. Qdrant `build_s` includes upload plus index build, and it uses
two segments. `index_bytes` is the pgvector index relation size or the Qdrant
storage directory including its WAL. Service RSS is container memory at the end
of the run, not a process peak. Service latency includes localhost TCP/HTTP
overhead, so it is a service baseline, not an in-process kernel.

## What this means

1. **Mycelium flat is not competitive on query latency.** FAISS flat is 6.7x
   faster at the same recall and uses 2.4x less RSS. The Mycelium snapshot is
   3.4x smaller because it stores codes, not float32 vectors, but the Python
   flat scan pays for that in time.
2. **The gap is the query path, not the codec.** FAISS HNSW reaches 0.975
   recall in 0.22 ms; Qdrant reaches 0.967 in 1.14 ms; pgvector reaches 0.973-0.975
   in 4.53-5.39 ms. Mycelium E8-IVF reaches 0.996 recall but p50 156 ms in the
   Python path, with a 224 s lazy first build. Even the service baselines are
   29-137x faster than Mycelium E8-IVF. The compressed bytes are competitive;
   the candidate scan and rerank are not.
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

sudo docker run -d --name mycelium-pg --shm-size=4g \
  -e POSTGRES_PASSWORD=mycelium -e POSTGRES_DB=mycelium \
  -p 5433:5432 pgvector/pgvector:pg17
sudo docker run -d --name mycelium-qdrant -p 6333:6333 qdrant/qdrant:latest
python -m experiments.baselines_services \
  --engines pgvector qdrant --out labs/data/s2_services.json
```

`--shm-size=4g` is required for the pgvector HNSW build; the default 64 MiB
`/dev/shm` fails with `DiskFull`.

The 64-byte and 128-byte IVF-PQ runs are separate because the harness exposes
one `--ivfpq-m` value per invocation; the committed JSON merges all runs.

## Negative results and follow-ups

- IVFPQ at 16 and 64 bytes does not reach the 0.95 recall target on SIFT1M.
- Mycelium E8-IVF nprobe 8 improves p50 from 319.8 ms to 156.0 ms, but the
  224 s cold first build and 7.7 GB RSS are not production-ready. Chunked
decoded storage cut RSS from 9.9 GB to 7.7 GB in this slice. The next step at
  this slice was to warm the index at open, bound memory further, and expose a
  native candidate scan; T121/T132/T133 later did so.
- pgvector and Qdrant are now run on the same split. They are 29-137x faster
  than Mycelium E8-IVF at comparable recall. The remaining negative result is
  Mycelium's query path, not the external service setup.
- This is one host, four threads, and a warm cache. It is an S2 first slice, not
  a million-scale or SLO claim.

## Next

- S3 and S4: later done; see `docs/BENCHMARK.md` and `labs/TASKS.md`.
- S5: fault injection, fuzz, and soak; the 24-hour gate is T228 (in progress).
