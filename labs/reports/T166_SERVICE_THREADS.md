# T166: service thread budget and finer auto lists

## Goal

Close the local 1M service p99 target without giving up the 0.95 recall floor.
The direct search path already met the gate in T164; the HTTP service did not,
because every request started a full native Rayon scan.

## What changed

- `mycelium/store/native.py` exposes `configure_threads(n)`. It sets
  `RAYON_NUM_THREADS` before the first native call, so a threaded service can
  use one native worker per in-flight query.
- `mycelium serve-http --native-threads N` applies that setting before opening
  the database. `--nprobe` and `--candidates` override the stored IVF settings
  at startup. The same values are passed to `--workers` replicas.
- `experiments/query_slo.py` applies `--rayon-threads`, `--nprobe`, and
  `--candidates` to the single-process path and records `native_threads` and
  `candidates` in the receipt.
- The auto index profile for new large collections uses about one list per
  4,096 vectors, capped at 256 lists, and probes about 9% of them, with a floor
  of four probes. At 1M that is `nlist=244`, `nprobe=23`; at 100k it is
  `nlist=24`, `nprobe=4`. Explicit indexes and existing snapshots keep their
  stored settings.
- `mycelium init --nlist N --nprobe N` exposes the same tuning for new stores.

## Measurements

Corpus: SIFT1M, 1,000,000 vectors, 128D, 200 test queries, k=10. Read-only HTTP
service, concurrency 4, 4 vCPU, native bridge on.

| nlist | nprobe | candidates | native threads | recall@10 | p50 ms | p95 ms | p99 ms | QPS |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 32 | 4 | 300 | 4 (default) | 0.9695 | 11.72 | 15.87 | 17.39 | 340 |
| 32 | 4 | 300 | 1 | 0.9695 | 9.57 | 11.76 | 14.15 | 401 |
| 244 | 12 | 150 | 1 | 0.9695 | 7.59 | 10.86 | 13.42 | 504 |
| 244 | 16 | 150 | 1 | 0.9775 | 8.10 | 11.47 | 13.84 | 467 |
| 244 | 23 | 300 | 1 | 0.9890 | 9.01 | 12.79 | 15.04 | 413 |

The `nlist=32` rows use the explicit T138 profile. The `nlist=244` rows use the
new auto profile. Recall is from a direct 200-query run against the same
databases; the HTTP receipts record latency, QPS, and zero errors.

Build and memory:

| profile | build s | warm-index s | peak RSS MB | snapshot MB |
| --- | ---: | ---: | ---: | ---: |
| `nlist=32`, 1M | 63.6 | 34.9 | 4,822 | 224.7 |
| `nlist=244`, 1M auto | 63.9 | 35.7 | 4,820 | 226.7 |
| `nlist=24`, 100k auto | 6.6 | 3.8 | 1,243 | 23.1 |

The finer profile cost about 0.3 s of build, 0.8 s of warm-index time, and 1%
snapshot bytes at 1M. Peak RSS did not move outside run noise.

The 100k auto profile measured recall 0.9834, p50 0.93 ms, p99 1.60 ms, and
1,041 QPS in the direct harness. The older 100k `nlist=32`, `nprobe=4` profile
measured recall 0.9653, p99 0.93 ms, and 1,270 QPS. The new profile trades about
18% QPS for +0.018 recall and remains far below the latency target.

Repeat service runs vary by a few milliseconds. A second `nprobe=12`,
`candidates=150` run is not claimed as a different result; the table records the
saved receipt. The target is met on the saved run, not as a hard p99 guarantee
on every host.

## Reproduce

```bash
# 1M SIFT auto profile
python -m experiments.scale_run \
  --corpus sift1m --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --count 1000000 --queries 5 --index auto --compact --warm-index \
  --path /tmp/t166_auto.db --out /tmp/t166_auto.json

# latency-first service
python -m experiments.query_slo \
  --path /tmp/t166_auto.db \
  --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --queries 200 --requests 200 --concurrency 4 \
  --nprobe 12 --candidates 150 --rayon-threads 1 --warmup 20 \
  --out labs/data/t166_service_tuned_12_150.json
```

The service command is:

```bash
mycelium serve-http /tmp/t166_auto.db --read-only --warm-index \
  --max-concurrent 4 --native-threads 1 --nprobe 12 --candidates 150 \
  --port 8080
```

## Limits

- This is a local 1M run on 4 vCPU. It is not a durable-host, multi-tenant, or
  10M service claim.
- `--native-threads` must be set before the first native scan. A process that
  already ran a native search cannot shrink its Rayon pool.
- The fork-based replica path still disables native scans by default. The
  single-process path is the measured one here.
- The auto profile changes new collections only. Existing snapshots keep their
  stored `nlist` and `nprobe`.

## Receipts

- `labs/data/t166_service_threads_default.json`
- `labs/data/t166_service_threads_one.json`
- `labs/data/t166_service_tuned_12_150.json`
- `labs/data/t166_service_tuned_16_150.json`
- `labs/data/t166_service_auto.json`
- `labs/data/t166_nlist_sweep.json`
- `labs/data/t166_auto_1m.json`
- `labs/data/t166_100k_auto.json`
