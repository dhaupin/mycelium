# PRD - scale, benchmarking, and reliability

**Version:** 0.1 draft
**Status:** active; S0-S6 first slices are measured, S4 is complete, and the
true SIFT 10M probe has graph profiles (T229). Bounded parallel shard fanout is
measured on true SIFT 1M/10M (T234-T236), T240 adds bounded product
`ShardedSearch`, and 32-shard vector routing is rejected as the next 10M build
(T233 - Routing). T228 completed the 24-hour soak. T247 passed the local
site/operations pre-pilot; the durable-host S7 gate remains open.
**Owner:** unassigned
**Updated:** 2026-12-18
**Related:** [PRD.md](PRD.md), [PRD_RUNTIMES.md](PRD_RUNTIMES.md),
[PRD_FEATURES.md](PRD_FEATURES.md), [PRD_ENGINE.md](PRD_ENGINE.md),
[TASKS.md](TASKS.md), [../docs/FINDINGS.md](../docs/FINDINGS.md),
[../docs/PACKAGE.md](../docs/PACKAGE.md)

## Agent brief

- **Build:** a reproducible scale and reliability harness that can prove or
  falsify million-vector and million-query claims, then only the scale features
  the evidence demands.
- **Start here:** the durable-host S7 site/operations pilot. T228 completed the
  S5 24-hour soak (run `49800274737`), and T247 passed the local pre-pilot
  (100k x 128D, writer `SIGKILL`, socket-blocked interval, read-only replica,
  backup/restore). S0-S6 are measured, with S4 complete, including true SIFT
  10M and graph profiles (T229).
- **Do not:** claim million-scale, competitor parity, or an SLO before the
  harness exists; add a new index to win a benchmark; benchmark only self-hits
  or synthetic data; hide hardware, configuration, or failed runs.
- **Done when:** fixed corpora produce reproducible results at 1M and 10M
  vectors, with recall, p50/p95/p99, QPS, RSS, bytes read, build time, and
  baselines, and the reliability gates pass.
- **Blocked by:** S7 needs a durable host. T247 passed the local pre-pilot, but
  the durable-host run still needs a host firewall or loopback-only namespace,
  a 10-minute outage, and a read-only replica from an immutable snapshot. T228
  completed the S5 24-hour gate on the GitHub-hosted workflow. True SIFT 10M has
  a 4-core/15.6 GB sandbox receipt (T211/T213/T216/T226/T229); a durable-host
  repeat is still open.
- **Read next:** `PRD_RUNTIMES.md`, `PRD_FEATURES.md`, `docs/FINDINGS.md`.

## Problem

The evidence now covers more than the early 10k-40k synthetic runs and the
2k 20 Newsgroups holdout: SIFT1M has exact-truth receipts, the streaming
runner has a 10M synthetic build and a true SIFT 10M probe (T211), and the HTTP
service has p99/QPS receipts. It is still not a universal answer for 100M
vectors, every corpus, or 1M queries per hour. T228 completed the 24-hour soak
gate (run `49800274737`, 0 errors).

The missing evidence is not another benchmark number. It is a benchmark
**contract**:

- which corpus, with a hash and a fixed split;
- which ground truth, with exact brute force and a disjoint query set;
- which hardware, OS, runtime, and build;
- which baselines, versions, and tuning budgets;
- which metrics, including tail latency and memory;
- which failures are recorded instead of dropped.

Without that contract, a faster number is just a story.

## What "millions of queries" means

Query volume is not one number. The architecture changes by rate:

| Rate | Average QPS | What it implies |
| --- | ---: | --- |
| 1M queries/day | 11.6 | one process and a cache can be enough |
| 1M queries/hour | 278 | connection pooling, admission control, p99 matters |
| 1M queries/minute | 16,667 | multiple workers, shard fanout, backpressure |
| 1M queries/10s | 100,000 | a distributed query tier; not a local file DB |

The first target is **1M queries/day at a stated p99**, then **1M/hour**. A
burst rate is a separate test. Do not say "millions of queries" without naming
the window.

## Goals

1. A benchmark harness with fixed corpora, splits, hardware records, and raw
   JSONL output.
