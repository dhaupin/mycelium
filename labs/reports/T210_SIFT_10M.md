# T210 - true SIFT 10M probe

Status: in progress (PR `perf/sift10m`).

## Question

T209 measured a real 9.99M image-embedding corpus and found a candidate
`e8ivf` nprobe 32 point. This task repeats the probe on a true SIFT 10M subset
to test whether that point survives the standard ANN distribution.

## Corpus

- First 10,000,000 vectors of the BigANN base file, which is the SIFT
  descriptor corpus behind SIFT1M. Each `.bvecs` record is a 4-byte dimension
  word followed by 128 uint8 components.
- Queries: the first 100 records of `bigann_query.bvecs`.
- Ground truth: exact squared L2 over the 10M subset, computed in bounded
  chunks; the full BigANN 1B ground truth is not used.
- Source: `ftp://ftp.irisa.fr/local/texmex/corpus/bigann_base.bvecs.gz` and
  `bigann_query.bvecs.gz`. SHA-256 is recorded for the 10M subset file.
- This is a true SIFT 10M subset, not the full 1B BigANN set.

## Method

- Convert the subset to HDF5 `train` (10M x 128 float32) and `test` (100 x
  128 float32); no `neighbors` dataset, so `stream_scale` computes exact truth.
- Eight compact key-hash shards, `e8ivf`, `nlist=256`, `candidates=300`, warm
  index, 100 queries, k=10.
- Probe counts: 8, 16, 32, and 64; a flat float32 control on the same subset.
- Memory guard: `--max-rss-mb 6000`; one shard worker at a time
  (`--isolate-shards`); `--resume`. A budget failure writes a failure receipt.

## Results

Pending fetch, conversion, and run.

## Limits

- One 4-core, 15.6 GB sandbox; not a durable-host or production SLO claim.
- The 10M subset is the first 10M BigANN rows, not a random or clustered
  sample; state that when comparing with other SIFT10M results.
- The 24-hour soak remains separate.
