# T209 - real 10M corpus ANN probe

Status: in progress (PR `perf/10m-real-corpus`).

## Question

The T207/T208 probes used synthetic Gaussian vectors. Gaussian 64D has no
cluster structure, so `e8ivf` at low probe was fast but not competitive. This
task measures the same streaming path on a real 10M corpus and chooses the
product ANN setting from a recall/latency curve.

## Corpus

- `deep-image-96-angular` from ann-benchmarks: 9,990,000 train vectors, 10,000
  test queries, 96D, real image embeddings. It is an angular corpus; vectors are normalized, so exact
  L2 ranking matches cosine ranking. This is not SIFT and will be labeled as
  such in every receipt.
- Source: `http://ann-benchmarks.com/deep-image-96-angular.hdf5` (3,848,008,288
  bytes). SHA-256:
  `a0a44dfe80c58e63860862eeea2d34e62cff958dc3aec14fd65263d1d3c751f8`.
- HDF5 keys: `train`, `test`, `neighbors`, `distances`.

## Method

- `experiments/stream_scale.py --corpus deep10m --count 9990000`, eight compact
  key-hash shards, `e8ivf`, `nlist=256`, `candidates=300`, warm index, 100
  queries, k=10.
- Probe counts: 8, 32, 64, 128, and a flat float32 control.
- Memory guard: `--max-rss-mb 6000`; one shard worker at a time
  (`--isolate-shards`); `--resume` reuses completed shards. A failure receipt
  is written instead of letting the host OOM.
- Record build wall, warm time, snapshot bytes, RSS, recall, p50/p95/p99, and
  QPS. Do not compare a low-probe row without its recall.

## Results

E8-IVF probe sweep, 9,990,000 vectors, 96D, eight compact shards, 100 queries:

| nprobe | recall@10 | p50 ms | p95 ms | p99 ms | QPS | search RSS MB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | 0.944 | 10.97 | 13.81 | 58.68 | 19.81 | 4,225.6 |
| 16 | 0.976 | 16.61 | 21.14 | 61.51 | 17.63 | 4,225.0 |
| 32 | **0.992** | **27.12** | **33.29** | **75.09** | **14.95** | 4,225.7 |
| 64 | 0.994 | 47.50 | 56.97 | 101.50 | 11.27 | 4,225.4 |
| 128 | 0.994 | 86.91 | 95.27 | 138.22 | 7.86 | 4,224.9 |
| flat (exact) | 0.995 | 227.46 | 230.59 | 251.61 | 4.06 | 2,628.5 |

Build: 710.0 s for all eight shards; warm: 308.4 s; snapshot 1,821,092,198 B
(1.82 GB); peak search RSS 4,225.7 MB under the 6,000 MB guard. `--resume`
reused all eight shards for every later probe count.

The candidate product point is **nprobe 32**: recall 0.992 at p50 27.12 ms,
p95 33.29 ms, p99 75.09 ms, 14.95 QPS on this 4-core sandbox. nprobe 64 buys
0.002 recall for 20 ms more p50. nprobe 8 is the fast point at 0.944 recall;
it is below the 0.99 lane floor and is not the default.

The p99 is higher than the p50 because the first query of each shard pays page
cache and index warm-up; the max was 3.9 s. This is a local probe, not a
production SLO.

## Flat control

The flat float32 control on the same 9.99M x 96 corpus measured recall 0.995 at
p50 227.46 ms, p95 230.59 ms, p99 251.61 ms, 4.06 QPS, 2,628.5 MB RSS, a
1,407,829,283 B snapshot, 509.7 s build, and 111.8 s warm.

Compared with flat, `e8ivf` nprobe 32 is **8.4x faster at p50** and **3.35x
faster at p99** for a 0.003 recall loss. nprobe 64 is 4.8x faster at p50 for a
0.001 loss. The IVF snapshot is 1.29x larger and search RSS is 1.61x higher
(4.23 GB versus 2.63 GB), still under the 6 GB guard.

## Reading

- The real 10M corpus behaves like a clustered ANN workload, unlike the T208
  Gaussian probe. Low-probe recall is usable and the curve has a clear knee.
- **nprobe 32 is the candidate default for this corpus**: 0.992 recall at
  27.12 ms p50 / 75.09 ms p99 on four cores. nprobe 64 is the higher-recall
  option at 47.50 ms p50 / 101.50 ms p99.
- The e8ivf p99 is still above a 20 ms service SLO. This is a single-process,
  four-core local probe; concurrency and durable-host measurements remain
  separate.
- Deep-image is a real 10M corpus, but it is **not SIFT**. The vectors are
  normalized, so exact L2 order matches cosine; every receipt says `deep10m`
  and the report keeps the caveat.

## Limits

- One 4-core, 15.6 GB sandbox. Not a durable-host or production SLO claim.
- Deep-image is a real 10M corpus but not SIFT; report the metric caveat.
- The 24-hour soak remains separate.