2. A 1M-vector result with recall, tail latency, QPS, memory, and index size.
3. External baselines on the same corpora, with fair tuning and published
   configuration.
4. A 10M-vector result and a shard/fanout result.
5. A query-service contract: recall target, latency budget, bytes budget,
   concurrency, and error behavior.
6. Reliability gates: fault injection, fuzzing, soak, upgrade, and recovery.
7. A cost model: bytes per query, RSS per million vectors, build cost, and cost
   per million queries.
8. CI regression gates for the metrics that matter.

## Non-goals

- A million-scale promise before the harness produces the evidence.
- An HNSW clone in the base install; the optional graph lane wraps faiss behind
  the `mycelium-db[graph]` extra, and other search policies need a measured
  gap.
- Multi-writer consensus, cross-shard transactions, or a distributed database.
- GPU/SIMD work before the CPU baseline and memory profile are understood.
- Benchmark gaming: self-hit recall, synthetic-only corpora, per-query cache
  warming presented as cold performance, or an unfair baseline configuration.
- Hiding failed runs, outliers, or memory blowups.
- A second storage engine for scale.

## Scope

| Slice | Scope | Depends on |
| --- | --- | --- |
| S0 | benchmark contract, corpus manifest, result schema | none |
| S1 | 1M-vector harness on one corpus | S0 |
| S2 | external baselines on the same corpus | S1 |
| S3 | 10M-vector and shard/fanout run | S1, range-readable plan |
| S4 | query-service SLO and concurrency test | S2/S3, server mode |
| S5 | reliability gates and fault-injection matrix | S1 |
| S6 | cost model and CI regression gates | S2/S4 |
| S7 | site/operations runtime pilot | S3/S4/S5, PRD_RUNTIMES |

## Design

### Scale tiers

| Tier | Vectors | Query target | Purpose |
| --- | ---: | --- | --- |
| S | 100k | 1M/day | developer laptop, single process |
| M | 1M | 1M/day | first serious single-node target |
| L | 10M | 1M/hour | sharded or multi-process target |
| XL | 100M | design only | capacity and cost model, not a release claim |

Each tier records vectors, dimension, bytes per vector, index bytes, payload
bytes, RSS, build time, ingest rate, compaction time, cold start, and recovery
time. A tier is not "supported" until the report exists.

### Corpora

Start with one public corpus and one real-embedding corpus. Do not run every
corpus at once.

| Corpus | Dim | Role |
| --- | ---: | --- |
| SIFT1M | 128 | standard ANN baseline; external comparability |
| GIST1M | 960 | high-dimensional stress; memory and build cost |
| Deep1B subset | 96 | scale-up path without downloading 1B |
| MS MARCO or OpenAI embeddings | 768/1536 | real text embeddings, realistic payloads |
| 20 Newsgroups LSA | 64 | existing holdout continuity |
| sklearn digits | 64 | second-corpus continuity |
| synthetic adversarial | 64-960 | duplicates, outliers, clusters, zeros |

Every corpus entry carries a source URL, license note, SHA-256, split seed, query
count, and ground-truth command. If a corpus cannot be redistributed, commit the
hash and the download command, not the data.

### Metrics

Report at least:

- recall@10 and recall@100 against exact brute force;
- QPS at a fixed recall target, not a single best-case point;
- p50, p95, p99, and max latency;
- cold-start latency and warm-query latency separately;
- RSS after load and after a mixed workload;
- index bytes, payload bytes, and bytes read per query;
- build/encode time, ingest rate, compaction time, and delete/update cost;
- recovery time and data-loss boundary after a crash;
- concurrency level, error rate, and backpressure behavior.

A single scalar score is not acceptable. Publish the Pareto set.

### Baselines

Baselines are optional test extras, not package dependencies. Record the exact
version and configuration.

- FAISS: flat, IVF-PQ, HNSW.
- pgvector: HNSW and IVFFlat.
- Qdrant: HNSW.
- LanceDB or Milvus: one additional system, chosen by the first result.
- Exact brute force: the recall oracle and the latency floor.

Tune each baseline within a declared budget. Publish the tuning space and the
selected parameters. An untuned baseline is a misleading baseline.

### Result contract

Each run emits JSONL plus a Markdown report:

