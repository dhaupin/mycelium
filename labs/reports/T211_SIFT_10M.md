# T211 - true SIFT 10M probe

Status: results complete; PR #111 merged at `6aa8044`.

## Question

T209 measured a real 9.99M image-embedding corpus and found a candidate
`e8ivf` nprobe 32 point. This task repeats the probe on a true SIFT 10M subset
to test whether that point survives the standard ANN distribution.

## Corpus

- First 10,000,000 vectors of the BigANN base file, the SIFT descriptor corpus
  behind SIFT1M. Each `.bvecs` record is a 4-byte dimension word followed by
  128 uint8 components.
- Queries: the first 100 records of `bigann_query.bvecs`.
- Ground truth: exact squared L2 over the 10M subset, computed in bounded
  chunks; the full BigANN 1B ground truth is not used.
- Source: `ftp://ftp.irisa.fr/local/texmex/corpus/bigann_base.bvecs.gz` and
  `bigann_query.bvecs.gz`.
- Streamed subset: 1,320,000,000 bytes, 10,000,000 records of 128D.
  SHA-256 `8b2ab2f6a65e5c21c067b7267059cb7a9dfa3212bdc6d0462872d1403497d3ef`.
- HDF5 conversion (`train` 10M x 128 float32, `test` 100 x 128 float32,
  `neighbors`/`distances` exact top-10): 4.8 GB, SHA-256
  `29f3d56b1f1377742b7cf5ed624e545302302853a8ccb2df03176ef21e8326ad`.
- This is a true SIFT 10M subset, not the full 1B BigANN set.

## Method

- Convert the subset to HDF5; `neighbors`/`distances` carry exact squared L2
  top-10 over the subset. Conversion wrote the train matrix in 19.9 s and
  exact truth took 19.0 s.
- Eight compact key-hash shards, `e8ivf`, `nlist=256`, `candidates=300`, warm
  index, 100 queries, k=10.
- Probe counts: 8, 16, 32, 40, 48, 56, and 64; a flat float32 control on the
  same subset.
- Memory guard: `--max-rss-mb 6000`; one shard worker at a time
  (`--isolate-shards`); `--resume`. No run hit the budget.

## Results

| nprobe | recall@10 | p50 ms | p95 ms | p99 ms | QPS | RSS MB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | 0.932 | 11.54 | 15.54 | 57.62 | 19.77 | 5481.5 |
| 16 | 0.975 | 17.62 | 23.60 | 63.96 | 17.85 | 5484.8 |
| 32 | 0.988 | 30.38 | 38.39 | 81.83 | 14.49 | 5485.1 |
| 40 | **0.990** | **35.33** | **44.20** | **85.82** | **13.43** | 5484.4 |
| 48 | **0.992** | **42.36** | **50.79** | **91.98** | **12.26** | 5481.9 |
| 56 | 0.992 | 47.49 | 57.03 | 99.48 | 11.47 | 5484.0 |
| 64 | 0.992 | 51.60 | 62.28 | 103.16 | 10.86 | 5484.2 |
| flat (exact) | 0.992 | 260.94 | 266.62 | 293.92 | 3.56 | 3390.8 |

`p99` excludes the cold first query; `max_ms` is about 3.9 s for every e8ivf
run and 2.3 s for flat. Those maxima are cold-start/page-cache outliers, not
the steady-state p99.

## Findings

- The T209 nprobe 32 point does **not** clear a 0.99 recall floor on SIFT:
  0.988 at 30.38 ms p50. It is still 8.6x faster at p50 and 3.6x faster at p99
  than flat for a 0.004 recall loss.
- nprobe 40 is the first 0.99 point: 0.990 at 35.33 ms p50, 7.4x faster than
  flat at p50 and 3.4x at p99.
- nprobe 48 matches the flat control's 0.992 recall at 42.36 ms p50, 6.2x
  faster at p50 and 3.2x at p99. nprobe 56 and 64 add no recall over 48 and
  only add latency.
- nprobe 8 and 16 are not competitive for a 0.99 lane; they are useful only as
  latency-floor evidence.
- The p99 is 82-103 ms on e8ivf versus 294 ms on flat. The p99, not p50, is
  the remaining service-target problem.

## Resources

- e8ivf: shard build sum 852.7 s, warm 370.9 s, snapshot 2,255,766,606 B
  (225.6 B/vector), search peak 5,485 MB RSS under the 6,000 MB guard.
- flat: build 644.8 s, warm 150.9 s, snapshot 1,776,048,466 B
  (177.6 B/vector), search peak 3,391 MB RSS.
- Host: 4-core AMD EPYC 9B14, 15.6 GB RAM. Disk headroom was checked before
  each build; the HDF5, subset, and build roots fit without eviction.

## Limits

- One 4-core, 15.6 GB sandbox; not a durable-host or production SLO claim.
- The 10M subset is the first 10M BigANN rows, not a random or clustered
  sample; state that when comparing with other SIFT10M results.
- One run per probe count, 100 queries; no confidence interval.
- The 24-hour soak and a multi-reader concurrency run remain separate work.

## Reproduce

```bash
# stream the first 10M SIFT vectors (1.32 GB) and fetch queries
curl -s ftp://ftp.irisa.fr/local/texmex/corpus/bigann_base.bvecs.gz \
  | gzip -dc | head -c 1320000000 > bigann_sift10m.bvecs
curl -s -o bigann_query.bvecs.gz \
  ftp://ftp.irisa.fr/local/texmex/corpus/bigann_query.bvecs.gz

# convert to HDF5 and compute exact top-10; see the report method
# run the probe sweep (reuses the eight shards)
MYCELIUM_NATIVE=on python -m experiments.stream_scale \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 10000000 --dim 128 --queries 100 --k 10 --shards 8 \
  --index e8ivf --nlist 256 --nprobe 40 --candidates 300 --compact \
  --batch 10000 --isolate-shards --resume --warm-index --max-rss-mb 6000 \
  --root /tmp/mycelium-sift10m \
  --out labs/data/stream_sift10m_e8ivf_np40.json
```
