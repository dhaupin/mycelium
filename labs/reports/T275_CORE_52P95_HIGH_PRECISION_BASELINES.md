# T275-CORE-52P95 - High-precision scalar baselines

Schema: `mycelium-high-precision-baselines@1`  
Task key: `T275-CORE-52P95`  
Generated: 2026-12-20T04:55:32.237583+00:00  
Command: `PYTHONPATH=. python3 experiments/high_precision_baselines.py`  
Elapsed: 94.28 s

## Question

Can a simpler direct code (block-scaled 12/14/16-bit integer or half-precision float) match the exact ordered top-10 of the residual-E8 high-recall ladder at fewer bytes than q6r16 (181/182 B), or reach zero missed top-10 partners at fewer bytes than q6r10 (133/134 B)?

## Method

- Same corpora, disjoint query folds, exact squared-L2 truth, stable tie order, and residual-E8 reference codecs as T272: 20 Newsgroups LSA 64D, standardized sklearn digits 64D, repository Markdown TF-IDF/SVD 64D, and a 16-cluster Gaussian control. Each config sees 10,800 unique queries pooled across the four corpora and three folds.
- Simple baselines: IEEE float16 (128 B); per-dimension min/max uniform scalar with fit metadata amortized (T266 style); signed per-vector max-abs and per-block (16D/8D) max-abs integer codes at 12/14/16 bits with float32 scales; and unsigned per-8D affine min+step integer codes at 12/14/16 bits with two float32 values per block. Payload bytes are exact packed sizes plus per-block metadata.
- Reference ladder: shipped `packed-residual-e8` default q6r5 and `packed-residual-e8-hp` / `packed-residual-e8-e8` at q6r10, q6r12, q6r14, and q6r16.
- Metrics: recall@1, set recall@10, zero-miss queries (all ten true top-10 rows present), exact ordered top-10 equality, missed queries with Clopper-Pearson 95% upper bounds, reconstruction MSE, and single-run fit/encode/decode/search timings in milliseconds.

## Overall results

