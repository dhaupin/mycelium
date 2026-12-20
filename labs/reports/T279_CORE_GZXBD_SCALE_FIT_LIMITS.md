# T279 high-recall scale choice and fit precision limits

Schema: `mycelium-high-recall-scale-fit@1`

Task key: `T279-CORE-GZXBD`

Generated: 2026-12-20T08:47:19.078662+00:00

Command: `PYTHONPATH=/tmp/h5pylib:. python3 experiments/high_recall_scale_fit.py --sift /tmp/sift-128-euclidean.hdf5`

Elapsed: 157.44 s

## Question

Does residual scale choice (current per-vector max-error scale vs outlier-clipping scales) or lower-precision fit storage cap the 14-16 bit gain of the opt-in `e8-hp` and `e8-e8` lanes? Existing lanes, defaults, codecs, and snapshot formats are unchanged; the scale policies and fit rounding are experiment-only.

## Method

- Corpora: 64D real embeddings (20 Newsgroups TF-IDF LSA and standardized sklearn digits; three disjoint query folds each) and a 128D SIFT1M subset (5,000 sampled train rows and 500 test queries per fold, three folds; exact top-10 truth recomputed inside the sampled train rows).
- Metrics: exact ordered top-10 equality, exact-order failures, missed queries (at least one true top-10 partner absent), set recall@10, recall@1, reconstruction MSE (weighted by query count), and clipped residual-coordinate fraction. Queries stay unquantized and search is an exhaustive flat scan.
- Scale sweep: one per-vector scale is fitted to the k-th largest absolute residual coordinate, where `max` is k=1 (current product scale), `clip1` is k=2 (one outlier coordinate may clip), `clip3` is k=4, and `clip7` is k=8. The scale is still stored as a 4-byte float32; code bytes do not change. The prototype `max` policy is bit-identical to the product codecs.
- Fit precision sweep: product codecs at the current max scale are fitted, then the E8 base block centers and scales are rounded to float64 (baseline), float32, bfloat16, or float16 before encode and decode. This simulates lower-precision fit storage without changing any format.

## Results

### Scale policies: real-embeddings-64d

| kernel | width | policy | bytes | clipped coords | recall@10 | missed q | exact-order fail | mean MSE |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `e8-hp` | 6+10 | `max` | 133 | 0/1189824 | 0.999843 | 8 | 38 | 1.7334e-06 |
| `e8-hp` | 6+10 | `clip1` | 133 | 18460/1189824 | 0.996059 | 200 | 1105 | 0.00454867 |
| `e8-hp` | 6+10 | `clip3` | 133 | 55296/1189824 | 0.991745 | 415 | 1747 | 0.0145694 |
| `e8-hp` | 6+10 | `clip7` | 133 | 129380/1189824 | 0.986510 | 668 | 2414 | 0.0414837 |
| `e8-e8` | 6+10 | `max` | 134 | 1396/1189824 | 0.999863 | 7 | 36 | 1.6265e-06 |
| `e8-e8` | 6+10 | `clip1` | 134 | 19998/1189824 | 0.995980 | 204 | 1115 | 0.0045897 |
| `e8-e8` | 6+10 | `clip3` | 134 | 57014/1189824 | 0.991667 | 419 | 1757 | 0.0146687 |
| `e8-e8` | 6+10 | `clip7` | 134 | 131173/1189824 | 0.986529 | 667 | 2416 | 0.0416663 |
| `e8-hp` | 6+14 | `max` | 165 | 0/1189824 | 1.000000 | 0 | 4 | 6.63617e-09 |
| `e8-hp` | 6+14 | `clip1` | 165 | 18581/1189824 | 0.996000 | 203 | 1118 | 0.0045659 |
| `e8-hp` | 6+14 | `clip3` | 165 | 55744/1189824 | 0.991725 | 417 | 1750 | 0.0146202 |
| `e8-hp` | 6+14 | `clip7` | 165 | 130064/1189824 | 0.986529 | 667 | 2414 | 0.0415958 |
| `e8-e8` | 6+14 | `max` | 166 | 1459/1189824 | 1.000000 | 0 | 0 | 6.33584e-09 |
| `e8-e8` | 6+14 | `clip1` | 166 | 20040/1189824 | 0.996000 | 203 | 1117 | 0.00456847 |
| `e8-e8` | 6+14 | `clip3` | 166 | 57238/1189824 | 0.991725 | 417 | 1750 | 0.0146264 |
| `e8-e8` | 6+14 | `clip7` | 166 | 131472/1189824 | 0.986529 | 667 | 2415 | 0.0416072 |
| `e8-hp` | 6+16 | `max` | 181 | 0/1189824 | 1.000000 | 0 | 0 | 4.22957e-10 |
| `e8-hp` | 6+16 | `clip1` | 181 | 18588/1189824 | 0.996000 | 203 | 1117 | 0.00456682 |
| `e8-hp` | 6+16 | `clip3` | 181 | 55762/1189824 | 0.991725 | 417 | 1750 | 0.0146228 |
| `e8-hp` | 6+16 | `clip7` | 181 | 130119/1189824 | 0.986529 | 667 | 2415 | 0.0416015 |
| `e8-e8` | 6+16 | `max` | 182 | 1345/1189824 | 1.000000 | 0 | 0 | 3.94511e-10 |
| `e8-e8` | 6+16 | `clip1` | 182 | 19998/1189824 | 0.996000 | 203 | 1118 | 0.00456749 |
| `e8-e8` | 6+16 | `clip3` | 182 | 57124/1189824 | 0.991725 | 417 | 1750 | 0.0146244 |
| `e8-e8` | 6+16 | `clip7` | 182 | 131421/1189824 | 0.986529 | 667 | 2415 | 0.0416043 |

