# T276-CORE-1X0KC - Error-bound top-k certification and near-tie flags

Schema: `mycelium-error-bound-certification@1`  
Task key: `T276-CORE-1X0KC`  
Generated: 2026-12-20T06:18:08.405092+00:00  
Command: `PYTHONPATH=. python3 experiments/error_bound_certification.py`  
Elapsed: 103.91 s

## Question

Can codec error bounds turn near-exact residual-E8 codes into "exact when provable" answers: prove the exact top-k set and ordered top-k from codes alone, or flag near-ties for exact rerank, without changing existing lanes, defaults, or formats?

## Method

- Same four corpora, disjoint query folds, exact squared-L2 truth, stable tie order, unquantized queries, and residual-E8 configurations as T272: 20 Newsgroups LSA 64D, standardized sklearn digits 64D, repository Markdown TF-IDF/SVD 64D, and a 16-cluster Gaussian control. Each config sees 10,800 unique queries pooled across the four corpora and three folds in the full run.
- Configurations: `packed-residual-e8` 6+5/6+8/7+8/8+8, `packed-residual-e8-hp` and `packed-residual-e8-e8` at 8, 9, 10, 12, 14, and 16 residual bits (with the two base-7/base-8 scalar variants).
- For each query `q` and stored row `x` with decoded code vector `x_hat`, let `d = ||q - x_hat||^2` and let `r` bound `||x - x_hat||`. Then `D = ||q - x||^2` lies in `[max(0, d - delta), d + delta]` where `delta = 2*sqrt(d)*r + r^2` plus a float64 rounding allowance.
- Bound sources: derived residual-scale bound (0 extra bytes), upward-rounded float16 stored reconstruction norm (+2 bytes), and upward-rounded float32 stored reconstruction norm (+4 bytes). Stored metadata is hypothetical and is not added to any existing format.
- A query's top-k **set** is certified when the maximum selected upper bound is strictly below the minimum outside lower bound. The ordered top-k is certified when adjacent selected intervals are also strictly separated. Anything else is flagged as a near-tie for exact rerank. Strict separation flags exact ties.
- Soundness audit: a certificate is unsound if a certified query's predicted set/order differs from exact truth. All actual misses or exact-order failures must be flagged by every strategy.

## Bound formulas

- Scalar residual (`packed-residual-e8`, `packed-residual-e8-hp`): `r = 0.5 * sqrt(dim) * s32 * 1.0001`, where `s32` is the float32 residual scale stored in the code trailer; the safety factor covers float32 scale rounding and float64 decode rounding.
- E8 lattice residual (`packed-residual-e8-e8`): `r = sqrt(3 * n_blocks) * s32 * safety` with `safety = 1 + (8*limit*2^-24)/3 + 1e-5` and `limit = 2^(residual_bits-1)-1`. The E8 covering radius gives 1 per 8D block in squared lattice units, but clipping plus odd-sum parity repair can raise one block's squared error to about 3; the safety term covers float32 scale expansion and rounding.
- Stored bounds use the exact float64 reconstruction error norm rounded upward to the nearest float16 or float32 value, so the stored value remains an upper bound after packing.

## Overall results

