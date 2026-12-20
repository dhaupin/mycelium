# T277-CORE-JB37J - High-recall Hadamard mixing and per-block widths

Schema: `mycelium-high-recall-mixing-widths@1`

Task key: `T277-CORE-JB37J`

Generated: 2026-12-20T07:00:57.368660+00:00

Command: `PYTHONPATH=. python3 experiments/high_recall_mixing_widths.py`

Elapsed: 284.92 s

## Question

Can the seeded Hadamard mixing transform improve the high-recall residual-E8 codecs at fixed bytes, and can an experiment-only per-block residual width prototype reach near-exact top-10 order with fewer average bytes than uniform 6+16 (181 B scalar / 182 B E8 residual)?

## Method

- Corpora and disjoint query folds follow T272: 20 Newsgroups LSA 64D, standardized sklearn digits 64D, repository Markdown TF-IDF/SVD 64D, and a 16-cluster Gaussian control. This receipt includes 20newsgroups, digits, repo-text, synthetic; each config/transform sees 10,800 pooled unique queries in this run. Truth uses exact squared L2 with stable tie order by training row index; queries stay unquantized.
- The same orthogonal transform is applied to training rows and queries before fit, encode, and search. Truth stays original-space exact squared L2; Hadamard inverse roundtrip error is recorded per corpus/transform in Corpus details.
- Transforms: `identity`, `hadamard-s1`, `hadamard-s7`, `hadamard-s42`, `hadamard-s123`.
- Uniform configs: shipped `packed-residual-e8-hp` (scalar residual) and `packed-residual-e8-e8` (E8 lattice residual), base 6 bits, residual bits 8/10/12/14/16. Fixed code bytes at 64D: 117/133/149/165/181 B and 118/134/150/166/182 B.
- Block-width prototype: 6-bit E8 base (49 B) plus one scalar residual per coordinate with a per-8D-block width from [8, 10, 12, 14, 16]; a 3-bit width header per block (3 B at 64D), one shared upward-rounded float32 scale (4 B), and `width_b` residual bytes per 8D block. Average code bytes = `base_nbytes + header_nbytes + scale_bytes + sum(width_b)`. Target average residual widths are 10/12/13/14/15 bits per coordinate; each vector chooses widths greedily to reduce the maximum block residual-to-range ratio within its bit target. This is an experiment-only prototype, not a product codec.
- Metrics: exact ordered top-10 equality, exact-order failures, missed queries (at least one true top-10 partner absent), set recall@10, recall@1, reconstruction MSE, reconstruction error norm, and average/min/max code bytes. Timings are single-run indicative measurements.

## Results

### Hadamard effect on uniform high-recall codecs

| config | code B | identity fail | identity missed | best transform | best fail | best missed | improved/equal/worse seeds | MSE improved seeds |
| --- | ---: | ---: | ---: | --- | ---: | ---: | --- | --- |
| `hp_scalar_b6_r8` | 117 | 247 | 44 | `hadamard-s7` | 151 | 20 | 4/0/0 | 4/4 |
| `hp_scalar_b6_r10` | 133 | 63 | 14 | `hadamard-s7` | 31 | 3 | 4/0/0 | 4/4 |
| `hp_scalar_b6_r12` | 149 | 23 | 7 | `hadamard-s7` | 5 | 0 | 4/0/0 | 4/4 |
| `hp_scalar_b6_r14` | 165 | 5 | 0 | `hadamard-s123` | 1 | 0 | 4/0/0 | 4/4 |
| `hp_scalar_b6_r16` | 181 | 0 | 0 | `hadamard-s1` | 0 | 0 | 0/1/3 | 4/4 |
| `hp_e8_b6_r8` | 118 | 247 | 44 | `hadamard-s7` | 149 | 19 | 4/0/0 | 4/4 |
| `hp_e8_b6_r10` | 134 | 63 | 11 | `hadamard-s123` | 41 | 5 | 4/0/0 | 4/4 |
| `hp_e8_b6_r12` | 150 | 14 | 5 | `hadamard-s1` | 8 | 1 | 4/0/0 | 4/4 |
| `hp_e8_b6_r14` | 166 | 2 | 0 | `hadamard-s123` | 0 | 0 | 3/0/1 | 4/4 |
| `hp_e8_b6_r16` | 182 | 0 | 0 | `identity` | 0 | 0 | 0/0/4 | 4/4 |