### Scale policies: sift1m-subset-128d

| kernel | width | policy | bytes | clipped coords | recall@10 | missed q | exact-order fail | mean MSE |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `e8-hp` | 6+10 | `max` | 262 | 0/1920000 | 1.000000 | 0 | 9 | 0.000384967 |
| `e8-hp` | 6+10 | `clip1` | 262 | 14712/1920000 | 0.999200 | 12 | 71 | 0.116138 |
| `e8-hp` | 6+10 | `clip3` | 262 | 44325/1920000 | 0.997933 | 31 | 159 | 0.449935 |
| `e8-hp` | 6+10 | `clip7` | 262 | 103945/1920000 | 0.997133 | 43 | 263 | 1.44625 |
| `e8-e8` | 6+10 | `max` | 264 | 1205/1920000 | 0.999933 | 1 | 6 | 0.000340432 |
| `e8-e8` | 6+10 | `clip1` | 264 | 16006/1920000 | 0.999133 | 13 | 75 | 0.118942 |
| `e8-e8` | 6+10 | `clip3` | 264 | 45847/1920000 | 0.998000 | 30 | 159 | 0.45885 |
| `e8-e8` | 6+10 | `clip7` | 264 | 105647/1920000 | 0.997133 | 43 | 266 | 1.46788 |
| `e8-hp` | 6+14 | `max` | 326 | 0/1920000 | 1.000000 | 0 | 5 | 1.50238e-06 |
| `e8-hp` | 6+14 | `clip1` | 326 | 14985/1920000 | 0.999200 | 12 | 76 | 0.117162 |
| `e8-hp` | 6+14 | `clip3` | 326 | 44955/1920000 | 0.997933 | 31 | 159 | 0.45384 |
| `e8-hp` | 6+14 | `clip7` | 326 | 104910/1920000 | 0.997067 | 44 | 267 | 1.45628 |
| `e8-e8` | 6+14 | `max` | 328 | 1158/1920000 | 1.000000 | 0 | 3 | 1.32443e-06 |
| `e8-e8` | 6+14 | `clip1` | 328 | 16155/1920000 | 0.999200 | 12 | 78 | 0.11734 |
| `e8-e8` | 6+14 | `clip3` | 328 | 46067/1920000 | 0.997933 | 31 | 159 | 0.454398 |
| `e8-e8` | 6+14 | `clip7` | 328 | 106095/1920000 | 0.997067 | 44 | 267 | 1.45763 |
| `e8-hp` | 6+16 | `max` | 358 | 0/1920000 | 1.000000 | 0 | 4 | 9.38126e-08 |
| `e8-hp` | 6+16 | `clip1` | 358 | 14993/1920000 | 0.999200 | 12 | 76 | 0.117228 |
| `e8-hp` | 6+16 | `clip3` | 358 | 44989/1920000 | 0.997933 | 31 | 159 | 0.454049 |
| `e8-hp` | 6+16 | `clip7` | 358 | 104978/1920000 | 0.997067 | 44 | 267 | 1.45679 |
| `e8-e8` | 6+16 | `max` | 360 | 1196/1920000 | 1.000000 | 0 | 5 | 8.27804e-08 |
| `e8-e8` | 6+16 | `clip1` | 360 | 16133/1920000 | 0.999200 | 12 | 76 | 0.117273 |
| `e8-e8` | 6+16 | `clip3` | 360 | 46190/1920000 | 0.997933 | 31 | 159 | 0.454188 |
| `e8-e8` | 6+16 | `clip7` | 360 | 106190/1920000 | 0.997067 | 44 | 267 | 1.45713 |