| config | codec | code B | exact fail | order scale | order +f16 | order +f32 | set scale | set +f16 | set +f32 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `existing_e8_b6_r5` | `packed-residual-e8` | 93 | 1903 | 1.28% | 4.14% | 4.14% | 27.13% | 44.05% | 44.06% |
| `existing_e8_b6_r8` | `packed-residual-e8` | 117 | 247 | 37.74% | 54.90% | 54.91% | 82.20% | 89.22% | 89.23% |
| `hp_scalar_b6_r8` | `packed-residual-e8-hp` | 117 | 247 | 37.74% | 54.90% | 54.91% | 82.20% | 89.22% | 89.23% |
| `hp_e8_b6_r8` | `packed-residual-e8-e8` | 118 | 247 | 30.94% | 56.42% | 56.42% | 78.78% | 89.52% | 89.52% |
| `existing_e8_b7_r8` | `packed-residual-e8` | 125 | 117 | 59.05% | 72.79% | 72.81% | 90.53% | 94.45% | 94.46% |
| `hp_scalar_b6_r9` | `packed-residual-e8-hp` | 125 | 148 | 58.74% | 72.47% | 72.49% | 90.44% | 94.31% | 94.32% |
| `existing_e8_b8_r8` | `packed-residual-e8` | 133 | 64 | 75.52% | 84.77% | 84.77% | 95.02% | 97.18% | 97.18% |
| `hp_scalar_b6_r10` | `packed-residual-e8-hp` | 133 | 63 | 75.32% | 84.32% | 84.33% | 94.97% | 97.07% | 97.07% |
| `hp_scalar_b8_r8` | `packed-residual-e8-hp` | 133 | 64 | 75.52% | 84.77% | 84.77% | 95.02% | 97.18% | 97.18% |
| `hp_e8_b6_r10` | `packed-residual-e8-e8` | 134 | 63 | 71.01% | 85.00% | 85.02% | 93.90% | 97.22% | 97.22% |
| `hp_scalar_b7_r10` | `packed-residual-e8-hp` | 141 | 30 | 86.29% | 91.59% | 91.59% | 97.52% | 98.62% | 98.62% |
| `hp_scalar_b6_r12` | `packed-residual-e8-hp` | 149 | 23 | 92.43% | 95.27% | 95.27% | 98.75% | 99.22% | 99.22% |
| `hp_e8_b6_r12` | `packed-residual-e8-e8` | 150 | 14 | 91.01% | 95.48% | 95.48% | 98.44% | 99.27% | 99.27% |
| `hp_scalar_b6_r14` | `packed-residual-e8-hp` | 165 | 5 | 97.31% | 97.97% | 97.97% | 99.67% | 99.80% | 99.80% |
| `hp_e8_b6_r14` | `packed-residual-e8-e8` | 166 | 2 | 97.06% | 98.05% | 98.05% | 99.62% | 99.81% | 99.81% |
| `hp_scalar_b6_r16` | `packed-residual-e8-hp` | 181 | 0 | 98.68% | 98.89% | 98.89% | 99.91% | 99.94% | 99.94% |
| `hp_e8_b6_r16` | `packed-residual-e8-e8` | 182 | 0 | 98.55% | 98.91% | 98.91% | 99.88% | 99.94% | 99.94% |

## Findings

- Soundness: 0 unsound order certificates and 0 unsound set certificates across all configs, strategies, and queries. All 3,237 config/query exact-order failures and 620 config/query missed sets were flagged by every strategy.
- `scale` (0 B overhead): best ordered certification `hp_scalar_b6_r16` at 181 B with 10,657/10,800 (98.68%); best set certification `hp_scalar_b6_r16` at 181 B with 10,790/10,800 (99.91%).
- `scale` full-certificate shelf: ordered top-10 none; top-10 set none.
- `stored_f16` (2 B overhead): best ordered certification `hp_e8_b6_r16` at 184 B with 10,682/10,800 (98.91%); best set certification `hp_scalar_b6_r16` at 183 B with 10,794/10,800 (99.94%).
- `stored_f16` full-certificate shelf: ordered top-10 none; top-10 set none.
- `stored_f32` (4 B overhead): best ordered certification `hp_e8_b6_r16` at 186 B with 10,682/10,800 (98.91%); best set certification `hp_scalar_b6_r16` at 185 B with 10,794/10,800 (99.94%).
- `stored_f32` full-certificate shelf: ordered top-10 none; top-10 set none.
- Stored metadata gain (+f16 vs scale): mean ordered certification gain 8.614 points, max 25.472 points; mean set gain 3.650 points.
- Stored metadata gain (+f32 vs scale): mean ordered certification gain 8.619 points, max 25.472 points; mean set gain 3.654 points.
- Stored metadata gain (+f32 vs +f16): mean ordered certification gain 0.005 points, max 0.019 points; mean set gain 0.003 points.
- Stored float16 is the efficient metadata choice: `+f32` adds at most 2 ordered certifications (mean 0.53) over `+f16` for 2 extra bytes.
- Zero-failure configs (`hp_scalar_b6_r16`, `hp_e8_b6_r16`) still flag 118-120 queries with `+f16` (143-157 with `scale`); all 118-120 `+f16` flags are correct-but-unproven near-ties.
- Bound tightness (max actual reconstruction norm / bound): `scale` 0.7088, `stored_f16` 1.0000, `stored_f32` 1.0000. Scale bounds are conservative; stored bounds are tight by construction and need no E8 clipping/parity allowance.