### Block-width prototype

| config | target avg bits | transform | mean B | min/max B | exact order | exact fail | missed | MSE | scalar r16 fail | E8 r16 fail |
| --- | ---: | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `block_scalar_b6_avg10` | 10 | `hadamard-s7` | 136 | 136/136 | 10769/10800 | 31 | 3 | 8.560e-08 | 2 | 2 |
| `block_scalar_b6_avg10` | 10 | `hadamard-s42` | 136 | 136/136 | 10761/10800 | 39 | 7 | 9.176e-08 | 1 | 1 |
| `block_scalar_b6_avg10` | 10 | `hadamard-s123` | 136 | 136/136 | 10753/10800 | 47 | 8 | 8.228e-08 | 1 | 1 |
| `block_scalar_b6_avg10` | 10 | `hadamard-s1` | 136 | 136/136 | 10751/10800 | 49 | 6 | 7.363e-08 | 0 | 1 |
| `block_scalar_b6_avg10` | 10 | `identity` | 136 | 136/136 | 10749/10800 | 51 | 10 | 5.323e-07 | 0 | 0 |
| `block_scalar_b6_avg12` | 12 | `hadamard-s7` | 152 | 152/152 | 10795/10800 | 5 | 0 | 5.356e-09 | 2 | 2 |
| `block_scalar_b6_avg12` | 12 | `hadamard-s123` | 152 | 152/152 | 10791/10800 | 9 | 3 | 5.130e-09 | 1 | 1 |
| `block_scalar_b6_avg12` | 12 | `hadamard-s1` | 152 | 152/152 | 10789/10800 | 11 | 1 | 4.573e-09 | 0 | 1 |
| `block_scalar_b6_avg12` | 12 | `hadamard-s42` | 152 | 152/152 | 10788/10800 | 12 | 1 | 5.735e-09 | 1 | 1 |
| `block_scalar_b6_avg12` | 12 | `identity` | 152 | 152/152 | 10779/10800 | 21 | 5 | 3.290e-08 | 0 | 0 |
| `block_scalar_b6_avg13` | 13 | `hadamard-s123` | 160 | 160/160 | 10797/10800 | 3 | 1 | 2.296e-09 | 1 | 1 |
| `block_scalar_b6_avg13` | 13 | `hadamard-s42` | 160 | 160/160 | 10794/10800 | 6 | 0 | 2.473e-09 | 1 | 1 |
| `block_scalar_b6_avg13` | 13 | `hadamard-s7` | 160 | 160/160 | 10793/10800 | 7 | 0 | 2.536e-09 | 2 | 2 |
| `block_scalar_b6_avg13` | 13 | `hadamard-s1` | 160 | 160/160 | 10793/10800 | 7 | 1 | 2.422e-09 | 0 | 1 |
| `block_scalar_b6_avg13` | 13 | `identity` | 160 | 160/160 | 10785/10800 | 15 | 3 | 7.138e-09 | 0 | 0 |
| `block_scalar_b6_avg14` | 14 | `hadamard-s123` | 168 | 168/168 | 10799/10800 | 1 | 0 | 3.201e-10 | 1 | 1 |
| `block_scalar_b6_avg14` | 14 | `hadamard-s42` | 168 | 168/168 | 10799/10800 | 1 | 0 | 3.564e-10 | 1 | 1 |
| `block_scalar_b6_avg14` | 14 | `hadamard-s7` | 168 | 168/168 | 10798/10800 | 2 | 1 | 3.348e-10 | 2 | 2 |
| `block_scalar_b6_avg14` | 14 | `hadamard-s1` | 168 | 168/168 | 10796/10800 | 4 | 0 | 2.857e-10 | 0 | 1 |
| `block_scalar_b6_avg14` | 14 | `identity` | 168 | 168/168 | 10796/10800 | 4 | 1 | 2.037e-09 | 0 | 0 |
| `block_scalar_b6_avg15` | 15 | `hadamard-s123` | 176 | 176/176 | 10799/10800 | 1 | 0 | 1.426e-10 | 1 | 1 |
| `block_scalar_b6_avg15` | 15 | `hadamard-s1` | 176 | 176/176 | 10798/10800 | 2 | 0 | 1.514e-10 | 0 | 1 |
| `block_scalar_b6_avg15` | 15 | `hadamard-s42` | 176 | 176/176 | 10798/10800 | 2 | 0 | 1.542e-10 | 1 | 1 |
| `block_scalar_b6_avg15` | 15 | `hadamard-s7` | 176 | 176/176 | 10797/10800 | 3 | 0 | 1.584e-10 | 2 | 2 |
| `block_scalar_b6_avg15` | 15 | `identity` | 176 | 176/176 | 10797/10800 | 3 | 0 | 4.496e-10 | 0 | 0 |

