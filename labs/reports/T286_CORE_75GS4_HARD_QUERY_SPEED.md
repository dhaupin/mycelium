# T286 hard-query and high-recall performance regression checks

Schema: `mycelium-high-recall-perf@1`

Task key: `T286-CORE-75GS4`

Generated: 2026-12-20T10:36:11.148714+00:00

Command: `PYTHONPATH=. python3 experiments/high_recall_perf.py`

Elapsed: 7.28 s

## Question

Do the high-recall codecs keep exact order on a deterministic near-tie query set at 6+16, how do they fail at 6+14, and what are their Python and native encode/decode/search speed, memory, and snapshot sizes? Existing lanes, defaults, codecs, and snapshot formats are unchanged.

## Method

- Near-tie set: 16 clusters of 12 documents in [64, 128]D, radius 0.0005, query scale 0.0005, coefficient spread 0.2, seed 20261220. Documents use orthonormal Hadamard directions around each cluster center and queries use near-equal direction coefficients, so the ordered top-10 is separated by squared-L2 gaps around 1e-9.
- Performance workload: synthetic Gaussian vectors, count 1024, queries 64, seed 20261220, trials 3; best and median latencies are recorded. Python uses MYCELIUM_NATIVE=off and native uses MYCELIUM_NATIVE=on; tracemalloc reports Python-side peak allocation for encode/decode and RSS is the process current RSS before and after the timed operations.
- Snapshot fixture: fixed 32 vectors per dimension, payload `{"i": index}`, deterministic `timestamps=False`/`sort_keys=True` exports; `.npz` is a compact snapshot, MYCS3 is compressed manifest + raw codes + SHA-256, MYCS4 is the section-directory container.

## Hard-query near-tie results

### 64D (192 vectors, 64 queries)

Top-10 boundary gap min/median/max: 4.003e-09 / 5.121e-09 / 5.834e-09; queries below 1e-8: 64/64.

| runtime | kernel | lane | bytes | exact-order failures | pure order swaps | missed queries | recall@10 | MSE |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| python | `e8-hp` | `e8-hp.v1.d64.b8.q6.r10` | 133 | 64 | 8 | 56 | 0.881250 | 8.02734e-08 |
| python | `e8-hp` | `e8-hp.v1.d64.b8.q6.r14` | 165 | 21 | 13 | 8 | 0.987500 | 3.08225e-10 |
| python | `e8-hp` | `e8-hp.v1.d64.b8.q6.r16` | 181 | 0 | 0 | 0 | 1.000000 | 1.9377e-11 |
| python | `e8-e8` | `e8-e8.v1.d64.b8.q6.r10` | 134 | 64 | 12 | 52 | 0.889062 | 7.39086e-08 |
| python | `e8-e8` | `e8-e8.v1.d64.b8.q6.r14` | 166 | 27 | 18 | 9 | 0.985938 | 2.81069e-10 |
| python | `e8-e8` | `e8-e8.v1.d64.b8.q6.r16` | 182 | 0 | 0 | 0 | 1.000000 | 1.7795e-11 |
| native | `e8-hp` | `e8-hp.v1.d64.b8.q6.r10` | 133 | 64 | 8 | 56 | 0.881250 | 8.02734e-08 |
| native | `e8-hp` | `e8-hp.v1.d64.b8.q6.r14` | 165 | 21 | 13 | 8 | 0.987500 | 3.08225e-10 |
| native | `e8-hp` | `e8-hp.v1.d64.b8.q6.r16` | 181 | 0 | 0 | 0 | 1.000000 | 1.9377e-11 |
| native | `e8-e8` | `e8-e8.v1.d64.b8.q6.r10` | 134 | 64 | 12 | 52 | 0.889062 | 7.39086e-08 |
| native | `e8-e8` | `e8-e8.v1.d64.b8.q6.r14` | 166 | 27 | 18 | 9 | 0.985938 | 2.81069e-10 |
| native | `e8-e8` | `e8-e8.v1.d64.b8.q6.r16` | 182 | 0 | 0 | 0 | 1.000000 | 1.7795e-11 |

### 128D (192 vectors, 64 queries)

