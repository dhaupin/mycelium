# T207 - keep float32 rows in the exact flat index

Date: 2026-12-16
Scope: exact `flat` search and memory. No format change, no recall change.

## What changed

`FlatIndex.add()` used `np.asarray(vectors, dtype=float)`, so every float32
store row became float64 in the exact index. A compact float32 snapshot was
therefore decoded to float32, then copied into a second float64 matrix for flat
search. The native scan selected the slower f64 kernel, and the matrix doubled.

The index now preserves float32 and float64 input:

- integer and other non-float input still becomes float64;
- float16/float128 and other float kinds become float32;
- float32 rows stay float32, so `l2.nearest()` selects the native f32 kernel;
- `_matrix` keeps the same dtype as the rows.

`tests/test_auto_index.py` now asserts that a float32 store keeps a float32
row and matrix.

## Measured

2,000,000 x 64 synthetic Gaussian rows, 50 queries, k=10, native `auto`, 4
cores, Python 3.13.15, NumPy 2.5.5:

| Path | p50 | p95 | p99 | Matrix |
| --- | ---: | ---: | ---: | ---: |
| float32 (new) | **39.229 ms** | 40.386 ms | 40.944 ms | 512,000,000 B |
| float64 (old) | 100.360 ms | 105.548 ms | 115.938 ms | 1,024,000,000 B |

p50 speedup: **2.558x**. Peak RSS for the benchmark process: 3,664.4 MB.
The top-10 row ids were identical between the two paths.

A 1M-row smoke run measured 19.347 ms vs 50.333 ms (2.602x) with identical
top-k.

### 10M rerun

The T206 harness was rerun on the same 4-core, 15.6 GB sandbox: 10M synthetic
64D, eight compact key-hash shards, exact flat, 100 queries, k=10. The receipt
is `labs/data/stream_10m_flat_f32.json`.

| Metric | T206 (float64) | T207 (float32) | Change |
| --- | ---: | ---: | ---: |
| recall@10 | 0.9930 | 0.9930 | same |
| p50 | 506.03 ms | **192.77 ms** | 2.63x faster |
| p95 | 514.01 ms | 195.97 ms | 2.62x faster |
| p99 | 631.79 ms | 304.52 ms | 2.07x faster |
| QPS | 1.74 | **3.94** | 2.26x |
| search RSS | 2,305.1 MB | **1,842.0 MB** | -20.1% |
| snapshot | 960.5 MB | 960.5 MB | same |
| build wall | 420.6 s | 432.2 s | noise |

The 10M result confirms the 2M unit benchmark. Build wall did not improve
because it is dominated by generation, codec, and snapshot writes; the win is
in the query matrix and the exact scan kernel.

## Why it matters

The exact flat path is the correctness baseline and the fallback for dimensions
that do not fit the lattice indexes. T206's 10M compact flat probe measured p50
506 ms and 2.3 GB search RSS; T207 cuts that to 192.77 ms and 1.84 GB. It does
not turn flat into a competitive 10M index; `e8ivf` remains the product path
for that.

## Correctness

- Top-k ids agree on the 2M corpus.
- `FlatIndex` still accepts integer and float64 input.
- No codec, snapshot, WAL, or portable-format bytes changed.
- The change is Python-side only; the native f32 kernel already existed.

## Caveats

- Synthetic Gaussian corpus, not SIFT.
- The benchmark measures the exact flat index, not an IVF or service path.
- Float32 distances can differ from float64 at roughly 1e-7; the measured
  top-k order was identical. A future tie-sensitive test should pin the
  expected f32 order explicitly.
- The 10M rerun is synthetic Gaussian data and exact flat search, not SIFT or
  a service SLO.

## Reproduce

```bash
python -m experiments.flat_dtype_bench \
  --count 2000000 --queries 50 --out labs/data/t207_flat_dtype.json
python -m pytest -q tests/test_auto_index.py tests/test_l2.py
```
