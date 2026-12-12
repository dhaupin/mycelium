# S4c: forked read-only HTTP workers

Date: 2026-12-12. Scope: one local 100k synthetic collection, flat exact search,
1/2/4 forked read-only HTTP workers, 100 queries, k=10. This is not a 1M or 10M
production SLO claim.

## Method

`experiments/service_cluster.py` builds a deterministic 100k x 64D collection,
closes it, and starts:

```bash
mycelium serve-http /tmp/cluster.npz \
  --read-only --workers N --warm-index \
  --host 127.0.0.1 --port <free> --max-concurrent 8
```

The parent opens the read-only database and warms the index, then forks. Workers
share the read-only arrays copy-on-write and bind the same port with
`SO_REUSEPORT`. Each worker gets `RAYON_NUM_THREADS=max(1, cores/workers)`.

The harness sends one fixed query set at concurrency 1, 2, 4, and 8. Each
request opens a new HTTP connection. Three warmup requests are excluded. The
receipts are `mycelium-service-slo@1` with `server.workers` and
`server.mode=forked-workers`.

Reproduce:

```bash
for workers in 1 2 4; do
  python -m experiments.service_cluster \
    --count 100000 --dim 64 --queries 100 --k 10 \
    --concurrency 1,2,4,8 --workers "$workers" --max-concurrent 8 \
    --warmup 3 --out "labs/data/s4_service_cluster_${workers}.json"
done
```

## Results

All main runs have recall@10 1.0000 and 0 errors.

| Workers | Concurrency | p50 ms | p95 ms | p99 ms | QPS | Success QPS |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 22.82 | 24.81 | 26.51 | 43.1 | 43.1 |
| 1 | 2 | 41.61 | 46.97 | 55.51 | 46.9 | 46.9 |
| 1 | 4 | 84.41 | 87.82 | 92.18 | 47.0 | 47.0 |
| 1 | 8 | 166.79 | 173.14 | 175.91 | 47.4 | 47.4 |
| 2 | 1 | 21.69 | 23.33 | 24.69 | 45.2 | 45.2 |
| 2 | 2 | 33.02 | 52.49 | 56.01 | 55.3 | 55.3 |
| 2 | 4 | 62.07 | 107.33 | 115.85 | 60.4 | 60.4 |
| 2 | 8 | 125.51 | 198.45 | 218.65 | 59.9 | 59.9 |
| 4 | 1 | 21.81 | 23.59 | 25.71 | 44.5 | 44.5 |
| 4 | 2 | 33.52 | 50.47 | 53.45 | 57.9 | 57.9 |
| 4 | 4 | 49.43 | 86.58 | 97.13 | 71.8 | 71.8 |
| 4 | 8 | 84.10 | 209.46 | 234.68 | 81.9 | 81.9 |

Receipts: `../data/s4_service_cluster_1.json`,
`../data/s4_service_cluster_2.json`, `../data/s4_service_cluster_4.json`.

## Findings

- Four workers raise completed-query throughput at concurrency 8 from 47.4 to
  81.9 QPS, about 1.73x, and cut p50 from 166.79 ms to 84.10 ms.
- Two workers reach 59.9 QPS at concurrency 8, about 1.26x. The gain is not
  linear because the host has four vCPUs on two physical cores with SMT.
- At concurrency 4, four workers reach 71.8 QPS and p50 49.43 ms, versus 47.0
  QPS and p50 84.41 ms with one worker. The p99 is slightly worse (97.13 ms
  versus 92.18 ms).
- At concurrency 1, four workers do not help (44.5 QPS). There is only one
  request to place.
- Tail latency gets worse at high concurrency: four workers at concurrency 8
  have p99 234.68 ms versus 175.91 ms for one worker. More parallel capacity
  reduces queue delay for the median but increases cross-worker variance.
- The 1M p99 20 ms gate is not closed by this slice. The 1M HTTP run remains
  ~23.71 ms at concurrency 1 in
  [S4_QUERY_SLO.md](./S4_QUERY_SLO.md), and forked workers need a 1M rerun on a
  durable host.
- A four-worker drill with `--max-concurrent 2` produced 503s at concurrency 4
  and 8 (13 and 62 rejections), because the per-worker cap is not a cluster-wide
  admission limit and `SO_REUSEPORT` can distribute unevenly. Receipt:
  `../data/s4_service_cluster_4_cap2.json`. Use a per-worker cap sized for the
  distribution, or add a cluster-level queue.

## Verdict

The forked read-only worker path is real and opt-in. It adds parallel search
capacity without changing the single-process default or the one-writer
contract. It does not close the 1M p99 gate, and it does not make the store
lock-free. The next measurement is a 1M forked-worker run on a durable host,
with a cluster-level admission policy and request timeout.

Limits: 100k synthetic data, one collection, no TLS, no writes, no request
timeout, no cluster-wide queue, and a four-vCPU local sandbox. The 10M and
24-hour gates still need a durable host.

Docs: [SERVICE.md](../../docs/SERVICE.md).