### Fit precision: real-embeddings-64d

| kernel | width | precision | fit numbers B | changed center/scale | recall@10 | missed q | exact-order fail | mean MSE |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `e8-hp` | 6+10 | `float64` | 576 | 0/384 & 0/48 | 0.999843 | 8 | 38 | 1.7334e-06 |
| `e8-hp` | 6+10 | `float32` | 288 | 375/384 & 48/48 | 0.999843 | 8 | 38 | 1.7334e-06 |
| `e8-hp` | 6+10 | `bfloat16` | 144 | 375/384 & 48/48 | 0.999863 | 7 | 45 | 1.74015e-06 |
| `e8-hp` | 6+10 | `float16` | 144 | 375/384 & 48/48 | 0.999882 | 6 | 38 | 1.72781e-06 |
| `e8-e8` | 6+10 | `float64` | 576 | 0/384 & 0/48 | 0.999863 | 7 | 36 | 1.6265e-06 |
| `e8-e8` | 6+10 | `float32` | 288 | 375/384 & 48/48 | 0.999863 | 7 | 36 | 1.6265e-06 |
| `e8-e8` | 6+10 | `bfloat16` | 144 | 375/384 & 48/48 | 0.999765 | 12 | 41 | 1.62959e-06 |
| `e8-e8` | 6+10 | `float16` | 144 | 375/384 & 48/48 | 0.999824 | 9 | 46 | 1.61438e-06 |
| `e8-hp` | 6+14 | `float64` | 576 | 0/384 & 0/48 | 1.000000 | 0 | 4 | 6.63617e-09 |
| `e8-hp` | 6+14 | `float32` | 288 | 375/384 & 48/48 | 1.000000 | 0 | 4 | 6.63616e-09 |
| `e8-hp` | 6+14 | `bfloat16` | 144 | 375/384 & 48/48 | 1.000000 | 0 | 3 | 6.77193e-09 |
| `e8-hp` | 6+14 | `float16` | 144 | 375/384 & 48/48 | 0.999980 | 1 | 3 | 6.75668e-09 |
| `e8-e8` | 6+14 | `float64` | 576 | 0/384 & 0/48 | 1.000000 | 0 | 0 | 6.33584e-09 |
| `e8-e8` | 6+14 | `float32` | 288 | 375/384 & 48/48 | 1.000000 | 0 | 0 | 6.33717e-09 |
| `e8-e8` | 6+14 | `bfloat16` | 144 | 375/384 & 48/48 | 1.000000 | 0 | 2 | 6.35122e-09 |
| `e8-e8` | 6+14 | `float16` | 144 | 375/384 & 48/48 | 1.000000 | 0 | 1 | 6.32633e-09 |
| `e8-hp` | 6+16 | `float64` | 576 | 0/384 & 0/48 | 1.000000 | 0 | 0 | 4.22957e-10 |
| `e8-hp` | 6+16 | `float32` | 288 | 375/384 & 48/48 | 1.000000 | 0 | 0 | 4.22972e-10 |
| `e8-hp` | 6+16 | `bfloat16` | 144 | 375/384 & 48/48 | 1.000000 | 0 | 1 | 4.27812e-10 |
| `e8-hp` | 6+16 | `float16` | 144 | 375/384 & 48/48 | 1.000000 | 0 | 2 | 4.2803e-10 |
| `e8-e8` | 6+16 | `float64` | 576 | 0/384 & 0/48 | 1.000000 | 0 | 0 | 3.94511e-10 |
| `e8-e8` | 6+16 | `float32` | 288 | 375/384 & 48/48 | 1.000000 | 0 | 0 | 3.94487e-10 |
| `e8-e8` | 6+16 | `bfloat16` | 144 | 375/384 & 48/48 | 1.000000 | 0 | 1 | 3.97121e-10 |
| `e8-e8` | 6+16 | `float16` | 144 | 375/384 & 48/48 | 1.000000 | 0 | 0 | 3.95811e-10 |