Top-10 boundary gap min/median/max: 4.246e-09 / 5.263e-09 / 6.207e-09; queries below 1e-8: 64/64.

| runtime | kernel | lane | bytes | exact-order failures | pure order swaps | missed queries | recall@10 | MSE |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| python | `e8-hp` | `e8-hp.v1.d128.b8.q6.r10` | 262 | 64 | 4 | 60 | 0.862500 | 2.67264e-07 |
| python | `e8-hp` | `e8-hp.v1.d128.b8.q6.r14` | 326 | 16 | 16 | 0 | 1.000000 | 1.0552e-09 |
| python | `e8-hp` | `e8-hp.v1.d128.b8.q6.r16` | 358 | 0 | 0 | 0 | 1.000000 | 6.298e-11 |
| python | `e8-e8` | `e8-e8.v1.d128.b8.q6.r10` | 264 | 64 | 0 | 64 | 0.862500 | 2.44954e-07 |
| python | `e8-e8` | `e8-e8.v1.d128.b8.q6.r14` | 328 | 40 | 23 | 17 | 0.973437 | 9.39739e-10 |
| python | `e8-e8` | `e8-e8.v1.d128.b8.q6.r16` | 360 | 0 | 0 | 0 | 1.000000 | 5.7763e-11 |
| native | `e8-hp` | `e8-hp.v1.d128.b8.q6.r10` | 262 | 64 | 4 | 60 | 0.862500 | 2.67264e-07 |
| native | `e8-hp` | `e8-hp.v1.d128.b8.q6.r14` | 326 | 16 | 16 | 0 | 1.000000 | 1.0552e-09 |
| native | `e8-hp` | `e8-hp.v1.d128.b8.q6.r16` | 358 | 0 | 0 | 0 | 1.000000 | 6.298e-11 |
| native | `e8-e8` | `e8-e8.v1.d128.b8.q6.r10` | 264 | 64 | 0 | 64 | 0.862500 | 2.44954e-07 |
| native | `e8-e8` | `e8-e8.v1.d128.b8.q6.r14` | 328 | 40 | 23 | 17 | 0.973437 | 9.39739e-10 |
| native | `e8-e8` | `e8-e8.v1.d128.b8.q6.r16` | 360 | 0 | 0 | 0 | 1.000000 | 5.7763e-11 |

Hard-query checks: deterministic=True, all_queries_near_tie=True, r14_has_exact_order_swaps=True, r14_has_pure_order_swaps=True, r16_exact_order=True, python_native_parity=True, node_parity=True.

Node parity on the hard-query set: 64D=True, 128D=True.

## Performance

### python

| dim | kernel | width | bytes | fit ms | encode batch ms | decode batch ms | search ms | encode peak KB | decode peak KB | RSS before/after MB | parity |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 64 | `e8-hp` | 6+10 | 133 | 0.337 | 5.383 | 1.933 | 11.719 | 3302.0 | 2464.8 | 97.2 / 97.7 | True |
| 64 | `e8-hp` | 6+14 | 165 | 0.335 | 5.847 | 2.378 | 11.485 | 3557.9 | 2752.8 | 97.7 / 97.8 | True |
| 64 | `e8-hp` | 6+16 | 181 | 0.332 | 5.548 | 2.222 | 10.971 | 3685.9 | 2896.8 | 97.8 / 97.8 | True |
| 64 | `e8-e8` | 6+10 | 134 | 0.338 | 7.593 | 2.149 | 10.393 | 4262.4 | 3050.2 | 97.8 / 97.8 | True |
| 64 | `e8-e8` | 6+14 | 166 | 0.324 | 7.485 | 2.461 | 10.517 | 4262.4 | 3338.2 | 97.8 / 97.8 | True |
| 64 | `e8-e8` | 6+16 | 182 | 0.325 | 7.467 | 2.560 | 10.187 | 4262.4 | 3482.2 | 97.8 / 97.8 | True |
| 128 | `e8-hp` | 6+10 | 262 | 0.579 | 9.150 | 3.334 | 16.850 | 6550.8 | 4769.8 | 97.8 / 97.8 | True |
| 128 | `e8-hp` | 6+14 | 326 | 0.587 | 9.266 | 3.494 | 17.197 | 7062.8 | 5345.8 | 97.8 / 97.9 | True |
| 128 | `e8-hp` | 6+16 | 358 | 0.789 | 11.311 | 3.730 | 16.835 | 7318.8 | 5633.8 | 98.0 / 98.4 | True |
| 128 | `e8-e8` | 6+10 | 264 | 0.591 | 13.080 | 3.718 | 19.586 | 8471.2 | 6004.2 | 98.4 / 98.4 | True |
| 128 | `e8-e8` | 6+14 | 328 | 0.738 | 15.832 | 7.519 | 27.380 | 8471.2 | 6580.2 | 99.7 / 99.7 | True |
| 128 | `e8-e8` | 6+16 | 360 | 0.635 | 19.968 | 5.990 | 18.019 | 8471.2 | 6868.2 | 99.7 / 99.7 | True |