```json
{
  "schema": "mycelium-scale-run@1",
  "code_version": "<package-version>+<sha>",
  "corpus": {"name": "sift1m", "sha256": "...", "dim": 128, "count": 1000000},
  "lane": "e8.v1.d64.b8.q6.r5",
  "index": "ivf",
  "hardware": {"cpu": "...", "cores": 8, "ram_gb": 32, "disk": "nvme"},
  "runtime": {"python": "3.12", "native": true, "node": null},
  "metrics": {"recall_at_10": 0.0, "qps": 0.0, "p50_ms": 0.0, "p99_ms": 0.0, "rss_mb": 0.0},
  "config": {"nprobe": 8, "candidates": 300},
  "failures": []
}
```

Raw results are committed when small. Large artifacts live outside the repo with
a checksum and a reproduce command.

### Query service contract

The service contract extends the query-budget API in
[PRD_FEATURES.md](PRD_FEATURES.md):

```text
search(query, k=10, recall_target=0.95, latency_budget_ms=50, bytes_budget=...)
```

The planner chooses the lane, index, probe count, candidate budget, rerank mode,
and shards. The response includes `explain`: lane, index, candidates, shards,
bytes read, estimated recall, and measured latency.

Initial targets, to be validated rather than promised:

| Mode | p99 target | Recall target | Notes |
| --- | ---: | ---: | --- |
| Local 1M | 20 ms | 0.95 | one process, warm cache |
| Server 1M | 50 ms | 0.95 | one writer, multiple readers |
| Server 10M | 100 ms | 0.95 | sharded fanout, cache |
| 1M/hour | 50 ms | 0.95 | 278 QPS average, burst tested |

If a budget cannot be met, the planner must say so and return the best measured
plan with its actual recall and latency. Do not invent a guarantee.

### Scale architecture

Shipped scale features: range-readable `MYCS4` snapshots, vector-aware sharding,
read replicas over immutable snapshots, query budgets/explain, admission control
with a fail-closed `503` path, the persisted int8 scan cache, batch search,
bounded parallel shard search (`search_workers`), read-only graph index-only
handles (`load_vectors=False`), the optional HNSW graph lane behind
`mycelium-db[graph]`, and larger IVF profiles. Open scale features: mmap/zero-copy
reads, persisted IVF list locality, and broader backpressure hardening.

The graph lane is an optional extra for latency; keep IVF/flat as the base path
and add graph only behind the measured gap and optional dependency. Do not add
multi-writer consensus to solve a read-scale problem.

### Reliability gates

Scale without stability is a liability. These gates run before a scale claim:

- crash at every WAL, snapshot, export, compaction, and manifest boundary;
- disk-full, read-only mount, torn write, truncated file, corrupt section,
  wrong dimension, and wrong code width;
- concurrent readers with a writer; stale lock; close during operation;
- fuzz snapshot, manifest, delta, filter, and lane-spec parsers, including
  search identity and visibility fields;
- 24-hour mixed soak: put, update, delete, search, compact, backup, restore;
- upgrade and rollback across the previous format generation;
- recovery time and acknowledged-write loss recorded for each failure.

Pass condition: no silent corruption, no loss of acknowledged writes, typed
errors, and bounded recovery. A failed gate is published, not hidden.

## Work breakdown

| ID | Task | Status | Evidence |
| --- | --- | --- | --- |
| S0 | Benchmark contract, corpus manifest, result schema | done | `docs/BENCHMARK.md`; `experiments/corpora.json`; `experiments/scale-run.schema.json`; validator `experiments/scale_contract.py`; tests `tests/test_scale_contract.py` |
| S1 | 1M-vector harness on SIFT1M | done | JSONL + report + reproduce command |
| S2 | External baselines with fair tuning | done | FAISS/pgvector/Qdrant table |
| S3 | 10M-vector and 4-shard fanout | done for true SIFT 10M; durable-host repeat open | report + bytes/query |
| S4 | Query-service SLO and concurrency test | done | p99/QPS/error report |
| S5 | Fault injection, fuzz, and 24h soak | done | reliability report; chained workflow `.github/workflows/soak.yml`; 60 s smoke passed; T228 completed the 24-hour run `49800274737` (86,400.048 s, 4,182,770 cycles, 403,635,305 operations, 0 errors); receipt `../labs/data/t228_soak_24h.json` |
| S6 | Cost model and CI regression gates | done | cost table + CI job |
| S7 | Site/operations runtime pilot | local pre-pilot done (T247); durable-host gate open | `../labs/reports/T247_SITE_PREPILOT.md`; receipt `../labs/data/site_pilot_pre_t247.json`; `../docs/SITE.md` |
| B1 | Browser benchmark arena (field data) | shipped | example report; never a scale claim |