### Byte and accuracy frontier

- Overall smallest bytes with zero missed top-10 queries: `hp_scalar_b6_r12` [hadamard-s7] at 149 B.
- Overall smallest bytes with exact ordered top-10 on all queries: `hp_e8_b6_r14` [hadamard-s123] at 166 B.
- Overall smallest bytes with >=99.9% exact ordered top-10: `hp_scalar_b6_r12` [hadamard-s7] at 149 B; >=99.99%: `hp_scalar_b6_r14` [hadamard-s123] at 165 B.
- Block-width prototype smallest mean bytes: zero missed: `block_scalar_b6_avg12` [hadamard-s7] at 152 B; exact ordered: none; >=99.9% exact ordered: `block_scalar_b6_avg12` [hadamard-s7] at 152 B.

| scope | exact-order shelf (bytes, config, transform) | exact failures | missed | mean bytes |
| --- | --- | ---: | ---: | ---: |
| overall | `hp_scalar_b6_r8` / `hadamard-s7` | 151 | 20 | 117 |
| overall | `hp_e8_b6_r8` / `hadamard-s7` | 149 | 19 | 118 |
| overall | `hp_scalar_b6_r10` / `hadamard-s7` | 31 | 3 | 133 |
| overall | `hp_scalar_b6_r12` / `hadamard-s7` | 5 | 0 | 149 |
| overall | `block_scalar_b6_avg13` / `hadamard-s123` | 3 | 1 | 160 |
| overall | `hp_scalar_b6_r14` / `hadamard-s123` | 1 | 0 | 165 |
| overall | `hp_e8_b6_r14` / `hadamard-s123` | 0 | 0 | 166 |

### Per-corpus summary

| corpus | queries | best identity | best Hadamard | best block-width | block exact-order min B |
| --- | ---: | --- | --- | --- | --- |
| 20newsgroups | 4,200 | `hp_scalar_b6_r14` at 165 B | `hp_scalar_b6_r12` [hadamard-s7] at 149 B | `block_scalar_b6_avg12` [hadamard-s7] at 152 B | `block_scalar_b6_avg12` [hadamard-s7] at 152 B |
| digits | 900 | `hp_e8_b6_r14` at 166 B | `hp_scalar_b6_r14` [hadamard-s42] at 165 B | `block_scalar_b6_avg14` [hadamard-s42] at 168 B | `block_scalar_b6_avg14` [hadamard-s42] at 168 B |
| repo-text | 1,200 | `hp_scalar_b6_r12` at 149 B | `hp_scalar_b6_r10` [hadamard-s1] at 133 B | `block_scalar_b6_avg10` [hadamard-s1] at 136 B | `block_scalar_b6_avg10` [hadamard-s1] at 136 B |
| synthetic | 4,500 | `hp_scalar_b6_r16` at 181 B | `hp_scalar_b6_r14` [hadamard-s123] at 165 B | `block_scalar_b6_avg14` [hadamard-s123] at 168 B | `block_scalar_b6_avg14` [hadamard-s123] at 168 B |