| config | family | bytes | recall@1 | recall@10 | zero-miss | missed q (95% upper) | exact order | exact fail (95% upper) | MSE |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `e8_default_b6_r5` | residual_reference | 93 | 0.995185 | 0.996565 | 10429/10800 | 371 (3.796e-02) | 8897/10800 | 1.835e-01 | 9.611e-04 |
| `global_uniform_b12` | scalar_global_uniform | 96 | 0.998889 | 0.999389 | 10734/10800 | 66 (7.768e-03) | 10386/10800 | 4.213e-02 | 1.212e-06 |
| `sym_vec_b12` | scalar_block_symmetric | 100 | 0.998796 | 0.999454 | 10741/10800 | 59 (7.041e-03) | 10458/10800 | 3.514e-02 | 2.215e-06 |
| `global_uniform_b14` | scalar_global_uniform | 112 | 0.999352 | 0.999806 | 10779/10800 | 21 (2.971e-03) | 10695/10800 | 1.176e-02 | 7.722e-08 |
| `sym_blk16_b12` | scalar_block_symmetric | 112 | 0.999444 | 0.999639 | 10761/10800 | 39 (4.933e-03) | 10577/10800 | 2.351e-02 | 9.760e-07 |
| `sym_vec_b14` | scalar_block_symmetric | 116 | 0.999537 | 0.999898 | 10789/10800 | 11 (1.822e-03) | 10714/10800 | 9.825e-03 | 1.327e-07 |
| `float16` | float | 128 | 0.999444 | 0.999796 | 10778/10800 | 22 (3.082e-03) | 10606/10800 | 2.065e-02 | 3.596e-07 |
| `global_uniform_b16` | scalar_global_uniform | 128 | 1.000000 | 0.999963 | 10796/10800 | 4 (9.480e-04) | 10773/10800 | 3.635e-03 | 4.772e-09 |
| `sym_blk16_b14` | scalar_block_symmetric | 128 | 0.999815 | 0.999926 | 10792/10800 | 8 (1.459e-03) | 10742/10800 | 6.937e-03 | 5.997e-08 |
| `sym_blk8_b12` | scalar_block_symmetric | 128 | 0.999537 | 0.999806 | 10779/10800 | 21 (2.971e-03) | 10625/10800 | 1.877e-02 | 6.425e-07 |
| `sym_vec_b16` | scalar_block_symmetric | 132 | 1.000000 | 0.999954 | 10795/10800 | 5 (1.080e-03) | 10777/10800 | 3.194e-03 | 8.475e-09 |
| `e8_hp_b6_r10` | residual_reference | 133 | 1.000000 | 0.999870 | 10786/10800 | 14 (2.174e-03) | 10737/10800 | 7.457e-03 | 8.283e-07 |
| `e8_e8_b6_r10` | residual_reference | 134 | 0.999815 | 0.999898 | 10789/10800 | 11 (1.822e-03) | 10737/10800 | 7.457e-03 | 7.769e-07 |
| `sym_blk16_b16` | scalar_block_symmetric | 144 | 1.000000 | 0.999981 | 10798/10800 | 2 (6.688e-04) | 10781/10800 | 2.746e-03 | 3.629e-09 |
| `sym_blk8_b14` | scalar_block_symmetric | 144 | 0.999630 | 0.999926 | 10792/10800 | 8 (1.459e-03) | 10744/10800 | 6.728e-03 | 3.949e-08 |
| `e8_hp_b6_r12` | residual_reference | 149 | 1.000000 | 0.999935 | 10793/10800 | 7 (1.335e-03) | 10777/10800 | 3.194e-03 | 5.079e-08 |
| `e8_e8_b6_r12` | residual_reference | 150 | 1.000000 | 0.999954 | 10795/10800 | 5 (1.080e-03) | 10786/10800 | 2.174e-03 | 4.800e-08 |
| `affine_blk8_b12` | scalar_block_affine | 160 | 0.999444 | 0.999769 | 10775/10800 | 25 (3.415e-03) | 10656/10800 | 1.568e-02 | 2.916e-07 |
| `sym_blk8_b16` | scalar_block_symmetric | 160 | 1.000000 | 0.999991 | 10799/10800 | 1 (5.158e-04) | 10787/10800 | 2.057e-03 | 2.383e-09 |
| `e8_hp_b6_r14` | residual_reference | 165 | 1.000000 | 1.000000 | 10800/10800 | 0 (3.415e-04) | 10795/10800 | 1.080e-03 | 3.172e-09 |
| `e8_e8_b6_r14` | residual_reference | 166 | 1.000000 | 1.000000 | 10800/10800 | 0 (3.415e-04) | 10798/10800 | 6.688e-04 | 3.026e-09 |
| `affine_blk8_b14` | scalar_block_affine | 176 | 0.999907 | 0.999954 | 10795/10800 | 5 (1.080e-03) | 10767/10800 | 4.288e-03 | 1.830e-08 |
| `e8_hp_b6_r16` | residual_reference | 181 | 1.000000 | 1.000000 | 10800/10800 | 0 (3.415e-04) | 10800/10800 | 3.415e-04 | 2.021e-10 |
| `e8_e8_b6_r16` | residual_reference | 182 | 1.000000 | 1.000000 | 10800/10800 | 0 (3.415e-04) | 10800/10800 | 3.415e-04 | 1.884e-10 |
| `affine_blk8_b16` | scalar_block_affine | 192 | 1.000000 | 1.000000 | 10800/10800 | 0 (3.415e-04) | 10791/10800 | 1.581e-03 | 1.163e-09 |

## Findings