### S2 first slice (2026-12-12)

FAISS 1.16.1, pgvector 1.0.0, and Qdrant 1.20.3 are measured on SIFT1M with
1,000 evaluation queries and 200 disjoint tuning queries. FAISS flat, IVF-Flat,
IVF-PQ at 16/64/128 bytes, and HNSW; pgvector IVFFlat and HNSW; Qdrant HNSW are
in `../labs/reports/S2_BASELINES.md` and `../labs/data/s2_baselines.json`.

The result is a negative one for the current Python flat path: FAISS flat is
6.7x faster at the same recall. Mycelium's snapshot is 3.4x smaller. E8-IVF
reaches 0.9962 recall but p50 156 ms, a 224 s cold first build, and 7.7 GB RSS.
Chunked decoded storage cut that RSS from 9.9 GB. Qdrant reaches 0.967 recall
at 1.14 ms p50; pgvector reaches 0.973-0.975 at 4.53-5.39 ms. Even the service
baselines are 29-137x faster than Mycelium E8-IVF. The query path, not the
codec, is the next target.

T123 (2026-12-12) moved that target: native `float32` full/subset scans plus
AVX2/FMA and per-cell scans cut 1M SIFT E8-IVF p50 to 13.48 ms at 0.99849
recall and 65.7 QPS. Against the S2 numbers that is about 11.8x slower than
Qdrant (1.14 ms) and 2.5-3x slower than pgvector (4.53-5.39 ms). The local p50
20 ms target is met.

T132 (2026-12-12) adds a per-dimension int8 candidate view and releases the
GIL during native scans. The 1M SIFT E8-IVF store run is now recall 0.99849,
p50 4.91 ms, p99 7.81 ms, 182.2 QPS, and 9,734 MB peak RSS. The local p99
20 ms gate closes at the measured service settings: HTTP concurrency 1/4/8 at
nprobe 8/2/1 gives p99 9.79/14.85/17.83 ms and QPS 151/516/393 with zero
errors. Default nprobe 8 at concurrency 4 is still p99 27.35 ms, so the
service setting is explicit and lower nprobe must stay above the recall floor.
Report: `../labs/reports/T132_QUERY_FAST_PATH.md`.

T137 (2026-12-12) re-ran the service after the IVF memory work. On the same
1M SIFT1M `e8ivf` store, HTTP concurrency 4 at the default nprobe 4 gives p99
19.78 ms, 337 QPS, zero errors, and recall@10 0.968, so the default setting
meets both the local 20 ms p99 and 0.95 recall targets. nprobe 6/8 at the same
concurrency give p99 24.25/28.76 ms and recall 0.986/0.994; the higher-recall
settings trade latency. Receipt: `../labs/data/t137_service.json`.

T166 (2026-12-14) closes the local 1M service p99 target on the same native
path. The read-only HTTP service now sets one native Rayon worker per
request (`serve-http --native-threads 1`) and can override `nprobe` and
`candidates` at startup. On 1M SIFT E8-IVF at concurrency 4: default four
threads gave recall 0.9695, p99 17.39 ms, 340 QPS; one thread gave p99 14.15 ms,
401 QPS; `nlist=244`, `nprobe=12`, `candidates=150` gave recall 0.9695, p99
13.42 ms, 504 QPS. A finer auto profile (`nlist=244`, `nprobe=23`) raised recall
to 0.9890 at p99 15.04 ms. Build time and peak RSS were unchanged within noise;
the snapshot grew about 1%. Receipts: `../labs/data/t166_*.json`; report:
`../labs/reports/T166_SERVICE_THREADS.md`.

