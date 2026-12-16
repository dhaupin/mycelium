# T206: 10M native-wheel sandbox probe

Status: passed as a synthetic sandbox probe on 2026-12-16. This is not the
SIFT 10M gate and not a service SLO.

## What ran

- Host: AMD EPYC 9B14, 4 cores, 15.6 GB RAM, 22 GB free workspace.
- Python 3.13.15, NumPy 2.5.5.
- `mycelium-db-native==0.3.0` installed from PyPI; `MYCELIUM_NATIVE=on`.
- Code: `0.3.0+d9c15c6` (`perf/t205-wal-append-batch`, which includes T204).
- Corpus: synthetic Gaussian, 10,000,000 x 64D, seed 7.
- Layout: 8 key-hash shards, `flat` index, compact packed-residual-E8.
- Queries: 100, k=10, exact truth in 50,000-row chunks.
- Build isolation: `--isolate-shards --resume --max-rss-mb 12000`.

```bash
MYCELIUM_NATIVE=on python -m experiments.stream_scale \
  --corpus synthetic --count 10000000 --dim 64 \
  --queries 100 --k 10 --shards 8 --index flat --batch 10000 \
  --compact --max-rss-mb 12000 --isolate-shards --resume \
  --root labs/data/stream-10m-sandbox \
  --out labs/data/stream_10m_sandbox.json
```

## Result

| Metric | Value |
| --- | ---: |
| Recall@10 | 0.9930 |
| p50 | 506.03 ms |
| p95 | 514.01 ms |
| p99 | 631.79 ms |
| QPS | 1.74 |
| Peak RSS | 2,305.1 MB |
| Build wall | 420.55 s (7.0 min) |
| Sum of shard builds | 417.17 s |
| Per-shard build | 52.0-52.3 s |
| Snapshot | 960,530,441 B |
| Bytes/vector | 96.05 B |

Each shard holds about 1.25M vectors and writes about 120 MB. The build worker
stayed near 289 MB RSS; the search phase held the whole compact snapshot and
peaked at 2.3 GB. The 12 GB cap was never close.

The p50 is stable across the initial and resumed runs (506.03 vs 505.24 ms).
The max was 7.22 s on the initial run, consistent with first-query warmup and
page-cache effects; p99 is 631.79 ms.

## Resume

A second run with the same root reported `resumed` for all eight shards:

```bash
MYCELIUM_NATIVE=on python -m experiments.stream_scale \
  --corpus synthetic --count 10000000 --dim 64 \
  --queries 100 --k 10 --shards 8 --index flat --batch 10000 \
  --compact --max-rss-mb 12000 --isolate-shards --resume \
  --root labs/data/stream-10m-sandbox \
  --out labs/data/stream_10m_sandbox_resume.json
```

It preserved `build_s=417.169` and every per-shard build time, rebuilt nothing
(`build_wall_s=0.001`), and reproduced recall 0.9930 and p50 505.24 ms.

## Receipts

- `labs/data/stream_10m_sandbox.json`
- `labs/data/stream_10m_sandbox_resume.json`

Both validate with:

```bash
python experiments/scale_contract.py validate labs/data/stream_10m_sandbox.json
python experiments/scale_contract.py validate labs/data/stream_10m_sandbox_resume.json
```

## What this proves and does not prove

Proves:

- A 4-core, 16 GB sandbox can build and query 10M compact vectors with the
  published native wheel in about 7 minutes at a 2.3 GB search RSS.
- `--isolate-shards` keeps the build worker small and `--resume` skips all
  completed shards.
- The native wheel selected `NativeE8` and produced a contract-valid receipt.

Does not prove:

- SIFT 10M quality. This corpus is synthetic Gaussian and rotation-invariant.
- A production query SLO. Flat key-hash fanout reads the full 960 MB snapshot
  per query (`bytes_per_query` is the full snapshot), so p50 506 ms is a local
  baseline, not a remote or service claim.
- The 24-hour soak or the SIFT 10M gate. Both were still open at this probe;
  T211/T226/T229 later measured true SIFT 10M on a sandbox, and T228 is the
  in-progress 24-hour run. A durable-host repeat remains open.
