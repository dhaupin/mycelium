# Lane probe: default E8 6+5 vs E8 7+5 and D4 7/8-bit

- Date: 2026-12-09
- Agent: `mycelium-lane-scout`
- Branch: `scout/e8-d4-frontier-20261209`
- Report data: `labs/data/lane_probe_e8d4_20261209.json`
- Default lane: unchanged (`e8.v1.d64.b8.q6.r5`)

## Hypothesis

Stated before the run, on the real-corpus harness at `dim=64`:

1. `e8.v1.d64.b8.q7.r5` will lower MSE by roughly 4x versus the 6+5 default and
   gain at most about one recall point, for **+8 B/code (+8.6%)**. That is a
   bytes-for-accuracy trade, not a free win.
2. A D4 lane packed to 7-8 bits per coordinate (56-64 B) will be much smaller
   but will lose several recall points; D4 only competes at low byte budgets.

Prediction for the default: keep it. A Pareto trade needs the promotion gates in
`docs/PROMOTION.md`, not a single probe.

## Corpus

The T39 harness loader (`experiments/d4_real.load_embeddings`) prefers 20
Newsgroups LSA. In this environment the figshare fetch returns HTTP 403, so the
loader falls back to its documented local corpus:

| field | value |
| --- | --- |
| source | `digits` (8x8 grayscale, per-feature standardized) |
| documents | 1797 |
| dim | 64 |
| fit / holdout | 1497 / 300 |
| split | `experiments.lane_real.split_embeddings`, disjoint, seed per row |
| seeds | 7 (harness default), 11, 23 |
| fallback reason | `HTTPError: HTTP Error 403: Forbidden` |

Corpus hashes (SHA-256 over float32 fit+query bytes):

| seed | corpus hash |
| --- | --- |
| 7 | `fccc407a4a01b58ea9349f8321c51681fbc43582c729a545c57d4806fa105b68` |
| 11 | `1486f7a499d814225ee7f9b0fbbe721ae1b7b3d777eabf112ad2e7fd5907a2a3` |
| 23 | `527ce663dcf82d496348e2122501de8833e302ae7036b774baedc6f4a3ef4318` |

This is **not** the T39 corpus. The 96.8%/97.4% E8 numbers in T39 come from 20
Newsgroups LSA and must not be compared against the digits numbers below.

## Method

`experiments/lane_probe.py` imports the T39 harness functions unchanged
(`split_embeddings`, `corpus_hash`, `evaluate_spec`) and evaluates four lanes on
the same split per seed. Recall@10 is measured against exact brute force on the
source vectors, not self-hit. `search_ms` is the decoded-vector brute-force scan
inside `evaluate_spec`, so it is the same work for every lane; the search
structure is not specialized per lane.

```bash
python -m experiments.lane_probe
```

## Results

Per seed (`bytes` is `codec.nbytes`, MSE is sum of squared error per vector over
the fit set):

| lane | seed | B | MSE | recall@10 | search ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| `e8.v1.d64.b8.q6.r5` (default) | 7 | 93 | 1.1195e-02 | 0.9847 | 75.37 |
| `e8.v1.d64.b8.q7.r5` | 7 | 101 | 2.5214e-03 | 0.9957 | 75.07 |
| `d4.v1.d64.b4.q7` | 7 | 56 | 7.1254e-01 | 0.9003 | 74.81 |
| `d4.v1.d64.b4.q8` | 7 | 64 | 1.7394e-01 | 0.9427 | 74.58 |
| `e8.v1.d64.b8.q6.r5` (default) | 11 | 93 | 1.1823e-02 | 0.9840 | 77.42 |
| `e8.v1.d64.b8.q7.r5` | 11 | 101 | 2.6194e-03 | 0.9910 | 84.14 |
| `d4.v1.d64.b4.q7` | 11 | 56 | 8.4568e-01 | 0.8867 | 79.23 |
| `d4.v1.d64.b4.q8` | 11 | 64 | 2.1027e-01 | 0.9413 | 76.91 |
| `e8.v1.d64.b8.q6.r5` (default) | 23 | 93 | 1.1387e-02 | 0.9857 | 77.10 |
| `e8.v1.d64.b8.q7.r5` | 23 | 101 | 2.4724e-03 | 0.9913 | 76.89 |
| `d4.v1.d64.b4.q7` | 23 | 56 | 6.4992e-01 | 0.9107 | 77.05 |
| `d4.v1.d64.b4.q8` | 23 | 64 | 1.5508e-01 | 0.9527 | 76.22 |