T164 (2026-12-14) re-ran the direct 1M path on the current release under an
8 GiB cap:
recall@10 0.998995, p50 5.60 ms, p95 6.40 ms, p99 6.65 ms, 177.4 QPS, and
4,815.7 MB peak RSS. The direct p99 gate is met with margin. The nprobe 8
service path at concurrency 4 is still p99 24.92 ms; the measured service
setting remains T137's nprobe 4. Receipt: `../labs/data/t164_1m_p99.json`;
report: `../labs/reports/T164_1M_P99.md`.

T138 (2026-12-12) makes the measured profile the default for new stores:
`index="auto"` stays exact below 50,000 vectors, then selects `e8ivf` for
8-aligned dimensions or `ivf` for 4-aligned dimensions. The resolved index is
recorded in the snapshot; existing stores keep their index. The 1M SIFT auto
profile gives 0.971 recall@10 at 3.38 ms p50 / 5.96 ms p99 direct, 19.47 ms
p99 over HTTP at concurrency 4, 329 QPS, and 2.26 GiB steady RSS. Build time is
54.9 s after batched E8 encoding; build peak RSS is still 7.8 GiB and is the
next memory target. Receipt: `../labs/data/t138_auto_profile.json`.

### S4 first slice (2026-12-12)

`experiments/query_slo.py` measures the real JSON HTTP search endpoint on a
read-only 1M SIFT1M collection, `e8ivf`, nprobe 8. The first S4b slice gave
p99 21.15/98.13/193.48 ms and QPS 69.02/68.93/67.78 at concurrency 1/4/8.
All runs had zero errors but failed the local 20 ms p99 target. T132 closes
that gate: an int8 candidate scan reads 4x fewer bytes, exact float32 rerank
keeps recall, and native scans release the GIL. At nprobe 8/2/1, concurrency
1/4/8 now gives p99 9.79/14.85/17.83 ms and QPS 151/516/393 with zero errors.
The nprobe 8 control at concurrency 4 is p99 27.35 ms, so the lower probe
counts are an explicit service setting. Local 1,000-query recall is 1.0000 at
nprobe 2 and 0.9993 at nprobe 1.
A separate 100k exact slice adds `max_concurrent` admission control and a
fail-closed `503`/`Retry-After` path; it holds ~46 QPS with no errors under the
cap. `HttpReplicaCluster` / `serve-http --workers N` add read-only process
replicas over one flushed snapshot; `--request-timeout` bounds socket reads and
`/v1/metrics` exposes connection, admission, error, and duration counters.
A 100k local replica slice reaches 402 QPS at four workers/concurrency 8 versus
102 QPS for one read-only server, zero errors. Reports:
`../labs/reports/S4_QUERY_SLO.md`, `../labs/reports/S4_SERVICE_SLO.md`,
`../labs/reports/S4_REPLICAS.md`; receipts: `../labs/data/s4_query_slo.json`,
`../labs/data/s4_service_slo.json`, `../labs/data/s4_replicas.json`.
`HttpReplicaCluster` now preloads and warms one read-only snapshot in the parent
before forking, so workers share arrays copy-on-write. Four 100k x 64D workers
use 286.4 MB total PSS versus 916.6 MB with per-worker loads (68.8% saved);
`--no-preload` keeps the old path. Receipt:
`../labs/data/s4_replica_memory.json`.

### S3 first slice (2026-12-12)

A 200,000-vector SIFT1M subset with four key-hash shards, `e8ivf`, and
`nprobe=8` reaches recall@10 1.0000 at p50 17.3 ms, p99 20.1 ms, 58.9 QPS, and
2.12 GB RSS. Build is 227 s; export is 44 s; the first query warms the shard
indexes in 44 s. The receipt is `../labs/data/s3_shards.json`.

The bytes result is negative: key-hash fanout contacts every shard, and `MYCS3`
packs keys and payloads into the manifest, so bytes read per query equals the
full snapshot (36.9 MB). A lower floor needs vector-aware routing and a `MYCS4`
shard export. The 10M SIFT claim needed a streaming corpus loader, vector-aware
routing, and a durable host; later slices add the loader and routing. Report:
`../labs/reports/S3_SHARDS.md`.

