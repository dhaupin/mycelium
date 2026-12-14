# T171 - search plan calibration

Status: measured on synthetic 100k/1M and sklearn digits. SIFT1M is answered by
T166; this branch does not change the auto index profile.

## Question

The 0.3.0 default is E8-IVF with `nprobe=8`, `candidates=300`. On 1M SIFT1M
that measured recall 0.998995 at p99 6.65 ms and 177 QPS (T164). Is a different
probe/candidate pair a better default or service setting, and can a measured
calibration make `search_with_budget(recall_target=...)` honest?

## Method

`python -m experiments.search_perf` builds one compact E8-IVF store, computes
exact top-10 truth, and sweeps 71 plans against the same warmed index:

- fixed `nprobe` 1, 2, 4, 6, 8, 12, 16;
- fixed candidate caps 50, 100, 150, 300, 600;
- adaptive bases 2, 4, 6 with thresholds 1.25, 1.5, 2.0, 3.0 and extra 2.

Every row records recall@10, p50/p95/p99, QPS, mean scanned rows, mean
candidates, and decoded float32 bytes. The harness writes a
`mycelium-search-perf@1` receipt. It accepts `--index`, `--nlist`,
`--cell-scale`, `--no-affine`, `--train-sample`, and `--index-seed`, so an
index setting can be measured without editing code.

## Synthetic clustered 100k x 64

The first matrix used `nlist=32`, the old auto cap. 200 held-out queries, 32
clusters, noise 0.35, 63.3 s build, 6.35 s warm, 447.9 MB peak RSS.

| nprobe | candidates | recall@10 | p50 ms | p99 ms | QPS | mean scanned |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 150 | 0.9520 | 0.600 | 1.007 | 1477.8 | 3,724 |
| 2 | 150 | 0.9985 | 1.235 | 1.721 | 856.7 | 8,135 |
| 2 | 300 | 1.0000 | 1.443 | 1.966 | 726.0 | 8,135 |
| 4 | 150 | 0.9985 | 2.360 | 3.279 | 427.9 | 17,876 |
| 4 | 300 | 1.0000 | 2.550 | 3.485 | 397.7 | 17,876 |
| 6 | 300 | 1.0000 | 3.664 | 4.795 | 272.8 | 26,004 |
| 8 | 300 | 1.0000 | 4.551 | 5.351 | 222.8 | 32,956 |
| 16 | 300 | 1.0000 | 8.016 | 9.089 | 124.7 | 57,713 |

The fixed-plan calibration chooser at recall target 0.98 and p99 budget 10 ms
picks **nprobe 2, candidates 150**: recall 0.9985, p99 1.721 ms, 856.7 QPS. That is
about **3.1x lower p99** than nprobe 8/candidates 300 for a 0.15-point recall
cost on this corpus.

## nlist is the dominant knob

The 100k corpus at each list count, with the same target (recall 0.98, p99
budget 10 ms):

| nlist | chosen plan | recall@10 | p99 ms | QPS |
| ---: | --- | ---: | ---: | ---: |
| 16 | fixed 2 / 300 | 0.9815 | 4.982 | 274.8 |
| 32 | fixed 2 / 150 | 0.9985 | 1.721 | 856.7 |
| 64 | adaptive 2 / 1.25 / 150 | 0.9980 | 0.957 | 1,347.3 |
| 128 | adaptive 4 / 2.0 / 150 | 0.9995 | 0.893 | 1,494.3 |
| 256 | adaptive 6 / 2.0 / 150 | 0.9860 | 0.791 | 1,569.5 |
| 512 | fixed 12 / 50 | 0.9815 | 0.631 | 1,910.3 |

On this synthetic corpus `nlist=128` is the knee: it keeps recall at 0.9995
while scanning about 3,650 rows per query. `nlist=256` and `512` are faster but
need more probes to reach the same recall; at this target they trade recall
away. `nlist=16` and `32` scan far too many rows. A non-power-of-two
`nlist=100` was worse than 128 on the same corpus. This table uses the matrix
chooser, which may pick an adaptive row; `SearchCalibration` itself only
returns fixed rows.

## 1M synthetic: old auto vs a finer list count

Same 1M corpus, 200 queries. The old auto profile is 32 lists, four probes, 300
candidates. The fine-list rows are 128 lists.

| profile | recall@10 | p50 ms | p99 ms | QPS | mean scanned |
| --- | ---: | ---: | ---: | ---: | ---: |
| old auto: nlist 32, 4 / 300 | 0.9890 | 39.029 | 56.024 | 25.7 | 208,230 |
| nlist 128, fixed 4 / 300 | 0.9725 | 4.591 | 9.562 | 190.1 | 35,380 |
| nlist 128, adaptive 4 / 1.5 / 150 | **0.9965** | **5.351** | **9.393** | 171.3 | 40,962 |

The fine-list profile cuts p99 by about **6x** and raises recall from 0.9890 to
0.9965 on this synthetic corpus. The fixed 4/300 row shows why the candidate
cap and adaptive probes matter: the same 128-list index at 4/300 is faster but
loses 2.4 recall points.

## SIFT1M answer (T166)

T166 already ran the SIFT1M list sweep and the HTTP service on 1M SIFT, 200
queries, k=10, 4 vCPU. The direct sweep used one native thread:

| nlist | nprobe | scan fraction | recall@10 | mean ms |
| ---: | ---: | ---: | ---: | ---: |
| 32 | 4 | 12.5% | 0.9695 | 8.41 |
| 32 | 8 | 25.0% | 0.9945 | 7.54 |
| 64 | 6 | 9.4% | 0.9790 | 3.30 |
| 128 | 12 | 9.4% | 0.9885 | 3.33 |
| 128 | 16 | 12.5% | 0.9910 | 4.16 |
| 256 | 24 | 9.4% | 0.9905 | 3.56 |
| 256 | 32 | 12.5% | 0.9935 | 4.48 |

