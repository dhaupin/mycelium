---
permalink: benchmark
layout: default
title: "Benchmark contract (S0)"
description: "The S0 benchmark contract every scale result must satisfy, from corpus hashes and schema validation to recall and latency."
---

# Benchmark contract (S0)

This page is the contract every scale result must satisfy. It exists so a
number cannot become a claim without its corpus, split, hardware, ground truth,
configuration, and failures attached.

The plan and tiers are in [labs/PRD_SCALE.md](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_SCALE.md). The
machine-readable files are:

- `experiments/corpora.json`: corpus manifest;
- `experiments/scale-run.schema.json`: result schema;
- `experiments/scale_contract.py`: validator.

## Run a validation

```bash
python3 experiments/scale_contract.py manifest
python3 experiments/scale_contract.py validate labs/data/scale-run-sift1m-flat.json
```

A result must validate before it appears in a report, a README, or a site page.
A failed run is a result too: record it with a `failures` entry instead of
dropping it.

## Corpus rules

Every corpus entry carries:

- a name, dimension, and vector count;
- a source and license note;
- a SHA-256 once the data is fetched, or `null` while it is not;
- the split (train/query/neighbors, seed);
- the ground-truth command;
- a status: `not-fetched`, `generated`, or `ready`.

A non-synthetic result needs a real SHA-256. A synthetic result names its
generator and seed. If a corpus cannot be redistributed, commit the hash and the
download command, not the data.

## Result rules

Every result has `schema: "mycelium-scale-run@1"` and these top-level fields:

| Field | Meaning |
| --- | --- |
| `code_version` | package version; scale receipts add a commit suffix |
| `corpus` | name, dim, count, hash/seed |
| `lane` | codec plus search profile |
| `index` | resolved index: `flat`, `ivf`, `e8ivf`, `d4`, `d4pq`, `e8pq`; optional `graph` |
| `hardware` | CPU, cores, RAM, disk |
| `runtime` | Python, native on/off, Node version |
| `metrics` | recall, QPS, percentiles, RSS, build, bytes |
| `config` | index parameters, candidate budgets, query count |
| `failures` | stage, code, and error for anything that failed |

Required metrics are `recall_at_10`, `qps`, `p50_ms`, `p95_ms`, `p99_ms`,
`rss_mb`, `build_s`, `index_bytes`, and `bytes_per_query`. A run may add more,
but it cannot omit those. Percentiles must be ordered, recall stays in `[0, 1]`,
and counts are positive.

## What a result must not do

- use self-hits as ground truth;
- tune on the query set;
- warm the cache and call it cold;
- report a best-case point instead of a fixed recall target;
- hide failed queries, memory blowups, or outliers;
- compare against an untuned baseline;
- call a synthetic run a public-corpus claim.

## Query volume

Name the window. `1M queries/day` is about 11.6 QPS; `1M/hour` is about 278
QPS. They are different architectures. A burst test is separate from an
average-rate test.

## Browser field arena (B1)

`/bench` is a separate, local field surface. It is not a scale result and must
not be used as one. It runs fixed workloads in one Web Worker on the browser
codec/index path, reports p50/p95/p99, QPS, bytes per code, heap where available,
and a coarse device class, and labels every result `field`.

The first slice covers build, batch put, search, mixed read/write,
delete/compact, and reload at 1k, 10k, 100k, and 1M rows. The default seed is
`20261212` and the default layout is 32D. Every tier is checked against a
512 MiB memory estimate; the default 1M tier estimates 355 MiB, so it runs
unless the browser refuses the allocation (`allocation_failed`). A higher
dimension or a lower budget fails closed with `memory_budget_exceeded`
instead of freezing the tab.

Results stay local. Export JSON always works. Submit is explicit: the page copies
an aggregate report and opens a normal GitHub issue form; it does not upload in
the background. Reports contain no vectors, keys, payloads, identifiers, IP
addresses, or full user agent.

The committed example is `labs/data/browser_bench_example.json`; the receipt is
`labs/reports/B1_BROWSER_BENCH.md`.

## Next

S1 is done: the 1M-vector SIFT1M flat result is in
`labs/data/scale-run-sift1m-flat.json` and `labs/reports/T72_SCALE.md`.

S2 is a first slice: `experiments/baselines.py` runs FAISS flat, IVF-Flat,
IVF-PQ, and HNSW, and `experiments/baselines_services.py` runs pgvector IVFFlat
and HNSW plus Qdrant HNSW. All use a disjoint 200-query tuning split and a
1,000-query evaluation split. The table and negative results are in
`labs/reports/S2_BASELINES.md` and `/scale`. Both harnesses warm one query;
Mycelium reports the first-query `warmup_ms` separately, and an explicit
warm-index pass as `index_warm_s`. The service rows run in local Docker
containers; service latency includes localhost TCP/HTTP overhead. S5 adds a bounded reliability slice in
`labs/reports/S5_RELIABILITY.md`; it is fault injection, fuzz, and a 60 s soak,
not the 24 h gate. T228 completed the 24-hour gate (run `49800274737`,
`complete=true`, 0 errors); receipt `labs/data/t228_soak_24h.json`. B1 field
reports are separate and never a scale claim.

## Official ops profiles

`scripts/ops/audit.py` owns the repeatable scale profiles. The 100k profile uses
the first 100,000 SIFT base vectors and recomputes exact truth; the 1M profile
uses the full SIFT1M file. Both are opt-in and neither changes the default
`mycelium init` path.