### S3 streaming loader and MYCS4 fanout (2026-12-12)

`experiments/stream_scale.py` builds one shard at a time from fixed blocks and
computes exact truth in chunks. A 20k SIFT subset with four shards, `e8ivf`,
`nprobe=8`, compact and warm reaches recall 0.9970 at p50 1.75 ms, 568.4 QPS,
and 127.1 MB RSS. It is a bounded smoke, not the 10M result. Receipt:
`../labs/data/stream_scale_smoke.json`.

`VectorShardedDB.export_portable(format="mycs4")` and the Python and Node
`VectorShardedRemote` readers add vector routing and range reads. On 2,000 x 64D with
four shards, `nprobe` 1/2/4 reads 18.1/36.1/71.9% of snapshot bytes at recall
0.396/0.672/0.996. Receipt: `../labs/data/vector_fanout_receipt.json`; report:
`../labs/reports/S3_STREAM.md`. At that point the 10M gate still needed a
durable host and the native wheel; S3c records the native build. The streaming
path bounds memory but does not make the pure-Python build fast.

### S3c 10M native build (2026-12-12)

The published native wheel makes a 10M synthetic build practical on the
4-core runtime: 8 isolated shards, `flat`, compact, 0.994
recall@10, p50 1005 ms, 4.6 GB peak RSS, 1.85 GB snapshot, and 832.7 s of shard
build time. A matched 20k run is 22.7 s pure versus 1.4 s native. The true
SIFT 10M probe is done (T211); T228 completed the 24-hour soak. This synthetic
build is not a SIFT frontier claim.
The current native wheel covers Linux x86_64, Linux aarch64, macOS arm64, and
Windows x86_64. The 10M SIFT gate no longer needs a source build on Arm; if a
host has no wheel, build it from source (`../docs/NATIVE.md`) so it does not use
the pure-Python path. Report: `../labs/reports/S3_10M_NATIVE.md`; receipt:
`../labs/data/stream_10m.json`.

T165 (2026-12-14) repeated the streaming path on the current release. The 100k
SIFT subset with 4 key-hash shards, `e8ivf`, and nprobe 8 gives recall@10 0.9950, p50 2.39
ms, p99 3.92 ms, 356.5 QPS, and 318.3 MB peak RSS. The 10M synthetic run with
8 key-hash shards and `flat` gives recall@10 0.9940, p50 1005.65 ms, p99
1098.04 ms, 0.92 QPS, 3,971.9 MB peak RSS, and 845.729 s build with no
failures. The 10M run used `--isolate-shards`, `--max-rss-mb 6000`, `--resume`,
and an 8 GB process-tree guard. The true SIFT 10M probe is done (T211); T228
completed the 24-hour soak. Report: `../labs/reports/T165_STREAM_030.md`; receipts:
`../labs/data/stream_100k_030.json`, `../labs/data/stream_10m_030.json`.

### S3d true SIFT 10M probe (T211/T213/T216/T226/T229)

T211 fetched the first 10M BigANN SIFT vectors (1.32 GB streamed, HDF5 4.8 GB),
computed exact squared-L2 top-10 over the subset, and built eight compact
`e8ivf` shards with `nlist=256`. On 100 queries, `nprobe=40` reached 0.990
recall@10 at p50 35.33 ms, p99 85.82 ms, 13.43 QPS, and 5,485 MB RSS; the flat
control reached 0.992 at p50 260.94 ms. `nprobe=48` matched flat recall at
0.992 and 42.36 ms p50. T213 repeated the run three times and kept
0.990/0.992 at nprobe 40/48. T216 persisted the int8 scan matrix and cut p99 to
45.27 ms with 3.39 GB RSS. T226 added the optional graph lane: M16/efS256
reached 0.998 at p50 5.37 ms, p99 7.74 ms, and 187.17 QPS; `e8ivf` nlist 1024
at nprobe 80 kept 0.990 at 24.62 ms p50. T229 measures graph efficiency
profiles: M8 efC128 efS256 reached 0.978 at p50 3.63 ms, p99 5.01 ms, 276 QPS,
3.69 GB RSS, and a 1,534 s build; M12 efC160 efS256 reached 0.996 at p50
4.53 ms, p99 6.24 ms, 223 QPS, 3.89 GB RSS, and a 1,969 s build. M16 remains
the highest-recall point at 0.998 and 5.37 ms p50.