### Threshold shelf (minimal total bytes)

| strategy | >=95% order | >=98% order | >=99% order | >=99% set | >=99.9% set | >=99.99% set |
| --- | --- | --- | --- | --- | --- | --- |
| `scale` | `hp_scalar_b6_r14` (165 B, 97.31%) | `hp_scalar_b6_r16` (181 B, 98.68%) | none | `hp_scalar_b6_r14` (165 B, 99.67%) | `hp_scalar_b6_r16` (181 B, 99.91%) | none |
| `stored_f16` | `hp_scalar_b6_r12` (151 B, 95.27%) | `hp_e8_b6_r14` (168 B, 98.05%) | none | `hp_scalar_b6_r12` (151 B, 99.22%) | `hp_scalar_b6_r16` (183 B, 99.94%) | none |
| `stored_f32` | `hp_scalar_b6_r12` (153 B, 95.27%) | `hp_e8_b6_r14` (170 B, 98.05%) | none | `hp_scalar_b6_r12` (153 B, 99.22%) | `hp_scalar_b6_r16` (185 B, 99.94%) | none |

### Order-certified byte frontier

| total bytes | config | strategy | code B | overhead B | order certified | set certified |
| ---: | --- | --- | ---: | ---: | ---: | ---: |
| 93 | `existing_e8_b6_r5` | `scale` | 93 | 0 | 1.28% | 27.13% |
| 95 | `existing_e8_b6_r5` | `stored_f16` | 93 | 2 | 4.14% | 44.05% |
| 117 | `existing_e8_b6_r8` | `scale` | 117 | 0 | 37.74% | 82.20% |
| 119 | `existing_e8_b6_r8` | `stored_f16` | 117 | 2 | 54.90% | 89.22% |
| 120 | `hp_e8_b6_r8` | `stored_f16` | 118 | 2 | 56.42% | 89.52% |
| 125 | `existing_e8_b7_r8` | `scale` | 125 | 0 | 59.05% | 90.53% |
| 127 | `existing_e8_b7_r8` | `stored_f16` | 125 | 2 | 72.79% | 94.45% |
| 129 | `existing_e8_b7_r8` | `stored_f32` | 125 | 4 | 72.81% | 94.46% |
| 133 | `existing_e8_b8_r8` | `scale` | 133 | 0 | 75.52% | 95.02% |
| 135 | `existing_e8_b8_r8` | `stored_f16` | 133 | 2 | 84.77% | 97.18% |
| 136 | `hp_e8_b6_r10` | `stored_f16` | 134 | 2 | 85.00% | 97.22% |
| 138 | `hp_e8_b6_r10` | `stored_f32` | 134 | 4 | 85.02% | 97.22% |
| 141 | `hp_scalar_b7_r10` | `scale` | 141 | 0 | 86.29% | 97.52% |
| 143 | `hp_scalar_b7_r10` | `stored_f16` | 141 | 2 | 91.59% | 98.62% |
| 149 | `hp_scalar_b6_r12` | `scale` | 149 | 0 | 92.43% | 98.75% |
| 151 | `hp_scalar_b6_r12` | `stored_f16` | 149 | 2 | 95.27% | 99.22% |
| 152 | `hp_e8_b6_r12` | `stored_f16` | 150 | 2 | 95.48% | 99.27% |
| 165 | `hp_scalar_b6_r14` | `scale` | 165 | 0 | 97.31% | 99.67% |
| 167 | `hp_scalar_b6_r14` | `stored_f16` | 165 | 2 | 97.97% | 99.80% |
| 168 | `hp_e8_b6_r14` | `stored_f16` | 166 | 2 | 98.05% | 99.81% |
| 181 | `hp_scalar_b6_r16` | `scale` | 181 | 0 | 98.68% | 99.91% |
| 183 | `hp_scalar_b6_r16` | `stored_f16` | 181 | 2 | 98.89% | 99.94% |
| 184 | `hp_e8_b6_r16` | `stored_f16` | 182 | 2 | 98.91% | 99.94% |

