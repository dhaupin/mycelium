# T209 - real 10M corpus ANN probe

Status: in progress (PR `perf/10m-real-corpus`).

## Question

The T207/T208 probes used synthetic Gaussian vectors. Gaussian 64D has no
cluster structure, so `e8ivf` at low probe was fast but not competitive. This
task measures the same streaming path on a real 10M corpus and chooses the
product ANN setting from a recall/latency curve.

## Corpus

- `deep-image-96-angular` from ann-benchmarks: 10M train vectors, 96D, real
  image embeddings. It is an angular corpus; vectors are normalized, so exact
  L2 ranking matches cosine ranking. This is not SIFT and will be labeled as
  such in every receipt.
- Source: `http://ann-benchmarks.com/deep-image-96-angular.hdf5` (3,848,008,288
  bytes). The SHA-256 is recorded after download.
- HDF5 keys: `train`, `test`, `neighbors`, `distances`.

## Method

- `experiments/stream_scale.py`, eight compact key-hash shards, `e8ivf`,
  `nlist=256`, `candidates=300`, warm index, 100 queries, k=10.
- Probe counts: 8, 32, 64, 128, and a flat float32 control.
- Memory guard: `--max-rss-mb 6000`; one shard worker at a time
  (`--isolate-shards`); `--resume` reuses completed shards. A failure receipt
  is written instead of letting the host OOM.
- Record build wall, warm time, snapshot bytes, RSS, recall, p50/p95/p99, and
  QPS. Do not compare a low-probe row without its recall.

## Results

Pending download and run.

## Limits

- One 4-core, 15.6 GB sandbox. Not a durable-host or production SLO claim.
- Deep-image is a real 10M corpus but not SIFT; report the metric caveat.
- The 24-hour soak remains separate.