Host: 4-core AMD EPYC 9B14, 15.6 GB RAM. This is a bounded sandbox probe, not a
durable-host SLO, a full 1B BigANN result, or a competitor-parity claim. The
corpus and receipts are in `../experiments/corpora.json`; reports are
`../labs/reports/T211_SIFT_10M.md` and
`../labs/reports/T229_GRAPH_PROFILES.md`; the durable-host repeat remains open.

### S3e shard routing and product fanout (T233/T234/T235/T236/T240)

T233 - Routing measured 32-shard vector routing on true SIFT 1M. `nlist=256` per
31k-vector shard caps recall at 0.830 even with every shard probed; `nlist=32`
with route 16 and `index_nprobe=16` reaches 0.993 at 19.73 ms p50, versus 1.000
at 3.67 ms sequential for the graph control. It is rejected as the next 10M
build; `search_vector_shards()` and `VectorShardedDB.search()` keep routing
`nprobe` and per-shard `index_nprobe` separate.

T234 added `experiments.stream_scale --search-workers N`, which keeps one
group of N shards resident at a time. On true SIFT 1M with 8 compact graph
shards (`M=12`, `efC160`, `efS256`), four workers cut p50 from 3.67 ms to
1.80 ms and raise throughput from 280.73 to 557.57 QPS at 1.03 GB RSS. On true
SIFT 10M, four workers give 0.996 recall at 2.86 ms p50 and 345.1 QPS at
9.66 GB RSS. `--graph-index-only` uses `MyceliumKV.load(..., load_vectors=False)`
so all eight 10M shards fit in 8.76 GB: 2.48 ms p50 and 388.43 QPS for single
queries, or 1.69 ms and 593.03 QPS batch. That load is search-only; `get()` and
`nearest(keys=...)` raise, and a non-empty WAL is refused.

T235 ships `search_workers` and read-only `load_vectors=False` on
`ShardedDB` and `VectorShardedDB`. T236 measures the product `ShardedDB` path:
true SIFT 1M at 1.000 recall goes from 3.70 ms p50 / 279 QPS with one worker
to 2.13 ms p50 / 477 QPS with four workers at 1.87 GB RSS, or 0.95 GB and
2.14 ms / 474 QPS with the index-only handle. True SIFT 10M index-only gives
0.996 recall at 4.99 ms / 205 QPS with one worker and 2.68 ms / 375 QPS with
four workers at 8.76 GB RSS. `ShardedDB` still loads every shard at open, and
the full-vector 10M product handle did not fit the 15 GB test host. T240 adds
the read-only `ShardedSearch` handle for that case: on true SIFT 10M it keeps
`resident_shards` decoded at once, reaches 2.17 ms p50 / 446 QPS at 9.79 GB
with four resident shards, and fits index-only at 5.20 GB with 448 QPS.
Reports: `../labs/reports/T233_VECTOR_SHARD_ROUTING.md`,
`../labs/reports/T234_PARALLEL_FANOUT.md`,
`../labs/reports/T236_PRODUCT_FANOUT.md`,
`../labs/reports/T240_BOUNDED_PRODUCT.md`.

### S5 first slice (2026-12-12)

The soak runner now samples RSS, emits per-window latency summaries, and stops
at `--max-rss-mb`. It also checkpoints and resumes (`--soak-dir`, `--resume`),
stops a CI segment cleanly (`--segment-seconds`), and bounds its key space
(`--retain-cycles`). The bounded sandbox windows are evidence for the tooling,
not for a 24-hour run; the 24-hour gate needs a server or laptop that stays up.
The chained workflow `.github/workflows/soak.yml` is the runnable GitHub-hosted
path: five explicit jobs, `--segment-seconds 19800`, artifact handoff, and a
final completeness check. It is manual, not a pull-request check. A 60-second
smoke run passed all five jobs and resumed a completed state; receipt
`../labs/data/t227_soak_smoke.json`, report
`../labs/reports/T227_SOAK_WORKFLOW.md`. T228 completed the real 24-hour run
(`49800274737`): `complete=true`, 86,400.048 s cumulative, 4,182,770 cycles,
403,635,305 operations, 0 errors, `verify_ok` true, p50 8.721 ms, p99 71.989 ms,
and 242.6 MB peak RSS. Receipt `../labs/data/t228_soak_24h.json`; report
`../labs/reports/T228_SOAK_24H.md`. The
16-D soak is tens of MB, so the workflow default is a 512 MB abort threshold;
the 16-24 GB host note is for the 10M SIFT gate. Runbook: `../docs/SOAK.md`.
The MYCS4 fuzz corpus rejects 200/200 mutations after reserved header bytes
became a validated zero field.

