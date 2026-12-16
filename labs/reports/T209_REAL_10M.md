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

Pending the flat build on the same corpus. The T207 10M Gaussian flat control
measured 0.9930 recall at p50 192.77 ms; this corpus is larger in dimension and
has a different distribution, so the flat number must be measured here rather
than copied.

## Limits

- One 4-core, 15.6 GB sandbox. Not a durable-host or production SLO claim.
- Deep-image is a real 10M corpus but not SIFT; report the metric caveat.
- The 24-hour soak remains separate.
