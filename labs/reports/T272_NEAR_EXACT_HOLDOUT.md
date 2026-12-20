# T272-PERF-CA4BF - Near-exact holdout and miss-rate bounds

Schema: `mycelium-near-exact-holdout@1`  
Task key: `T272-PERF-CA4BF`  
Generated: 2026-12-19T06:59:05.821867+00:00  
Command: `PYTHONPATH=. python3 experiments/near_exact_holdout.py`  
Elapsed: 77.24 s

## Question

How often does each residual E8 precision miss a true top-10 partner on independent holdout queries, and what 95% upper bound does the sample support? The goal is to locate the smallest near-exact byte width without claiming a one-in-a-trillion guarantee from a finite holdout.

## Method

- Corpora: 20 Newsgroups LSA 64D (zero-norm rows removed), sklearn digits standardized 64D, repository Markdown TF-IDF/SVD 64D, and a 16-cluster Gaussian control. Each corpus has three disjoint query folds; train rows are drawn from outside the fold's query set (the synthetic control shares one train set across its disjoint query folds). Repository-text folds are embedded independently with its deterministic TF-IDF/SVD pipeline. Digit folds use 300 queries each (900 unique total) because 1,797 digits cannot provide three disjoint 600-query folds; the other corpora use 1,200-4,500 unique queries. Pooled total: 10,800 unique queries per config.
- Truth and predictions use exact squared L2 with stable tie order by training row index. Queries stay unquantized. Metrics are exact ordered top-10 equality, top-1 agreement, set recall@10, and missed queries (at least one true top-10 neighbor absent).
- Confidence bounds are equal-tailed 95% Clopper-Pearson upper bounds on the binomial missed-query rate and exact-order failure rate. The binomial model assumes query rows are independent; repeated corpus documents across folds are avoided by disjoint query folds, but corpus and train resampling caveats still apply.

### Query budget needed for a zero-miss 95% upper bound

| target upper bound | queries needed (two-sided 95%) |
| ---: | ---: |
| 0.001 | 3,688 |
| 0.0001 | 36,887 |
| 1e-05 | 368,887 |
| 1e-06 | 3,688,878 |
| 1e-09 | 3,688,879,453 |
| 1e-12 | 3,688,879,454,113 |

## Overall results

| config | codec | bytes | recall@1 | recall@10 | zero-miss | missed q | 95% upper | exact order | exact fail 95% upper |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `existing_e8_b6_r5` | `packed-residual-e8` | 93 | 0.995741 | 0.996519 | 10424/10800 | 376 | 3.845e-02 | 8940/10800 | 1.795e-01 |
| `existing_e8_b6_r8` | `packed-residual-e8` | 117 | 0.999352 | 0.999676 | 10765/10800 | 35 | 4.504e-03 | 10564/10800 | 2.479e-02 |
| `hp_scalar_b6_r8` | `packed-residual-e8-hp` | 117 | 0.999352 | 0.999676 | 10765/10800 | 35 | 4.504e-03 | 10564/10800 | 2.479e-02 |
| `hp_e8_b6_r8` | `packed-residual-e8-e8` | 118 | 0.999537 | 0.999648 | 10762/10800 | 38 | 4.826e-03 | 10554/10800 | 2.577e-02 |
| `existing_e8_b7_r8` | `packed-residual-e8` | 125 | 0.999722 | 0.999759 | 10774/10800 | 26 | 3.525e-03 | 10678/10800 | 1.347e-02 |
| `hp_scalar_b6_r9` | `packed-residual-e8-hp` | 125 | 0.999444 | 0.999787 | 10777/10800 | 23 | 3.194e-03 | 10658/10800 | 1.548e-02 |
| `existing_e8_b8_r8` | `packed-residual-e8` | 133 | 0.999907 | 0.999880 | 10787/10800 | 13 | 2.057e-03 | 10741/10800 | 7.041e-03 |
| `hp_scalar_b6_r10` | `packed-residual-e8-hp` | 133 | 0.999907 | 0.999861 | 10785/10800 | 15 | 2.290e-03 | 10735/10800 | 7.665e-03 |
| `hp_scalar_b8_r8` | `packed-residual-e8-hp` | 133 | 0.999907 | 0.999880 | 10787/10800 | 13 | 2.057e-03 | 10741/10800 | 7.041e-03 |
| `hp_e8_b6_r10` | `packed-residual-e8-e8` | 134 | 0.999815 | 0.999917 | 10791/10800 | 9 | 1.581e-03 | 10739/10800 | 7.249e-03 |
| `hp_scalar_b7_r10` | `packed-residual-e8-hp` | 141 | 0.999907 | 0.999954 | 10795/10800 | 5 | 1.080e-03 | 10770/10800 | 3.963e-03 |
| `hp_scalar_b6_r12` | `packed-residual-e8-hp` | 149 | 1.000000 | 0.999944 | 10794/10800 | 6 | 1.209e-03 | 10780/10800 | 2.859e-03 |
| `hp_e8_b6_r12` | `packed-residual-e8-e8` | 150 | 1.000000 | 0.999963 | 10796/10800 | 4 | 9.480e-04 | 10783/10800 | 2.519e-03 |
| `hp_scalar_b6_r14` | `packed-residual-e8-hp` | 165 | 1.000000 | 1.000000 | 10800/10800 | 0 | 3.415e-04 | 10794/10800 | 1.209e-03 |
| `hp_e8_b6_r14` | `packed-residual-e8-e8` | 166 | 1.000000 | 1.000000 | 10800/10800 | 0 | 3.415e-04 | 10797/10800 | 8.116e-04 |
| `hp_scalar_b6_r16` | `packed-residual-e8-hp` | 181 | 1.000000 | 1.000000 | 10800/10800 | 0 | 3.415e-04 | 10800/10800 | 3.415e-04 |
| `hp_e8_b6_r16` | `packed-residual-e8-e8` | 182 | 1.000000 | 1.000000 | 10800/10800 | 0 | 3.415e-04 | 10800/10800 | 3.415e-04 |