- Smallest simple baseline with zero missed top-10 partners: `affine_blk8_b16` at 192 B; residual-E8 reference: `e8_hp_b6_r14` at 165 B.
- Smallest simple baseline with exact ordered top-10 on all pooled queries: none; residual-E8 reference: `e8_hp_b6_r16` at 181 B.
- No simple baseline matched the exact ordered top-10 on all pooled queries; no scalar or half-precision row reaches the residual q6r16 exact-order shelf.
- Float16 (128 B): 22/10800 queries missed at least one top-10 partner and 194/10800 exact-order failures.
- Best simple baseline by missed queries at or below the residual zero-miss size (165 B): `sym_blk8_b16` at 160 B with 1 missed query and 13 exact-order failures.
- Best simple baseline by exact-order failures at or below the residual exact-order size (181 B): `sym_blk8_b16` at 160 B with 13 exact-order failures and 1 missed query.
- Smallest zero-miss configuration across all families: `e8_hp_b6_r14` at 165 B.

### Per-family frontier

| family | minimal zero-miss | minimal exact order | zero-miss configs | exact-order configs |
| --- | --- | --- | ---: | ---: |
| float | none | none | 0 | 0 |
| residual_reference | `e8_hp_b6_r14` at 165 B | `e8_hp_b6_r16` at 181 B | 4 | 2 |
| scalar_block_affine | `affine_blk8_b16` at 192 B | none | 1 | 0 |
| scalar_block_symmetric | none | none | 0 | 0 |
| scalar_global_uniform | none | none | 0 | 0 |

### Per-corpus frontier

| corpus | queries | simple zero-miss | simple exact order | residual zero-miss | residual exact order |
| --- | ---: | --- | --- | --- | --- |
| 20newsgroups | 4200 | `affine_blk8_b16` at 192 B | none | `e8_hp_b6_r14` at 165 B | `e8_hp_b6_r14` at 165 B |
| digits | 900 | `sym_vec_b14` at 116 B | `sym_vec_b16` at 132 B | `e8_hp_b6_r14` at 165 B | `e8_e8_b6_r14` at 166 B |
| repo-text | 1200 | `global_uniform_b16` at 128 B | `affine_blk8_b16` at 192 B | `e8_hp_b6_r10` at 133 B | `e8_hp_b6_r12` at 149 B |
| synthetic | 4500 | `sym_blk16_b16` at 144 B | none | `e8_hp_b6_r14` at 165 B | `e8_hp_b6_r16` at 181 B |

## Corpus details

- **20newsgroups**: 20 Newsgroups TF-IDF LSA 64D, zero-norm rows removed; full documents 10,986; folds 5000 train/1400 queries, 5000 train/1400 queries, 5000 train/1400 queries; corpus hash `51336c1aa79e...`.
- **digits**: sklearn digits standardized 64D; disjoint query folds; full documents 1,797; folds 1197 train/300 queries, 1197 train/300 queries, 1197 train/300 queries; corpus hash `1a19e7d594dd...`.
- **repo-text**: repository Markdown TF-IDF + 64D SVD; per-fold embedding; full documents 1,932; folds 800 train/400 queries, 800 train/400 queries, 800 train/400 queries; corpus hash `ac985d7351e4...`.
- **synthetic**: 16-cluster Gaussian control, shared train, disjoint query folds; full documents 8,500; folds 4000 train/1500 queries, 4000 train/1500 queries, 4000 train/1500 queries; corpus hash `2062fdd52817...`.

## Config layout

