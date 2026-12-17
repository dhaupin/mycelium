# T138: automatic index profile

> **Update 2026-12-16:** T166 later changes the auto profile for new large
> collections to about one list per 4,096 vectors, capped at 256, and probes
> about 9% with a floor of four. At 1M that is `nlist=244, nprobe=23`. T141,
> T144, and T189 later reduce storage and build peak. The 32-list profile and
> memory target below are the T138 snapshot.

## Goal

Make the good 1M path the default instead of an expert-only setting.

Before this slice, `MyceliumKV` and `MyceliumDB` defaulted to the exact `flat`
index. Flat is the right answer for small stores, but at 1M x 128 it scans every
vector and keeps a large exact matrix. Users had to know to choose `e8ivf`,
`nlist`, `nprobe`, and `candidates` before they saw the measured latency.

## What changed

- `index="auto"` is now the default for `MyceliumKV`, `MyceliumDB`, and
  `mycelium init`.
- Auto stays exact (`flat`) below 50,000 vectors.
- At or above 50,000 vectors:
  - dimensions divisible by 8 use `e8ivf`;
  - dimensions divisible by 4 use `ivf`;
  - other dimensions stay `flat`, because there is no safe compressed lane.
- Auto uses `nlist = min(32, count)` unless the caller passes `nlist`; the
  existing `nprobe=4` and `candidates=300` defaults are unchanged.
- The resolved index is persisted in the snapshot. Existing databases keep
  their stored index; this is a new-store default, not a silent rewrite.
- E8 and D4 code encoding gained a batched path. The E8 build loop now
  quantizes up to 8,192 vectors at a time instead of one vector at a time.
  On the 1M SIFT build this cut warm-index time from about 295 s to 54.8 s.

## Measurements

Corpus: SIFT1M, 1,000,000 train vectors, 128D. Queries: 200 test vectors,
k=10. Four cores, native bridge enabled, warm cache.

| metric | value |
| --- | ---: |
| resolved index | `e8ivf` |
| nlist / nprobe / candidates | 32 / 4 / 300 |
| put time | 19.18 s |
| warm-index build | 54.85 s |
| snapshot bytes | 243,473,407 |
| peak build RSS | 7,820.3 MiB |
| steady RSS after open | 2,628.6 MiB |
| steady RSS after warm | 2,262.5 MiB |
| direct p50 / p95 / p99 | 3.381 / 5.107 / 5.961 ms |
| direct QPS | 288.8 |
| recall@10 | 0.971 |
| HTTP c4 p50 / p95 / p99 | 11.993 / 16.848 / 19.473 ms |
| HTTP c4 QPS | 329.205 |
| HTTP errors | 0 |

The HTTP p99 meets the local 20 ms target and recall meets the 0.95 floor.
nprobe 4 is the latency setting; nprobe 6/8 measured 0.986/0.994 recall in the
T137 receipt with higher p99. Users can pass `nprobe` without changing the API.

The build peak is the next memory target. It includes the input corpus, the
exact vector list, decoded codes, q8, and the snapshot write. Steady state after
reopen is 2.26 GiB.

## Reproduce

```bash
.venv/bin/python -m experiments.query_slo \
  --path /tmp/t138_auto3.db \
  --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --queries 200 --requests 200 --concurrency 4 --nprobe 4 --warmup 20
```

Tests: `tests/test_auto_index.py`, `tests/test_e8.py`, `tests/test_d4.py`,
`tests/test_ivf.py`, `tests/test_ivf_memory.py`.

Receipt: `labs/data/t138_auto_profile.json`.