## Near-tie flag behavior

| config | exact fail | missed | scale flagged | scale false alarms | +f16 flagged | +f16 false alarms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `existing_e8_b6_r5` | 1903 | 371 | 10662 | 8759 | 10353 | 8450 |
| `existing_e8_b6_r8` | 247 | 44 | 6724 | 6477 | 4871 | 4624 |
| `hp_scalar_b6_r8` | 247 | 44 | 6724 | 6477 | 4871 | 4624 |
| `hp_e8_b6_r8` | 247 | 44 | 7458 | 7211 | 4707 | 4460 |
| `existing_e8_b7_r8` | 117 | 19 | 4423 | 4306 | 2939 | 2822 |
| `hp_scalar_b6_r9` | 148 | 26 | 4456 | 4308 | 2973 | 2825 |
| `existing_e8_b8_r8` | 64 | 15 | 2644 | 2580 | 1645 | 1581 |
| `hp_scalar_b6_r10` | 63 | 14 | 2665 | 2602 | 1693 | 1630 |
| `hp_scalar_b8_r8` | 64 | 15 | 2644 | 2580 | 1645 | 1581 |
| `hp_e8_b6_r10` | 63 | 11 | 3131 | 3068 | 1620 | 1557 |
| `hp_scalar_b7_r10` | 30 | 5 | 1481 | 1451 | 908 | 878 |
| `hp_scalar_b6_r12` | 23 | 7 | 818 | 795 | 511 | 488 |
| `hp_e8_b6_r12` | 14 | 5 | 971 | 957 | 488 | 474 |
| `hp_scalar_b6_r14` | 5 | 0 | 290 | 285 | 219 | 214 |
| `hp_e8_b6_r14` | 2 | 0 | 317 | 315 | 211 | 209 |
| `hp_scalar_b6_r16` | 0 | 0 | 143 | 143 | 120 | 120 |
| `hp_e8_b6_r16` | 0 | 0 | 157 | 157 | 118 | 118 |

## Per-corpus results

| corpus | queries | best order (scale) | best order (+f16) | best order (+f32) |
| --- | ---: | --- | --- | --- |
| 20newsgroups | 4,200 | `hp_scalar_b6_r16` @ 181 B (97.48%) | `hp_e8_b6_r16` @ 184 B (97.64%) | `hp_e8_b6_r16` @ 186 B (97.64%) |
| digits | 900 | `hp_scalar_b6_r16` @ 181 B (98.11%) | `hp_scalar_b6_r16` @ 183 B (98.89%) | `hp_scalar_b6_r16` @ 185 B (98.89%) |
| repo-text | 1,200 | `hp_scalar_b6_r16` @ 181 B (99.83%) | `hp_scalar_b6_r16` @ 183 B (99.92%) | `hp_scalar_b6_r16` @ 185 B (99.92%) |
| synthetic | 4,500 | `hp_scalar_b6_r16` @ 181 B (99.60%) | `hp_e8_b6_r16` @ 184 B (99.84%) | `hp_e8_b6_r16` @ 186 B (99.84%) |

## Corpus details