| config | family | representation | bits | block | payload B | fit metadata B | bytes/vector |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `float16` | float | float | 16 | n/a | - | - | 128 |
| `global_uniform_b12` | scalar_global_uniform | global_uniform | 12 | per-dim fit | 96 | 512 | 96 |
| `global_uniform_b14` | scalar_global_uniform | global_uniform | 14 | per-dim fit | 112 | 512 | 112 |
| `global_uniform_b16` | scalar_global_uniform | global_uniform | 16 | per-dim fit | 128 | 512 | 128 |
| `sym_vec_b12` | scalar_block_symmetric | sym_block | 12 | vector | 96 | - | 100 |
| `sym_vec_b14` | scalar_block_symmetric | sym_block | 14 | vector | 112 | - | 116 |
| `sym_vec_b16` | scalar_block_symmetric | sym_block | 16 | vector | 128 | - | 132 |
| `sym_blk16_b12` | scalar_block_symmetric | sym_block | 12 | 16 | 96 | - | 112 |
| `sym_blk16_b14` | scalar_block_symmetric | sym_block | 14 | 16 | 112 | - | 128 |
| `sym_blk16_b16` | scalar_block_symmetric | sym_block | 16 | 16 | 128 | - | 144 |
| `sym_blk8_b12` | scalar_block_symmetric | sym_block | 12 | 8 | 96 | - | 128 |
| `sym_blk8_b14` | scalar_block_symmetric | sym_block | 14 | 8 | 112 | - | 144 |
| `sym_blk8_b16` | scalar_block_symmetric | sym_block | 16 | 8 | 128 | - | 160 |
| `affine_blk8_b12` | scalar_block_affine | affine_block | 12 | 8 | 96 | - | 160 |
| `affine_blk8_b14` | scalar_block_affine | affine_block | 14 | 8 | 112 | - | 176 |
| `affine_blk8_b16` | scalar_block_affine | affine_block | 16 | 8 | 128 | - | 192 |
| `e8_default_b6_r5` | residual_reference | residual_e8 | 5 | E8 blocks | - | - | 93 |
| `e8_hp_b6_r10` | residual_reference | residual_e8 | 10 | E8 blocks | - | - | 133 |
| `e8_e8_b6_r10` | residual_reference | residual_e8 | 10 | E8 blocks | - | - | 134 |
| `e8_hp_b6_r12` | residual_reference | residual_e8 | 12 | E8 blocks | - | - | 149 |
| `e8_e8_b6_r12` | residual_reference | residual_e8 | 12 | E8 blocks | - | - | 150 |
| `e8_hp_b6_r14` | residual_reference | residual_e8 | 14 | E8 blocks | - | - | 165 |
| `e8_e8_b6_r14` | residual_reference | residual_e8 | 14 | E8 blocks | - | - | 166 |
| `e8_hp_b6_r16` | residual_reference | residual_e8 | 16 | E8 blocks | - | - | 181 |
| `e8_e8_b6_r16` | residual_reference | residual_e8 | 16 | E8 blocks | - | - | 182 |

## Caveats

- Fixed finite holdouts cannot prove a one-in-a-trillion miss rate; zero misses on this query count only supports the listed 95% Clopper-Pearson upper bound.
- Exact inference of one-in-a-trillion misses would require on the order of 3.69e12 independent queries under the two-sided 95% zero-miss bound.
- Queries are unquantized; store paths that retain original vectors can rerank exactly. This study measures code-only ranking fidelity.
- Global uniform scalar rows report packed payload bytes; their per-dimension min/max fit metadata (512 B at 64D) is stored once per index and amortized over training rows (at most about 0.64 B/vector here).
- Block-scaled baselines store one float32 scale per block (symmetric) or two float32 values (affine); float16 scales and more complex block layouts were not tested in this run.
- The simple scalar codecs are prototype NumPy implementations in the harness, not product codecs or native kernels; timing fields are indicative single-run measurements on a shared 2-core runner.
- Top-k recall and exact order are not monotonic in precision: a wider code can move a near-tie boundary either way.
- Pooled rates mix four corpora with different difficulty and embedding types; use the per-corpus results when reasoning about one target workload.
- 20 Newsgroups and repository-text embeddings are 64D TF-IDF/SVD LSA representations, not neural embeddings; results should be rechecked on target embeddings.
- Repo-text folds are independently embedded with a fixed deterministic TF-IDF/SVD pipeline, so each fold is a separate embedding fit. The corpus is read from the repository Markdown working tree and includes labs/TASKS.md, so later documentation edits can change its hash and small counts; T272 used 1,912 chunks while this run used the current chunk set shown in Corpus details.
- T272 used 10,985 non-zero 20 Newsgroups rows; this run's current loader produced the row count shown in Corpus details. All T275 configurations share the exact same current corpora and folds, so comparisons within this receipt are exact, but absolute counts can differ slightly from T272.

## Reproduce

```bash
PYTHONPATH=. python3 experiments/high_precision_baselines.py
PYTHONPATH=. python3 -m pytest -q tests/test_high_precision_baselines.py
```