### Fit precision: sift1m-subset-128d

| kernel | width | precision | fit numbers B | changed center/scale | recall@10 | missed q | exact-order fail | mean MSE |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `e8-hp` | 6+10 | `float64` | 1152 | 0/384 & 0/48 | 1.000000 | 0 | 9 | 0.000384967 |
| `e8-hp` | 6+10 | `float32` | 576 | 384/384 & 48/48 | 1.000000 | 0 | 9 | 0.000384967 |
| `e8-hp` | 6+10 | `bfloat16` | 288 | 384/384 & 48/48 | 1.000000 | 0 | 4 | 0.000384889 |
| `e8-hp` | 6+10 | `float16` | 288 | 384/384 & 48/48 | 0.999933 | 1 | 5 | 0.000385264 |
| `e8-e8` | 6+10 | `float64` | 1152 | 0/384 & 0/48 | 0.999933 | 1 | 6 | 0.000340432 |
| `e8-e8` | 6+10 | `float32` | 576 | 384/384 & 48/48 | 0.999933 | 1 | 6 | 0.000340432 |
| `e8-e8` | 6+10 | `bfloat16` | 288 | 384/384 & 48/48 | 1.000000 | 0 | 8 | 0.000342751 |
| `e8-e8` | 6+10 | `float16` | 288 | 384/384 & 48/48 | 0.999933 | 1 | 6 | 0.000340187 |
| `e8-hp` | 6+14 | `float64` | 1152 | 0/384 & 0/48 | 1.000000 | 0 | 5 | 1.50238e-06 |
| `e8-hp` | 6+14 | `float32` | 576 | 384/384 & 48/48 | 1.000000 | 0 | 5 | 1.50237e-06 |
| `e8-hp` | 6+14 | `bfloat16` | 288 | 384/384 & 48/48 | 1.000000 | 0 | 4 | 1.49569e-06 |
| `e8-hp` | 6+14 | `float16` | 288 | 384/384 & 48/48 | 1.000000 | 0 | 2 | 1.50216e-06 |
| `e8-e8` | 6+14 | `float64` | 1152 | 0/384 & 0/48 | 1.000000 | 0 | 3 | 1.32443e-06 |
| `e8-e8` | 6+14 | `float32` | 576 | 384/384 & 48/48 | 1.000000 | 0 | 2 | 1.32433e-06 |
| `e8-e8` | 6+14 | `bfloat16` | 288 | 384/384 & 48/48 | 1.000000 | 0 | 5 | 1.33627e-06 |
| `e8-e8` | 6+14 | `float16` | 288 | 384/384 & 48/48 | 1.000000 | 0 | 4 | 1.32502e-06 |
| `e8-hp` | 6+16 | `float64` | 1152 | 0/384 & 0/48 | 1.000000 | 0 | 4 | 9.38126e-08 |
| `e8-hp` | 6+16 | `float32` | 576 | 384/384 & 48/48 | 1.000000 | 0 | 3 | 9.38309e-08 |
| `e8-hp` | 6+16 | `bfloat16` | 288 | 384/384 & 48/48 | 1.000000 | 0 | 2 | 9.3558e-08 |
| `e8-hp` | 6+16 | `float16` | 288 | 384/384 & 48/48 | 1.000000 | 0 | 3 | 9.36951e-08 |
| `e8-e8` | 6+16 | `float64` | 1152 | 0/384 & 0/48 | 1.000000 | 0 | 5 | 8.27804e-08 |
| `e8-e8` | 6+16 | `float32` | 576 | 384/384 & 48/48 | 1.000000 | 0 | 3 | 8.27701e-08 |
| `e8-e8` | 6+16 | `bfloat16` | 288 | 384/384 & 48/48 | 1.000000 | 0 | 5 | 8.31782e-08 |
| `e8-e8` | 6+16 | `float16` | 288 | 384/384 & 48/48 | 1.000000 | 0 | 6 | 8.28266e-08 |

## Findings

### Scale choice