### native

| dim | kernel | width | bytes | fit ms | encode batch ms | decode batch ms | search ms | encode peak KB | decode peak KB | RSS before/after MB | parity |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 64 | `e8-hp` | 6+10 | 133 | 0.331 | 9.424 | 1.952 | 14.364 | 183.4 | 520.8 | 99.7 / 99.7 | True |
| 64 | `e8-hp` | 6+14 | 165 | 0.590 | 12.156 | 1.712 | 17.339 | 215.4 | 520.8 | 99.7 / 99.7 | True |
| 64 | `e8-hp` | 6+16 | 181 | 0.371 | 13.049 | 2.401 | 17.670 | 231.4 | 520.8 | 99.7 / 99.7 | True |
| 64 | `e8-e8` | 6+10 | 134 | 0.351 | 14.816 | 1.565 | 11.658 | 184.4 | 520.8 | 99.7 / 99.7 | True |
| 64 | `e8-e8` | 6+14 | 166 | 0.348 | 12.776 | 1.810 | 11.440 | 216.4 | 520.8 | 99.7 / 99.7 | True |
| 64 | `e8-e8` | 6+16 | 182 | 0.359 | 13.317 | 1.863 | 11.491 | 232.4 | 520.8 | 99.7 / 99.7 | True |
| 128 | `e8-hp` | 6+10 | 262 | 0.813 | 17.671 | 2.556 | 18.081 | 312.4 | 1032.8 | 99.7 / 99.7 | True |
| 128 | `e8-hp` | 6+14 | 326 | 0.631 | 20.213 | 3.327 | 21.070 | 376.4 | 1032.8 | 99.7 / 99.7 | True |
| 128 | `e8-hp` | 6+16 | 358 | 0.598 | 20.139 | 3.232 | 18.327 | 408.4 | 1032.8 | 99.7 / 99.7 | True |
| 128 | `e8-e8` | 6+10 | 264 | 0.615 | 21.485 | 2.634 | 17.218 | 314.4 | 1032.8 | 99.7 / 99.7 | True |
| 128 | `e8-e8` | 6+14 | 328 | 0.620 | 23.429 | 3.122 | 17.222 | 378.4 | 1032.8 | 99.7 / 99.7 | True |
| 128 | `e8-e8` | 6+16 | 360 | 0.607 | 25.346 | 3.416 | 17.260 | 410.4 | 1032.8 | 99.7 / 99.7 | True |

Performance checks: rows_present=24, parity=True, speed_and_memory_caps=True.
Python/native performance parity: True.

## Snapshot sizes

