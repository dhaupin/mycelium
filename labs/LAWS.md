# LAWS

Empirical regularities. Every entry names its data, parameters, and command.
These are observations, not theorems.

## L1 - D4 4D index: ~10% candidates at 99.7% recall

Data: synthetic clustered 4D, 20k vectors, 300 queries, `seed=7`.
Command: `python -m experiments.d4_store`.

| probes | recall@10 | candidates | fraction | ms/query |
| --- | --- | --- | --- | --- |
| 0.0 | 26.4% | 16 | 0.08% | 0.04 |
| 1.5 | 86.8% | 364 | 1.8% | 0.16 |
| 2.5 | 99.7% | 1,758 | 8.8% | 0.47 |

Brute force: 1.47 ms/query. The candidate fraction stays near 10% from 20k to
400k vectors, and the speedup stays 2-3x.

## L2 - ADC beats block voting

Data: synthetic clustered 64D, 10k vectors, 16 blocks, 200 queries.
Command: `python -m experiments.d4_store`.

| mode | recall@10 | candidates | fraction |
| --- | --- | --- | --- |
| ADC, 100 | 80.7% | 100 | 1.0% |
| ADC, 300 | 96.0% | 300 | 3.0% |
| block voting, 300 | 30.9% | 8,321 | 83.2% |

Voting shortlists most of the data and still loses recall. Use ADC + exact
rerank.

## L3 - Compression

- Variable-length affine D4 keys: 151 bits/vector versus 2048 bits for 64D
  float32, about 13.5x (synthetic); 131 bits and 15.6x on real LSA embeddings.
- Packed fixed-width 6-bit coordinates: 16 blocks x 4 coords x 6 bits = 384
  bits = 48 bytes, about 5.3x versus float32, with O(1) random access.
- Packed 8-bit: 64 bytes, 4.0x, reconstruction MSE 0.0001 on real data.

Variable-length keys compress more but are coarser and not fixed-width; packed
codes are larger but cache-friendly and more accurate at the same nominal bits.

## L4 - D4 versus Z4

At equal point density, D4's normalized second moment is about 8.6% lower than
Z4's. Raw MSE is not comparable because D4 has covolume 2. See THEOREMS D4-5.

## L5 - Quantization merge rate

20,000 quantized 4D vectors produced 19,967 unique integer keys (mean bucket
1.002, max bucket 2). Quantization merges few distinct cells at this density.

## L6 - Real embeddings (20 Newsgroups LSA)

Data: 11,314 documents, TF-IDF -> SVD 64D; 8,000 train, 300 queries, seed 7.
Command: `python -m experiments.d4_real`.

4D index on PCA-4 (14.6% variance), brute force 0.54 ms/query:

| probes | recall@10 | candidates | fraction | ms/query |
| --- | --- | --- | --- | --- |
| 0.0 | 64.4% | 150 | 1.9% | 0.05 |
| 1.5 | 96.4% | 1,716 | 21.5% | 0.31 |
| 2.5 | 96.5% | 4,450 | 55.6% | 0.78 |

64D D4-PQ (affine), brute force 0.92 ms/query:

| mode | recall@10 | candidates | fraction | ms/query |
| --- | --- | --- | --- | --- |
| ADC, 100 | 96.0% | 100 | 1.25% | 1.02 |
| ADC, 300 | 97.1% | 300 | 3.75% | 1.18 |

Real data is less clustered than the synthetic set: the 4D index needs ~21%
candidates for 96% recall, versus ~9% on synthetic clusters.

## L7 - Affine normalization is required on real embeddings

Raw D4-PQ on the real 64D embeddings produced a mean code length of 0.1 bits
and 5% recall@10. The LSA coordinates were small enough that every block
quantized to the same lattice cell. Fitting a per-block center and scalar
scale before quantizing fixed it: mean code 131 bits, 15.6x compression, 97.1%
recall@10 at 300 candidates.

Packed 6-bit codes fit the same affine transform and reach MSE 0.0025 (versus
0.098 for the unit-scale variable-length code). The difference is scale: 6
bits/coordinate covers a finer lattice than the ~2 bits/coordinate that the
unit-scale code uses. Larger codes, lower error; choose by the memory budget.

## Caveats

- All numbers are pure Python/numpy on one core; absolute timings are not
  competitive with a compiled index. Compare ratios, not milliseconds.
- Synthetic clustered data is friendly. L6 is the real-data check; use it for
  claims about embedding workloads, and treat synthetic numbers as an upper
  bound.
- LSA is a classic text embedding, not a modern neural embedding. Add a neural
  set before generalizing.