## Findings

- Uniform high-recall configs: at least one Hadamard seed reduced exact-order failures on 8 of 10 configs; 1 had a seed tie identity; 1 had only worse seeds. 10 of 10 configs had at least one seed with lower MSE than identity.
- Hadamard seeds increased exact-order failures on at least one seed for 3 configs: `hp_e8_b6_r14`, `hp_e8_b6_r16`, `hp_scalar_b6_r16`. No single seed wins everywhere.
- `hp_e8_b6_r10`: best seed `hadamard-s123` cut exact-order failures 63 -> 41 (-22); improved seeds: hadamard-s1, hadamard-s123, hadamard-s42, hadamard-s7.
- `hp_e8_b6_r12`: best seed `hadamard-s1` cut exact-order failures 14 -> 8 (-6); improved seeds: hadamard-s1, hadamard-s123, hadamard-s42, hadamard-s7.
- `hp_e8_b6_r14`: best seed `hadamard-s123` cut exact-order failures 2 -> 0 (-2); improved seeds: hadamard-s123, hadamard-s42, hadamard-s7.
- `hp_e8_b6_r8`: best seed `hadamard-s7` cut exact-order failures 247 -> 149 (-98); improved seeds: hadamard-s1, hadamard-s123, hadamard-s42, hadamard-s7.
- `hp_scalar_b6_r10`: best seed `hadamard-s7` cut exact-order failures 63 -> 31 (-32); improved seeds: hadamard-s1, hadamard-s123, hadamard-s42, hadamard-s7.
- `hp_scalar_b6_r12`: best seed `hadamard-s7` cut exact-order failures 23 -> 5 (-18); improved seeds: hadamard-s1, hadamard-s123, hadamard-s42, hadamard-s7.
- `hp_scalar_b6_r14`: best seed `hadamard-s123` cut exact-order failures 5 -> 1 (-4); improved seeds: hadamard-s1, hadamard-s123, hadamard-s42, hadamard-s7.
- `hp_scalar_b6_r8`: best seed `hadamard-s7` cut exact-order failures 247 -> 151 (-96); improved seeds: hadamard-s1, hadamard-s123, hadamard-s42, hadamard-s7.
- Block-width prototype minimal mean bytes: zero missed `block_scalar_b6_avg12` [hadamard-s7] at 152 B; overall exact ordered none; >=99.9% exact ordered `block_scalar_b6_avg12` [hadamard-s7] at 152 B.
- Block-width comparison (uniform r16 reference bytes: scalar 181 B, E8 182 B): beats uniform r16 bytes with zero missed queries: yes; with exact ordered top-10: no; with >=99.9% exact order: yes.
- Block-width vs uniform ladder at matched thresholds:
  - exact ordered top-10: block-width none; best uniform `hp_e8_b6_r14` [hadamard-s123] at 166 B (0 fail, 0 missed).
  - zero missed queries: block-width `block_scalar_b6_avg12` [hadamard-s7] at 152 B (5 fail, 0 missed); best uniform `hp_scalar_b6_r12` [hadamard-s7] at 149 B (5 fail, 0 missed).
  - >=99.9% exact order: block-width `block_scalar_b6_avg12` [hadamard-s7] at 152 B (5 fail, 0 missed); best uniform `hp_scalar_b6_r12` [hadamard-s7] at 149 B (5 fail, 0 missed).
  - >=99.99% exact order: block-width `block_scalar_b6_avg14` [hadamard-s123] at 168 B (1 fail, 0 missed); best uniform `hp_scalar_b6_r14` [hadamard-s123] at 165 B (1 fail, 0 missed).
- Best overall row by exact order and bytes: `hp_e8_b6_r14` / `hadamard-s123` at 166 B with 0 exact-order failures and 0 missed queries.

## Corpus details