**Verdict:** Outlier-clipping residual scales do not lift the 14-16 bit ceiling on this holdout. The current per-vector max-error scale had the lowest MSE in every case, and clipping the largest residual coordinates made missed queries, exact order, and MSE worse; clip error dominates MSE and does not shrink as residual bits increase. Keep the max-error scale; product codecs, lanes, defaults, and formats stay unchanged.

**Summary:** Across 12 scope/kernel/width cases, clipping-aware scales lowered MSE in 0 cases and were no-worse on missed queries, exact order, and MSE in 0 cases. The best clipping policy cut missed queries in 0 cases and exact-order failures in 0. At 14-16 bits, 0/8 cases improved on any metric, clipping raised MSE by 77983.9x to 105457891.9x vs max, and the largest clipped fraction was 11.0497% of residual coordinates.

| scope | kernel | width | baseline (miss/fail/MSE) | best policy | best (miss/fail/MSE) | MSE change | best clipped |
| --- | --- | ---: | --- | --- | --- | ---: | ---: |
| real-embeddings-64d | `e8-hp` | 6+10 | 8/38/1.73e-06 | `max` | 8/38/1.73e-06 | 0.00% | 0.0000% |
| real-embeddings-64d | `e8-hp` | 6+14 | 0/4/6.64e-09 | `max` | 0/4/6.64e-09 | 0.00% | 0.0000% |
| real-embeddings-64d | `e8-hp` | 6+16 | 0/0/4.23e-10 | `max` | 0/0/4.23e-10 | 0.00% | 0.0000% |
| real-embeddings-64d | `e8-e8` | 6+10 | 7/36/1.63e-06 | `max` | 7/36/1.63e-06 | 0.00% | 0.1173% |
| real-embeddings-64d | `e8-e8` | 6+14 | 0/0/6.34e-09 | `max` | 0/0/6.34e-09 | 0.00% | 0.1226% |
| real-embeddings-64d | `e8-e8` | 6+16 | 0/0/3.95e-10 | `max` | 0/0/3.95e-10 | 0.00% | 0.1130% |
| sift1m-subset-128d | `e8-hp` | 6+10 | 0/9/0.000385 | `max` | 0/9/0.000385 | 0.00% | 0.0000% |
| sift1m-subset-128d | `e8-hp` | 6+14 | 0/5/1.5e-06 | `max` | 0/5/1.5e-06 | 0.00% | 0.0000% |
| sift1m-subset-128d | `e8-hp` | 6+16 | 0/4/9.38e-08 | `max` | 0/4/9.38e-08 | 0.00% | 0.0000% |
| sift1m-subset-128d | `e8-e8` | 6+10 | 1/6/0.00034 | `max` | 1/6/0.00034 | 0.00% | 0.0628% |
| sift1m-subset-128d | `e8-e8` | 6+14 | 0/3/1.32e-06 | `max` | 0/3/1.32e-06 | 0.00% | 0.0603% |
| sift1m-subset-128d | `e8-e8` | 6+16 | 0/5/8.28e-08 | `max` | 0/5/8.28e-08 | 0.00% | 0.0623% |

### Fit precision

**Verdict:** Lower-precision fit storage changes near-tie exact order at 14-16 bits in both directions: float16 and bfloat16 can add missed queries or exact-order failures versus float64, while other cases remove them, and MSE changes only slightly. Float32 fit storage added no missed queries or exact-order failures on this holdout, so float32 is the safe lower-precision option; to reproduce the float64 baseline exactly, keep float64 fit storage. No snapshot format change is made.

**Summary:** At 14-16 bits, the float64 baseline had 0 missed queries and 21 exact-order failures across the pooled cases. Versus float64 fit storage: float16 added 1 missed and 5 exact-order failures while removing 0 missed and 5 exact-order failures (7 changed cases); bfloat16 added 0 missed and 6 exact-order failures while removing 0 missed and 4 exact-order failures (7 changed cases); float32 added 0 missed and 0 exact-order failures while removing 0 missed and 4 exact-order failures (3 changed cases). At 14-16 bits, MSE ratios versus float64 range 0.999x-1.018x for float16, 0.996x-1.020x for bfloat16, and 1.000x-1.000x for float32. The largest rounded center delta is 0.1244 and the largest rounded scale relative delta is 0.00360498.

Preserves baseline means no more missed queries and no more exact-order failures than float64. Fit numbers B counts base centers plus scales only.