## Field evidence is not the benchmark

A browser benchmark page (B1) can collect opt-in reports from real devices. That
is useful for optimization leads and stability bugs, but it is not a controlled
benchmark.

- Label every browser report `field`, with browser, OS, device class, workload,
  row count, and engine version.
- Do not collect raw vectors, keys, payloads, user identifiers, IP addresses, or
  a full user agent.
- Never use field reports to claim million-scale, competitor parity, or an SLO.
- S1/S2 controlled runs remain the canonical evidence.
- A field report that shows a crash or memory cliff is a bug report, not a
  benchmark result.

## Acceptance evidence

- `python -m experiments.scale_run --corpus synthetic --count 100000 --dim 64 --queries 100 --out /tmp/scale-run.json` emits the schema above, and `python3 experiments/scale_contract.py validate /tmp/scale-run.json` validates it.
- A committed report shows 1M vectors with recall, p50/p95/p99, QPS, RSS, bytes
  per vector, build time, and a baseline table.
- A 10M report shows shard count, shards contacted, bytes read, and merge
  correctness.
- A reliability report shows the fault matrix and the acknowledged-write
  boundary.
- A CI job fails on a regression beyond the declared budget.
- No claim appears in README, the site, or a release note without the report
  path.

## Risks

| Risk | Mitigation |
| --- | --- |
| Benchmark overfits one corpus | fixed holdout, second corpus, adversarial set |
| Baseline is untuned or unfair | publish tuning space and selected config |
| Hardware variance hides regressions | record hardware; use a fixed CI runner for gates |
| Build time is hidden by query benchmarks | report build, ingest, compaction separately |
| Memory blows up at 10M | RSS budget, mmap, sectioned reads, shard sizing |
| Shard fanout erases gains | bounded parallel fanout, index-only handles, bytes/query accounting |
| Reliability work is postponed | S5 gates block the scale claim |
| "Millions of queries" is ambiguous | always name the window and QPS |
| Site runtime scope swallows the roadmap | keep it a runtime profile in PRD_RUNTIMES |

## Open questions

1. ~~Is SIFT1M the first external corpus, or a real text-embedding corpus?~~
   Resolved: SIFT1M is the first external corpus; real LSA and digits remain
   secondary corpora.
2. What hardware budget defines the reference runner?
3. Which baseline set is mandatory for the first public table?
4. Is the first SLO 1M/day or 1M/hour?
5. Do we target one core, or publish both one-core and multi-core results?
6. What is the maximum acceptable RSS per 1M 64D vectors?
7. ~~Does 10M require vector-aware sharding, or is key-hash enough for reads?~~
   Resolved for the current build: key-hash sharding with the optional graph
   lane and bounded parallel fanout (T234/T236) is the measured 10M path; T233
   rejected 32-shard vector routing as the next 10M build. Vector routing
   remains an explicit layout for byte-bounded or partition-local workloads.
8. Which failure-injection cases are release-blocking?
9. When does a site/operations pilot start relative to S3/S4?
10. What regression budget is tight enough to catch drift but loose enough for
    CI noise?

## Handoff

- S0-S6 are measured, with S4 complete and the S5 24-hour soak complete
  (T228, run `49800274737`); the open work is the S7 site/operations pilot. Do not add a new
  index or runtime without a measured gap.
- Keep `PRD_RUNTIMES.md` for runtime shapes and `PRD_SCALE.md` for the
  performance and reliability contract.
- Publish failed runs and negative results. They are evidence.
- Update `TASKS.md` with the next unblocked S-task before stopping.