```bash
python scripts/ops/audit.py scale --profile sift100k --data-dir /data/sift.hdf5
python scripts/ops/audit.py scale --profile sift1m --data-dir /data/sift.hdf5
python scripts/ops/audit.py scale --profile synthetic100k
```

Each run writes a `mycelium-scale-run@1` receipt and a `mycelium-audit@1` host
envelope. The reference receipts are in `labs/data/audit/`: SIFT 100k
(E8-IVF compact, nprobe 8) measured 0.998492 recall@10 at p50 1.00 ms / p99
1.30 ms, and SIFT 1M measured 0.998995 at p50 5.85 ms / p99 8.15 ms on a 4-core
reference host. The `rss_mb` in these receipts is post-close with the corpus
still loaded, not steady open-DB memory. The community ladder is in
[Community audit ladder](/mycelium/audit).

## Streaming 10M runner (S3)

`experiments/stream_scale.py` is the bounded-memory path for the 10M gate. It
reads or generates the corpus in fixed blocks, builds and closes one shard at a
time, computes exact truth in chunks, and writes the same
`mycelium-scale-run@1` receipt:

```bash
MYCELIUM_NATIVE=on python -m experiments.stream_scale \
  --corpus synthetic --count 10000000 --dim 128 --queries 100 \
  --shards 8 --index flat --batch 5000 --compact \
  --max-rss-mb 6000 --isolate-shards --resume \
  --root /data/stream-10m --out labs/data/stream_10m.json
```

For the SIFT gate, name the corpus explicitly:

```bash
MYCELIUM_NATIVE=on python -m experiments.stream_scale \
  --corpus sift10m --data-dir /data/sift-10m.hdf5 \
  --count 10000000 --dim 128 --queries 100 --k 10 \
  --shards 8 --index flat --batch 5000 --compact \
  --max-rss-mb 6000 --isolate-shards --resume \
  --root /data/stream-10m-sift --out labs/data/stream_10m_sift.json
```

`--corpus sift10m` writes `corpus.name = "sift10m"` (or `sift10m-subset`
when `--count` is smaller). The preflight checks the HDF5 `train`/`test`
dimensions, the query count, and the `neighbors` shape before any shard is
built, so a 10M file cannot produce a `sift1m` receipt. Record the file SHA-256
and license in `experiments/corpora.json` when the corpus is fetched.

`--isolate-shards` builds one shard per subprocess so RSS does not accumulate;
`--resume` skips completed shards after a restart. `--max-rss-mb` writes a
failure receipt instead of letting the OOM killer end the run.
`--search-workers N` searches one group of N shards at a time; only that group
is resident. On true SIFT 1M graph M12, four workers cut p50 from 3.67 ms to
1.80 ms and raised QPS from 280.73 to 557.57 at 1.03 GB RSS. On true SIFT 10M
M12, four workers give 0.996 recall, 2.86 ms p50, 4.98 ms p99, and 345.1 QPS at
9.66 GB RSS; two workers give 3.14 ms p50 and 319.9 QPS at 5.75 GB. Sequential
10M is 4.56 ms p50 and 220.2 QPS at 3.79 GB. For search-only fanout,
`--graph-index-only --search-workers 8` skips decoded vectors and fits all
eight 10M shards in 8.76 GB: 2.48 ms p50 and 388.43 QPS, or 1.69 ms and
593.03 QPS for batch.
`get()` and `nearest(keys=...)` are unavailable in that mode. Keep
`--batch-queries` sequential; FAISS already parallelizes a query matrix. See
`labs/reports/T234_PARALLEL_FANOUT.md`.

The 10M synthetic result is 0.994 recall@10, p50 1005 ms, 4.6 GB peak RSS,
1.85 GB snapshot, and 832.7 s of shard build time
(`labs/reports/S3_10M_NATIVE.md`). T165 later repeated the build on the current
release: recall 0.9940, p50 1005.65 ms, p99 1098.04 ms, 3.97 GB peak RSS, and
845.7 s (`labs/reports/T165_STREAM_030.md`). The 20k SIFT smoke is in
`labs/reports/S3_STREAM.md`.

The true SIFT 10M probe is measured (T211/T213/T216/T226/T229), not open. T211
streamed the first 10M BigANN vectors, built eight `e8ivf` shards, and measured
0.990 recall@10 at p50 35.33 ms and 5,485 MB RSS on a 4-core, 15.6 GB host. T229
adds graph efficiency profiles on that corpus: M8 reaches 0.978 recall, M12
0.996, and M16 0.998. A durable-host repeat and the full 1B BigANN set remain
out of scope.

Host budget for the gate: 4+ cores, 16-24 GB RAM, and about 50 GB free disk for
the 1.32 GB `.bvecs` stream, 4.8 GB HDF5, 2.3 GB snapshot, and build temp. Use
the native wheel. A standard GitHub-hosted runner (4 cores, 16 GB RAM, 14 GB
SSD) is borderline for disk, so prefer a self-hosted or cloud VM with 50 GB SSD.
A development sandbox can run a bounded confirmation, but it is not a durable
host.

The current native wheel covers Linux x86_64, Linux aarch64, macOS arm64, and
Windows x86_64. Build from source (`docs/NATIVE.md`) only for older releases or
an unsupported platform. The pure-Python path is 13-16x slower on the build.