| runtime | dim | kernel | width | code bytes | codes payload B | .npz B | MYCS3 B | MYCS4 B |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| python | 64 | `e8-hp` | 6+10 | 133 | 4256 | 6353 | 5794 | 8296 |
| python | 64 | `e8-hp` | 6+14 | 165 | 5280 | 7373 | 6816 | 9320 |
| python | 64 | `e8-hp` | 6+16 | 181 | 5792 | 7876 | 7321 | 9832 |
| python | 64 | `e8-e8` | 6+10 | 134 | 4288 | 6386 | 5821 | 8320 |
| python | 64 | `e8-e8` | 6+14 | 166 | 5312 | 7407 | 6840 | 9344 |
| python | 64 | `e8-e8` | 6+16 | 182 | 5824 | 7918 | 7352 | 9856 |
| python | 128 | `e8-hp` | 6+10 | 262 | 8384 | 10773 | 10656 | 13888 |
| python | 128 | `e8-hp` | 6+14 | 326 | 10432 | 12828 | 12702 | 15936 |
| python | 128 | `e8-hp` | 6+16 | 358 | 11456 | 13828 | 13723 | 16960 |
| python | 128 | `e8-e8` | 6+10 | 264 | 8448 | 10851 | 10719 | 13944 |
| python | 128 | `e8-e8` | 6+14 | 328 | 10496 | 12901 | 12764 | 15992 |
| python | 128 | `e8-e8` | 6+16 | 360 | 11520 | 13917 | 13782 | 17016 |
| native | 64 | `e8-hp` | 6+10 | 133 | 4256 | 6356 | 5794 | 8296 |
| native | 64 | `e8-hp` | 6+14 | 165 | 5280 | 7374 | 6816 | 9320 |
| native | 64 | `e8-hp` | 6+16 | 181 | 5792 | 7877 | 7321 | 9832 |
| native | 64 | `e8-e8` | 6+10 | 134 | 4288 | 6388 | 5821 | 8320 |
| native | 64 | `e8-e8` | 6+14 | 166 | 5312 | 7409 | 6840 | 9344 |
| native | 64 | `e8-e8` | 6+16 | 182 | 5824 | 7918 | 7352 | 9856 |
| native | 128 | `e8-hp` | 6+10 | 262 | 8384 | 10771 | 10656 | 13888 |
| native | 128 | `e8-hp` | 6+14 | 326 | 10432 | 12826 | 12702 | 15936 |
| native | 128 | `e8-hp` | 6+16 | 358 | 11456 | 13830 | 13723 | 16960 |
| native | 128 | `e8-e8` | 6+10 | 264 | 8448 | 10848 | 10719 | 13944 |
| native | 128 | `e8-e8` | 6+14 | 328 | 10496 | 12900 | 12764 | 15992 |
| native | 128 | `e8-e8` | 6+16 | 360 | 11520 | 13917 | 13782 | 17016 |

Snapshot checks: code_widths_exact=True, codes_sections_exact=True, snapshot_overhead_within_caps=True, portable_formats_unchanged=True, lane_and_codec_metadata=True.
Python/native snapshot parity: True.

## Caveats

- The near-tie query set is a constructed synthetic stress set, not a real-corpus holdout; it exists to make exact-order swaps at 6+14 reproducible and cheap for regression checks.
- The near-tie set keeps queries unquantized and evaluates code-only flat ranking (decoded vectors), matching the T272/T278 methodology; product search paths can add reranking or quantization effects.
- Latencies are single-machine best/median measurements on a shared runner, not production latency claims; native and Python rows use the same fitted codec parameters and fixture.
- RSS is current process RSS sampled before and after timed work and includes Python and library overhead; tracemalloc measures only Python-side allocations. Native memory can be larger than tracemalloc shows.
- Portable snapshot sizes depend on zlib output for the compressed manifest and .npz members, and the .npz metadata carries an internal updated timestamp so its compressed size can vary by a few bytes. The exact format promise pinned here is the fixed code width and the raw codes section length; deterministic MYCS3/MYCS4 exports are pinned across Python and native.
- If the native extension is not built locally, the receipt contains Python rows only and marks native parity unavailable; CI runs the native suite with MYCELIUM_NATIVE=on and auto.
- Existing lanes, defaults, codecs, and snapshot formats are unchanged.

## Reproduce

```bash
PYTHONPATH=. python3 experiments/high_recall_perf.py
PYTHONPATH=. python3 -m pytest -q tests/test_high_recall_perf.py
MYCELIUM_NATIVE=on PYTHONPATH=. python3 -m pytest -q tests/test_high_recall_perf.py
MYCELIUM_NATIVE=off PYTHONPATH=. python3 -m pytest -q tests/test_high_recall_perf.py
```