Means over the three seeds:

| lane | B | MSE | recall@10 | recall range | search ms |
| --- | ---: | ---: | ---: | --- | ---: |
| `e8.v1.d64.b8.q6.r5` (default) | 93 | 1.1468e-02 | 0.9848 | 0.9840-0.9857 | 76.6 |
| `e8.v1.d64.b8.q7.r5` | 101 | 2.5377e-03 | 0.9927 | 0.9910-0.9957 | 78.7 |
| `d4.v1.d64.b4.q7` | 56 | 7.3605e-01 | 0.8992 | 0.8867-0.9107 | 77.0 |
| `d4.v1.d64.b4.q8` | 64 | 1.7976e-01 | 0.9456 | 0.9413-0.9527 | 75.9 |

Deltas versus the default lane, per seed:

| lane | recall delta (seed 7 / 11 / 23) | mean recall delta | MSE | bytes |
| --- | --- | ---: | --- | --- |
| `e8.v1.d64.b8.q7.r5` | +1.10 / +0.70 / +0.56 pt | **+0.79 pt** | 4.5x lower (-77.9%) | +8 B (+8.6%) |
| `d4.v1.d64.b4.q8` | -4.20 / -4.27 / -3.30 pt | **-3.92 pt** | 15.7x higher | -29 B (-31.2%) |
| `d4.v1.d64.b4.q7` | -8.43 / -9.73 / -7.50 pt | **-8.56 pt** | 64x higher | -37 B (-39.8%) |

## Analysis

- **E8 7+5 gains recall at every seed.** The direction is stable across seeds 7,
  11, and 23 (+0.56 to +1.10 points), so this is not a one-seed artifact. The
  cost is exactly the expected 8 bytes: one extra base bit per coordinate over
  64 coordinates. MSE drops 4.5x.
- **The gain is a trade, not dominance.** 7+5 uses 8.6% more bytes to buy 0.79
  recall points and 4.5x lower MSE. Neither lane Pareto-dominates the other;
  that is why the default stays. The direction matches the T41 dry run (+0.6
  points at +8 B on 20 Newsgroups), though the corpora differ.
- **D4 is byte-cheap and accuracy-poor here.** D4 q8 at 64 B is 31% smaller than
  the E8 default but loses 3.9 points of recall; D4 q7 at 56 B loses 8.6 points.
  If a collection has a hard byte budget, D4 q8 is the honest choice, but it is
  not a candidate to replace an E8 default.
- **Latency is not discriminating.** Every lane scans 1497 decoded 64D vectors
  per query, so `search_ms` (75-84 ms) reflects the brute-force kernel and
  process noise, not lane quality. The seed-11 E8 7+5 spike (84.14 ms) is noise;
  do not read it as a lane property.
- **Not a 20 Newsgroups result.** The corpus is the loader's local digits
  fallback. It is real data and the fit/query split is disjoint, but it does not
  clear the T42 "second real corpus or larger holdout" gate for promotion.
  Nothing here authorizes changing the default.

## Verdict

**supported** (hypothesis) / **rejected** (promotion of 7+5 on this evidence).

The negative result is kept: E8 7+5 buys accuracy with bytes and does not
dominate the default; D4 alternatives are strictly worse at every measured byte
budget. Default lane unchanged.

## Limitations

- 20 Newsgroups was unreachable (HTTP 403); results are on the digits fallback,
  so cross-checks against T39 numbers are invalid.
- One process, one machine; latency is indicative only.
- No Node conformance run. The probe claims nothing about portability.
- 1497 fit vectors is smaller than the T39 2000; ratios on a small corpus are
  less stable.

## Repro

```bash
python -m experiments.lane_probe
```

Writes `labs/data/lane_probe_e8d4_20261209.json`. Override the output with
`--out <path>`. Runtime is about 15 s total, including about 5 s for the failed
20 Newsgroups attempt and the digits fallback.