T166 chose a finer auto profile than the old 32-list cap: about one list per
4,096 vectors, capped at 256, and probes about 9% of them with a floor of four.
At 1M that is `nlist=244, nprobe=23`; at 100k it is `nlist=24, nprobe=4`. The
1M auto direct run measured recall 0.9890; the read-only HTTP service at
concurrency 4 measured p99 15.04 ms and 413 QPS. The latency-first service
setting `nlist=244, nprobe=12, candidates=150` measured recall 0.9695, p99
13.42 ms, and 504 QPS.

The synthetic 128-list knee did **not** transfer to SIFT1M: at `nprobe=12` it
measured recall 0.9885, while 256 lists at 24 probes measured 0.9905 at a
similar mean latency. The auto profile stays the T166 profile. This branch
does not change `mycelium/store/kv.py`.

## Cell scale and training sample

At 100k and nlist 128, the chosen cell-scale plans were:

| cell_scale | chosen plan | recall@10 | p99 ms |
| ---: | --- | ---: | ---: |
| 0.5 | adaptive 4 / 1.5 / 150 | 1.0000 | 0.896 |
| 0.75 | adaptive 4 / 1.25 / 150 | 0.9990 | 0.919 |
| 1.0 | adaptive 4 / 1.25 / 150 | 0.9985 | 0.991 |
| 1.25 | adaptive 4 / 1.5 / 150 | 0.9990 | 0.903 |
| 1.5 | adaptive 4 / 1.25 / 150 | 0.9870 | 0.855 |
| 2.0 | adaptive 4 / 1.5 / 300 | 0.9900 | 1.089 |

The 0.5-1.25 range is flat within noise; 1.5 and 2.0 lose recall. The default
stays 1.0. Raising `train_sample` from 10k to 50k did not help (recall 1.0000,
p99 0.932 vs 0.896), and disabling the affine quantizer produced no plan at
the target. Both stay at their defaults.

## sklearn digits 1,597 x 64

200 held-out queries, `nlist=32`, 1.16 s build. The corpus is small, so the
absolute times are only a second shape check.

| nprobe | candidates | recall@10 | p50 ms | p99 ms | QPS | mean scanned |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 150 | 0.9425 | 0.196 | 0.337 | 5008.1 | 143 |
| 4 | 150 | 0.9825 | 0.217 | 0.309 | 4398.0 | 287 |
| 4 | 300 | 0.9825 | 0.457 | 0.643 | 2168.0 | 287 |
| 6 | 300 | 0.9925 | 0.376 | 0.581 | 2474.2 | 433 |
| 8 | 300 | 0.9950 | 0.388 | 0.598 | 2476.3 | 579 |
| 16 | 300 | 0.9995 | 0.465 | 0.752 | 1911.1 | 1,150 |

The fixed-plan calibration chooser at target 0.98 picks **nprobe 4,
candidates 50**: recall 0.9825,
p99 0.177 ms, 7,260 QPS. The candidate cap matters here because the rerank set
is small; probe count sets the recall floor.

## Findings

- **List count is the largest lever, but the synthetic knee is not portable.**
  The 32-list auto profile scanned 208k rows per query at 1M synthetic and
  measured p99 56 ms at 4/300. A 128-list profile measured 0.9965 at p99
  9.39 ms there. On SIFT1M, T166 measured 128 lists at 12 probes at 0.9885,
  and 256 lists at 24 probes at 0.9905. The SIFT answer is the T166 auto
  profile, not the synthetic knee.
- **Probe count controls scan work; candidate cap controls rerank work.**
  Reducing candidates from 300 to 150 barely changes recall but removes about
  a quarter of the p99 at fixed nprobe.
- **Adaptive probes earn their place with a finer list count.** At nlist 64
  and 128, adaptive 2/1.25 and 4/1.5-2.0 reach the same or better recall than
  fixed plans with lower p99. At nlist 32 they did not help. Keep the threshold
  between 1.25 and 2.0; 3.0 only added probes.
- **Cell scale is flat in the 0.5-1.25 band.** Do not tune it before SIFT1M.
- **Calibration is useful as a budget input.** `SearchCalibration` selects a
  fixed measured row for a recall/p99 request, and `search_with_budget()`
  reports the row's measured recall instead of `None`.

## Caveats

- The 100k and 1M synthetic corpora are clustered data, not SIFT1M. The SIFT
  numbers above are T166's receipts, not a new run from this harness.
- Digits is a small image-pixel corpus. It is a shape check, not text evidence.
- `bytes_per_query` in the receipt is a decoded float32 upper bound for the
  scan plus candidate rerank, not compressed code bytes.
- p99 is single-process, local, warm-index latency. It is not an HTTP SLO.
- The adaptive rows are analysis-only for the calibration chooser. The auto
  profile sets `adaptive_nprobe` directly only when an explicit lane asks for
  it; the default auto profile uses fixed probes.

## Next

1. Keep the T166 auto profile (`nlist=244, nprobe=23` at 1M) and the
   latency-first service setting (`nprobe=12, candidates=150`) as measured.
2. Add a SIFT1M `mycelium-search-perf@1` receipt only when a durable host can
   run the full 71-plan matrix; T166's list sweep is the current SIFT evidence.
3. Feed a SIFT calibration receipt into the HTTP/SQL planner only after that
   receipt exists. Until then, keep `search_with_budget()` calibration opt-in.
