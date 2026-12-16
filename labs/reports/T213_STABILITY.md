# T213 - SIFT 10M stability rounds

Status: results complete; PR pending.

## Question

T211/T212 measured one query pass at each nprobe. Is the SIFT 10M steady-state
latency stable across independent runs, and how repeatable is the cold start?

## Method

- Reuse the T212 SIFT 10M build root: eight compact key-hash shards, `e8ivf`,
  `nlist=256`, `candidates=300`, native wheel.
- Three independent process runs at nprobe 40 and three at nprobe 48.
- Each run reloads all eight shards, runs the same 100 exact-L2 queries, and
  records p50/p95/p99, QPS, RSS, recall, and the cold first-query maximum.
- `--resume` reuses the built shards; no rebuild or refit between runs.
- Memory guard: `--max-rss-mb 6000`.

## Results

### nprobe 40

| run | recall@10 | p50 ms | p95 ms | p99 ms | QPS | RSS MB | max ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 0.990 | 35.85 | 44.21 | 85.66 | 13.33 | 5485.2 | 3897.4 |
| 2 | 0.990 | 36.09 | 43.99 | 86.88 | 13.29 | 5482.0 | 3905.5 |
| 3 | 0.990 | 35.69 | 43.62 | 84.07 | 13.40 | 5484.3 | 3875.1 |
| spread | 0.000 | 0.40 | 0.59 | 2.81 | 0.11 | 3.2 | 30.4 |

### nprobe 48

| run | recall@10 | p50 ms | p95 ms | p99 ms | QPS | RSS MB | max ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 0.992 | 41.69 | 51.14 | 91.57 | 12.43 | 5484.4 | 3834.6 |
| 2 | 0.992 | 41.73 | 51.22 | 91.10 | 12.32 | 5483.0 | 3944.2 |
| 3 | 0.992 | 41.87 | 51.23 | 90.85 | 12.35 | 5483.9 | 3868.4 |
| spread | 0.000 | 0.18 | 0.09 | 0.72 | 0.11 | 1.4 | 109.6 |

## Findings

- Steady-state latency is stable. At nprobe 40 the p50 spread is 0.40 ms (1.1%)
  and the p99 spread is 2.81 ms (3.3%); at nprobe 48 the p50 spread is 0.18 ms
  (0.4%) and the p99 spread is 0.72 ms (0.8%).
- Recall and RSS are flat: 0.990/0.992 and 5.48 GB in every run. The index is
  not drifting or leaking across loads.
- The p99 gap is systematic, not run-to-run noise: nprobe 40 sits near 86 ms and
  nprobe 48 near 91 ms. The next optimization target is the p99 tail, not the
  median.
- The cold first query is repeatable at 3.83-3.95 s in every independent load.
  That is a real restart penalty, not a one-off outlier, and is the next
  cold-start target.

## Limits

- Three runs per point, 100 queries per run, one 4-core / 15.6 GB sandbox.
- Each run is a fresh process and reloads the shards, so `max_ms` includes the
  cold decode/scan setup; p99 is over the timed 100-query pass.
- No multi-reader concurrency or 24-hour soak in this round.

## Reproduce

```bash
for np in 40 48; do
  for r in 1 2 3; do
    MYCELIUM_NATIVE=on python -m experiments.stream_scale \
      --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
      --count 10000000 --dim 128 --queries 100 --k 10 --shards 8 \
      --index e8ivf --nlist 256 --nprobe "$np" --candidates 300 --compact \
      --batch 10000 --exact-chunk 50000 --isolate-shards --resume \
      --warm-index --max-rss-mb 6000 --root /tmp/mycelium-sift10m-par \
      --out "labs/data/stream_sift10m_stability_np${np}_r${r}.json"
  done
done
```