| scope | kernel | width | float64 miss/fail | least-precise preserving | float16 (miss/fail delta, MSE x) | bfloat16 | float32 |
| --- | --- | ---: | --- | --- | --- | --- | --- |
| real-embeddings-64d | `e8-hp` | 6+10 | 8/38 | `float16` | -2/+0, 0.997x | -1/+7, 1.004x | +0/+0, 1.000x |
| real-embeddings-64d | `e8-hp` | 6+14 | 0/4 | `bfloat16` | +1/-1, 1.018x | +0/-1, 1.020x | +0/+0, 1.000x |
| real-embeddings-64d | `e8-hp` | 6+16 | 0/0 | `float32` | +0/+2, 1.012x | +0/+1, 1.011x | +0/+0, 1.000x |
| real-embeddings-64d | `e8-e8` | 6+10 | 7/36 | `float32` | +2/+10, 0.993x | +5/+5, 1.002x | +0/+0, 1.000x |
| real-embeddings-64d | `e8-e8` | 6+14 | 0/0 | `float32` | +0/+1, 0.999x | +0/+2, 1.002x | +0/+0, 1.000x |
| real-embeddings-64d | `e8-e8` | 6+16 | 0/0 | `float16` | +0/+0, 1.003x | +0/+1, 1.007x | +0/+0, 1.000x |
| sift1m-subset-128d | `e8-hp` | 6+10 | 0/9 | `bfloat16` | +1/-4, 1.001x | +0/-5, 1.000x | +0/+0, 1.000x |
| sift1m-subset-128d | `e8-hp` | 6+14 | 0/5 | `float16` | +0/-3, 1.000x | +0/-1, 0.996x | +0/+0, 1.000x |
| sift1m-subset-128d | `e8-hp` | 6+16 | 0/4 | `float16` | +0/-1, 0.999x | +0/-2, 0.997x | +0/-1, 1.000x |
| sift1m-subset-128d | `e8-e8` | 6+10 | 1/6 | `float16` | +0/+0, 0.999x | -1/+2, 1.007x | +0/+0, 1.000x |
| sift1m-subset-128d | `e8-e8` | 6+14 | 0/3 | `float32` | +0/+1, 1.000x | +0/+2, 1.009x | +0/-1, 1.000x |
| sift1m-subset-128d | `e8-e8` | 6+16 | 0/5 | `bfloat16` | +0/+1, 1.001x | +0/+0, 1.005x | +0/-2, 1.000x |

## Caveats

- Finite holdout: full mode uses 5,100 real-data queries (20 Newsgroups LSA and standardized digits, three folds each) and 1,500 distinct SIFT subset queries (fast mode uses fewer); zero failures is sample evidence, not a proof of zero miss rate.
- SIFT uses a deterministic subset of 5,000 train rows per fold from SIFT1M and 500 test queries per fold (three folds); exact top-10 truth is recomputed inside the subset because the stored neighbors refer to the full 1M base.
- Queries stay unquantized and search is an exhaustive flat scan; index-specific recall, latency, and scaling are out of scope.
- The clipping scale policies are experiment-only prototypes. They keep the same code byte width and 4-byte float32 scale slot as the product codecs; the max policy matches product codes bit-for-bit. For e8-e8, the clipped-coordinate counter counts lattice units outside the symmetric limit before parity repair, so the max policy shows a small boundary fraction (about 0.1% at 64D, 0.04% at 128D) even though it matches the product codec; scalar e8-hp max reports zero clipped coordinates. No product codec, lane, default, or snapshot format changes.
- Fit precision is simulated by rounding the fitted E8 base block centers and scales before encode and decode. It does not change any snapshot format; fit metadata bytes count numbers only and exclude JSON, manifest, and envelope overhead.
- MSE is weighted by query count; bytes are fixed code bytes and do not include fit metadata or snapshot envelope overhead.
- Existing lanes, defaults, codecs, and snapshot formats are unchanged; no product lane is added by this experiment.

## Reproduce

```bash
PYTHONPATH=/tmp/h5pylib:. python3 experiments/high_recall_scale_fit.py \
    --sift /tmp/sift-128-euclidean.hdf5
PYTHONPATH=. python3 -m pytest -q \
    tests/test_scale_policy_core.py \
    tests/test_fit_precision_core.py \
    tests/test_high_recall_scale_fit.py
```