- **20newsgroups**: 20 Newsgroups TF-IDF LSA 64D, zero-norm rows removed; full documents 10,986; folds 5000 train/1400 queries, 5000 train/1400 queries, 5000 train/1400 queries; corpus hash `51336c1aa79e...`; transform inverse max abs error: `hadamard-s1` 0.00e+00, `hadamard-s123` 0.00e+00, `hadamard-s42` 0.00e+00, `hadamard-s7` 0.00e+00, `identity` 0.00e+00.
- **digits**: sklearn digits standardized 64D; disjoint query folds; full documents 1,797; folds 1197 train/300 queries, 1197 train/300 queries, 1197 train/300 queries; corpus hash `1a19e7d594dd...`; transform inverse max abs error: `hadamard-s1` 4.00e-15, `hadamard-s123` 7.00e-15, `hadamard-s42` 4.00e-15, `hadamard-s7` 4.00e-15, `identity` 0.00e+00.
- **repo-text**: repository Markdown TF-IDF + 64D SVD; per-fold embedding; full documents 1,932; folds 800 train/400 queries, 800 train/400 queries, 800 train/400 queries; corpus hash `ac985d7351e4...`; transform inverse max abs error: `hadamard-s1` 0.00e+00, `hadamard-s123` 0.00e+00, `hadamard-s42` 0.00e+00, `hadamard-s7` 0.00e+00, `identity` 0.00e+00.
- **synthetic**: 16-cluster Gaussian control, shared train, disjoint query folds; full documents 8,500; folds 4000 train/1500 queries, 4000 train/1500 queries, 4000 train/1500 queries; corpus hash `2062fdd52817...`; transform inverse max abs error: `hadamard-s1` 0.00e+00, `hadamard-s123` 0.00e+00, `hadamard-s42` 0.00e+00, `hadamard-s7` 0.00e+00, `identity` 0.00e+00.

## Caveats

- The block-width lane is an experiment-only prototype in this harness with a scalar residual, a 3-bit width header per 8D block, one shared upward-rounded float32 scale per vector, and fixed 6-bit E8 base codes. It is not a product codec, has no native kernel, and does not change existing lanes, defaults, codecs, or snapshot formats.
- Block-width byte means are measured across encoded training rows per fold; per-vector code length varies with the chosen widths. Base E8 fit metadata (center/scale) is excluded from bytes, matching T272/T275.
- The prototype block-width allocator greedily reduces the maximum block residual-to-range ratio within each vector's bit target. Other rate-distortion allocators, per-block scales, odd bit widths, and E8 lattice residual block widths were not tested.
- Hadamard is an orthogonal seeded FWHT already in mycelium/store/transforms.py. The same transform is applied to training rows and queries; truth remains original-space exact squared L2. Inverse roundtrip error is recorded per corpus/transform.
- Queries are unquantized and search is an exhaustive flat scan. Approximate index probe errors (for example e8pq/e8ivf candidate pruning) are not covered.
- Finite holdouts cannot prove universal exactness or a one-in-a-trillion miss rate. Exact-order results depend on near-tie margins, and a wider code or a transform can move a near-tie boundary either way.
- Pooled rates mix four corpora with different difficulty and embedding types; use the per-corpus results when reasoning about one target workload.
- 20 Newsgroups and repository-text embeddings are 64D TF-IDF/SVD LSA representations, not neural embeddings; results should be rechecked on target embeddings.
- Corpora, folds, and loaders are shared with T272/T275/T276. T272 used 10,985 non-zero 20 Newsgroups rows and 1,912 repo-text chunks; this run uses the current loader counts shown in Corpus details. Repository Markdown is read from the working tree, including labs/TASKS.md, but each paragraph is capped at 900 characters; the T277 task row falls beyond that cap inside the large TASKS table, so it does not change the chunk set. All configs and transforms in this receipt share the same current folds and truth.
- Timings are single-run indicative measurements on the shared runner, not production latency claims.

## Reproduce

```bash
PYTHONPATH=. python3 experiments/high_recall_mixing_widths.py
PYTHONPATH=. python3 -m pytest -q tests/test_mixing_width_core.py tests/test_high_recall_mixing_widths.py
```