- **20newsgroups**: 20 Newsgroups TF-IDF LSA 64D, zero-norm rows removed; full documents 10,986; folds 5000 train/1400 queries, 5000 train/1400 queries, 5000 train/1400 queries; top-10 boundary margin p1/p50/p95 = 8.748e-05/7.308e-03/3.404e-02; queries with margin < 1e-3: 408/4200; corpus hash `51336c1aa79e...`.
- **digits**: sklearn digits standardized 64D; disjoint query folds; full documents 1,797; folds 1197 train/300 queries, 1197 train/300 queries, 1197 train/300 queries; top-10 boundary margin p1/p50/p95 = 4.537e-03/4.954e-01/3.022e+00; queries with margin < 1e-3: 2/900; corpus hash `1a19e7d594dd...`.
- **repo-text**: repository Markdown TF-IDF + 64D SVD; per-fold embedding; full documents 1,932; folds 800 train/400 queries, 800 train/400 queries, 800 train/400 queries; top-10 boundary margin p1/p50/p95 = 1.490e-04/1.926e-02/9.853e-02; queries with margin < 1e-3: 60/1200; corpus hash `ac985d7351e4...`.
- **synthetic**: 16-cluster Gaussian control, shared train, disjoint query folds; full documents 8,500; folds 4000 train/1500 queries, 4000 train/1500 queries, 4000 train/1500 queries; top-10 boundary margin p1/p50/p95 = 9.489e-04/4.378e-02/1.921e-01; queries with margin < 1e-3: 52/4500; corpus hash `2062fdd52817...`.

## Caveats

- Bounds certify code-distance and top-k order only for unquantized queries and exhaustive flat scans. Approximate index probe errors (for example e8pq/e8ivf candidate pruning) are not covered.
- Certification uses strict interval separation. Exact ties, duplicate distances, and arbitrarily tiny gaps are flagged as near-ties; stable tie order is not used in the proof.
- The E8 lattice residual scale bound uses a conservative 3-per-block squared error allowance rather than the invalid naive covering-radius bound sqrt(n_blocks)*scale. Clipping plus odd-sum parity repair can raise one 8D block's squared error to about 3*scale^2.
- Stored float16 and float32 error norms are hypothetical per-vector metadata (+2/+4 bytes) evaluated by this prototype. Existing lanes, defaults, codecs, and snapshot formats are unchanged; fit metadata (base center/scale) is excluded from bytes as in T272/T275.
- Stored norms are rounded upward to remain valid upper bounds, so stored_f16 and stored_f32 certification can be slightly below an optimistic exact-norm estimate. Float16 overflow produces infinity and non-finite scales/decoded rows are rejected rather than certified.
- The distance error bound uses a 4096*eps float64 rounding allowance. It assumes finite stored scales and decoded vectors and faithful IEEE float64 evaluation of squared L2 distances.
- Corpora, folds, and loaders are shared with T272/T275. T272 used 10,985 non-zero 20 Newsgroups rows and 1,912 repo-text chunks; this run uses the current loader counts shown in Corpus details (10,986 and 1,932). Repository Markdown is read from the working tree, including labs/TASKS.md, but each paragraph is capped at 900 characters; the T276 task row falls beyond that cap inside the large TASKS table, so it does not change the chunk set. All configs in this receipt share the same current folds and truth.
- 20 Newsgroups and repository-text embeddings are 64D TF-IDF/SVD LSA representations, not neural embeddings; results should be rechecked on target embeddings.
- Pooled rates mix four corpora with different difficulty and embedding types; use the per-corpus results when reasoning about one target workload.
- These are measurements on fixed finite holdouts, not a universal guarantee on unseen corpora. A certificate is per-query given the codec and scale assumptions; a flagged query is not known to be wrong, only unproven.
- Timings are single-run indicative measurements on the shared runner, not production latency claims.

## Reproduce

```bash
PYTHONPATH=. python3 experiments/error_bound_certification.py
PYTHONPATH=. python3 -m pytest -q tests/test_error_bound_core.py tests/test_error_bound_certification.py
```