## Near-exact shelf

- Smallest zero-miss configuration overall: `hp_scalar_b6_r14` at 165 B, 10800/10800 queries with no missed top-10 partner, 6 exact-order failures (95% missed-query upper bound 3.415e-04).
- Overall zero-miss configurations: `hp_scalar_b6_r14`, `hp_scalar_b6_r16`, `hp_e8_b6_r14`, `hp_e8_b6_r16`.
- Upper bound <= 0.001: missed-query `hp_e8_b6_r12` at 150 B; exact-order `hp_e8_b6_r14` at 166 B.
- Upper bound <= 0.0001: missed-query none; exact-order none.
- Upper bound <= 1e-05: missed-query none; exact-order none.

### Per-corpus zero-miss and upper-bound shelf

| corpus | queries | zero-miss configs | minimal bytes zero-miss | config | <=1e-3 missed-query | <=1e-4 missed-query |
| --- | ---: | ---: | ---: | --- | --- | --- |
| 20newsgroups | 4200 | 7 | 141 | `hp_scalar_b7_r10` | `hp_scalar_b7_r10` @ 141B | none |
| digits | 900 | 4 | 165 | `hp_scalar_b6_r14` | none | none |
| repo-text | 1200 | 10 | 117 | `existing_e8_b6_r8` | none | none |
| synthetic | 4500 | 4 | 165 | `hp_scalar_b6_r14` | `hp_scalar_b6_r14` @ 165B | none |

## Corpus details and margin distribution

- **20newsgroups**: 20 Newsgroups TF-IDF LSA 64D, zero-norm rows removed; full documents 10,985; folds 5000 train/1400 queries, 5000 train/1400 queries, 5000 train/1400 queries; top-10 boundary margin p1/p50/p95 = 7.618e-05/7.107e-03/3.491e-02; queries with margin < 1e-3: 407/4200.
- **digits**: sklearn digits standardized 64D; disjoint query folds; full documents 1,797; folds 1197 train/300 queries, 1197 train/300 queries, 1197 train/300 queries; top-10 boundary margin p1/p50/p95 = 4.537e-03/4.954e-01/3.022e+00; queries with margin < 1e-3: 2/900.
- **repo-text**: repository Markdown TF-IDF + 64D SVD; per-fold embedding; full documents 1,912; folds 800 train/400 queries, 800 train/400 queries, 800 train/400 queries; top-10 boundary margin p1/p50/p95 = 2.447e-04/1.681e-02/8.829e-02; queries with margin < 1e-3: 46/1200.
- **synthetic**: 16-cluster Gaussian control, shared train, disjoint query folds; full documents 8,500; folds 4000 train/1500 queries, 4000 train/1500 queries, 4000 train/1500 queries; top-10 boundary margin p1/p50/p95 = 9.489e-04/4.378e-02/1.921e-01; queries with margin < 1e-3: 52/4500.

## Caveats

- Fixed finite holdouts cannot prove a 1e-12 miss rate. Zero misses on this receipt's query count only bounds the rate at the listed 95% upper bound.
- Exact inference of one-in-a-trillion misses would require on the order of 3.69e12 independent queries under the two-sided 95% zero-miss bound, which is not available from these corpora.
- Queries are unquantized; store paths that retain original vectors can rerank exactly. This study measures code-only ranking fidelity.
- Disjoint query folds avoid duplicate query documents within a corpus, but train rows are resampled from the same fixed corpus and folds are not independent corpora.
- Pooled overall rates mix four corpora with different difficulty and embedding types; use the per-corpus bounds when reasoning about one target workload.
- Digits has only 1,797 documents, so its three disjoint query folds hold 300 queries each (900 unique total) rather than three reused 600-query splits.
- Top-k recall is not monotonic in precision: a wider code can move a near-tie boundary either way, so choose the shelf with margin headroom rather than assuming every extra bit wins.
- MSE and timings are indicative single-run measurements on a shared 2-core runner, not scale or production latency claims.
- 20 Newsgroups and repository-text embeddings are 64D TF-IDF/SVD LSA representations, not neural embeddings; results should be rechecked on target embeddings.
- Repo-text folds are independently embedded with a fixed deterministic TF-IDF/SVD pipeline, so each fold is a separate embedding fit.

## Reproduce

```bash
PYTHONPATH=. python3 experiments/near_exact_holdout.py
PYTHONPATH=. python3 -m pytest -q tests/test_near_exact_holdout.py
```
