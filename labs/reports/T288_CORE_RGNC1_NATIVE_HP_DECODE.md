# T288 native high-recall batch decode speed

Schema: `mycelium-native-hp-decode-speed@1`

Task key: `T288-CORE-RGNC1`

Generated: 2026-12-20T11:57:51.227468+00:00

Command: `PYTHONPATH=. python3 experiments/native_hp_decode_speed.py`

Elapsed: 7.261 s

## Question

Does the native high-recall `decode_batch` path have the same per-row overhead, and can it be reduced without changing decoded outputs?

## Cause and fix

- The PyO3 `decode_batch` binding called `E8HighCodec::decode` for every row. Each row allocated a `Vec<f64>`, then `PyArray2::from_vec2` allocated the result matrix and copied every row into it.
- The binding also accepted `Vec<Vec<u8>>`, which copied every input `bytes` object into a new Rust byte vector. The Python wrapper validated code lengths in two passes over a copied list.
- `E8HighCodec::decode_into` now decodes directly into a row slice. The PyO3 high-recall binding allocates one contiguous `float64` NumPy matrix, borrows each input `PyBytes` without copying, and fills each row in place; `decode` reuses the same path.
- `_validated_codes` now validates and normalizes in one pass with the same error. The native bit reader optimized in T287 is unchanged.
- Decode arithmetic order, code widths, bit layouts, lanes, defaults, snapshot formats, and all output values are unchanged; every `decoded_sha256` matches Python and the T286 receipt byte for byte.

## Results

| dim | kernel | width | bytes | Python ms | baseline native ms | native ms | direct ms | native vs staging | native vs Python | parity |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 64 | `e8-hp` | 6+10 | 133 | 2.771 | 0.721 | 0.754 | 0.597 | 0.96x | 3.67x | True |
| 64 | `e8-hp` | 6+14 | 165 | 2.892 | 0.769 | 0.718 | 0.547 | 1.07x | 4.03x | True |
| 64 | `e8-hp` | 6+16 | 181 | 2.636 | 0.841 | 0.607 | 0.475 | 1.39x | 4.34x | True |
| 64 | `e8-e8` | 6+10 | 134 | 2.677 | 0.797 | 0.728 | 0.602 | 1.09x | 3.68x | True |
| 64 | `e8-e8` | 6+14 | 166 | 2.974 | 0.853 | 0.800 | 0.659 | 1.07x | 3.72x | True |
| 64 | `e8-e8` | 6+16 | 182 | 3.350 | 0.878 | 0.817 | 0.686 | 1.07x | 4.10x | True |
| 128 | `e8-hp` | 6+10 | 262 | 3.938 | 1.241 | 1.070 | 0.935 | 1.16x | 3.68x | True |
| 128 | `e8-hp` | 6+14 | 326 | 4.257 | 1.304 | 1.176 | 1.848 | 1.11x | 3.62x | True |
| 128 | `e8-hp` | 6+16 | 358 | 4.727 | 1.240 | 1.323 | 0.946 | 0.94x | 3.57x | True |
| 128 | `e8-e8` | 6+10 | 264 | 4.916 | 1.379 | 1.337 | 1.230 | 1.03x | 3.68x | True |
| 128 | `e8-e8` | 6+14 | 328 | 5.566 | 1.463 | 1.427 | 1.297 | 1.02x | 3.90x | True |
| 128 | `e8-e8` | 6+16 | 360 | 7.267 | 1.622 | 1.512 | 1.422 | 1.07x | 4.81x | True |

Committed receipt: 10 of 12 rows are faster than staging (per-row 0.94x-1.39x, median 1.07x). Native wrapper decode is 3.57x-4.81x faster than Python.

Separate alternating pinned median runs (six rounds, order reversed each round) measured every wrapper row faster at 1.01x-1.14x; the direct binding measured 1.02x-1.17x faster.
The receipt rows below 1.0x (0.96x, 0.94x) are shared-runner noise.

Checks: rows_present=True, decoded_matches_python=True, decoded_matches_direct=True, decoded_matches_t286=True, codes_match_t286=True, scalar_batch_parity=True, shape_dtype_contiguous=True, native_faster_than_python=True, baseline_median_faster=True.

## Caveats

- Latencies are single-run best and median measurements on a shared runner, not production latency claims.
- The optional baseline receipt comes from the same script on the staging wheel before this decode change; small gains are within shared-runner noise, so the baseline check uses the median speedup.
- Decoded arrays are compared byte for byte against Python and the T286 receipt, including shape, dtype, and C-contiguity.
- Existing lanes, defaults, codecs, code widths, snapshot formats, and decoded values are unchanged.

## Reproduce

```bash
PYTHONPATH=. python3 experiments/native_hp_decode_speed.py
PYTHONPATH=.:native-out python3 experiments/native_hp_decode_speed.py --alternating-median \
  --baseline-source /path/to/pre-T288-source \
  --baseline-native-dir /path/to/pre-T288-native-out --rounds 6 --cpu 1
MYCELIUM_NATIVE=on python3 -m pytest -q tests/test_native_bridge.py tests/test_high_recall_perf.py
cargo test --workspace
```
