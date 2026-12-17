# T72: scale contract and first 1M-vector run

Date: 2026-12-08. Branch: `staging`. Contract: `mycelium-scale-run@1`.

> **Update 2026-12-16:** S2/S3/S4 are now done; S3 used synthetic and true SIFT
> 10M runs rather than GIST1M. The 24-hour soak gate is T228 (in progress).
> Current benchmark evidence is in `docs/BENCHMARK.md` and `labs/TASKS.md`.

## What landed

- `docs/BENCHMARK.md`: the S0 contract: corpus, split, hardware, ground
  truth, metrics, and failure recording.
- `experiments/corpora.json`: SIFT1M, GIST1M, 20 Newsgroups, digits, and a
  deterministic synthetic corpus, each with source and license notes.
- `experiments/scale-run.schema.json`: result schema.
- `experiments/scale_contract.py`: validator used before a result is quoted.
- `experiments/scale_run.py`: S1 harness with exact chunked ground truth,
  SIFT `.fvecs` and ann-benchmarks HDF5 input, and a validated JSON result.

## Results

Machine: AMD EPYC 9B14, 4 cores, 15.6 GiB RAM, Python 3.13.15, no GPU.

| Corpus | Dim | Vectors | Lane | Queries | Recall@10 | p50 | p99 | QPS | Build |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| synthetic-gaussian | 64 | 100,000 | flat.exact | 100 | 1.0000 | 19.35 ms | 32.02 ms | 49.2 | 3.26 s |
| SIFT1M | 128 | 1,000,000 | flat.exact | 100 | 0.9980 | 336.91 ms | 365.64 ms | 2.9 | 83.7 s |
| SIFT1M | 128 | 1,000,000 | flat.exact | 1,000 (999 measured) | 0.9994 | 319.82 ms | 334.06 ms | 3.12 | 82.5 s |

SIFT1M file SHA-256:
`dd6f0a6ed6b7ebb8934680f861a33ed01ff33991eaee4fd60914d854a0ca5984`.

Raw results: `labs/data/scale-run-100k.json`,
`labs/data/scale-run-sift1m-flat.json` (100 queries, 0.1.0), and
`labs/data/scale-run-sift1m-flat-1000.json` (1,000 queries, 0.2.0).

## Reading

- Flat search is exact enough to trust the harness: SIFT recall is 0.998 at
  100 queries and 0.9994 at 1,000 queries, not a perfect 1.0, because the
  ann-benchmarks neighbor file can break ties differently. That is a corpus
  property, not a silent self-hit.
- The 1,000-query rerun warms one query and reports `warmup_ms` separately.
  Its 3.12 QPS is a warm number; the 100-query run did not warm.
- Flat search at 1M is a baseline, not a product claim. 2.9 QPS on four cores
  means an IVF/E8 lane must carry the scale story.
- RSS was 4.87 GiB for 1M x 128 flat. Memory, not disk, is the first limit.
- The 100k run took 6.6 s end to end, so the harness is cheap enough for CI
  smoke and nightly regression.

## Next at T72

- S2 is done: FAISS, pgvector, and Qdrant baselines are in
  `labs/reports/S2_BASELINES.md`. Mycelium E8-IVF on the same split is measured,
  but its lazy first build and 156 ms p50 are the gap.
- S3: 10M memory and build stress. Later runs used synthetic and true SIFT 10M
  rather than GIST1M; see `docs/BENCHMARK.md`.
- S4: concurrency and sustained QPS at a named window.

A failed run is recorded in `failures`; it is not dropped. The harness exits
non-zero when validation or measurement fails.
