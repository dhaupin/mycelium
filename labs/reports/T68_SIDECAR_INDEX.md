# T68 sidecar index recall and latency

Fixed corpus: 32 dimensions, normalized Gaussian vectors, 30 self-queries,
`k=10`. IVF and E8-IVF use `nprobe=4`; recall is measured against flat.
Timing is the in-process `MyceliumKV.nearest` call, so it excludes HTTP.

| rows | index | recall@10 | p50 ms | p95 ms |
| ---: | --- | ---: | ---: | ---: |
| 1,000 | flat | 1.0000 | 0.307 | 0.388 |
| 1,000 | ivf | 0.5633 | 0.107 | 0.146 |
| 1,000 | e8-ivf | 0.5633 | 0.104 | 0.132 |
| 10,000 | flat | 1.0000 | 0.910 | 1.017 |
| 10,000 | ivf | 0.5933 | 0.374 | 0.510 |
| 10,000 | e8-ivf | 0.5933 | 0.389 | 0.481 |

The IVF modes are faster but lose recall at the default probe count on this
random corpus. Raise `--nprobe` when recall matters more than latency. Flat
remains the default; the sidecar reports the active index and probe count in
`/health`, and each search returns `candidates` and `searched`.

Raw data: `T68_SIDECAR_INDEX.json`.
