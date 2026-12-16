# Official audit receipts

These are the reference runs for the community ladder. The runner is
[`scripts/ops/audit.py`](../../../scripts/ops/audit.py); the profile commands are
in [`docs/AUDIT.md`](../../../docs/AUDIT.md). Raw receipts stay next to their
`mycelium-audit@1` host envelopes.

| Run | Command | Corpus | Recall@10 | p50 | p99 | QPS | RSS |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| SIFT 100k | `audit.py scale --profile sift100k --data-dir FILE` | 100,000 of SIFT1M, exact truth | 0.998492 | 1.00 ms | 1.30 ms | 976.2 | 1,284.5 MB |
| SIFT 1M | `audit.py scale --profile sift1m --data-dir FILE` | full SIFT1M, corpus neighbors | 0.998995 | 5.85 ms | 8.15 ms | 170.2 | 4,815.8 MB |

Host: 4-core AMD EPYC 9B14, 15.6 GB RAM, Linux, Python 3.13, `e8ivf.compact`,
nprobe 8, 200 queries, `--compact --warm-index --reopen`. The receipts record
the code version. The corpus SHA-256 is
`dd6f0a6e...ca5984`; the 100k receipt records `corpus.subset: true` and
recomputes exact truth, so it is a regression profile, not a full-corpus claim.
The 1M and 24-hour profiles are opt-in and never init defaults. `rss_mb` is
the runner's post-close process RSS while the loaded corpus is still in
memory; it is not a steady open-DB number. Use the service or query receipts
for steady-state memory.

Files:

- `scale-sift100k.json` and `scale-sift100k.audit.json`
- `scale-sift1m.json` and `scale-sift1m.audit.json`
