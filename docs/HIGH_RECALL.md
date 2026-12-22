---
permalink: high-recall
layout: default
title: "High-recall lanes"
description: "Choose between opt-in e8-hp and e8-e8 lanes at 6+10, 6+14, and 6+16 on measured real embeddings and SIFT."
---

# High-recall lanes

The opt-in high-recall lanes add a second residual stage to the E8 base code:

- `packed-residual-e8-hp` (`e8-hp`): scalar residual, 2-16 bits per coordinate;
- `packed-residual-e8-e8` (`e8-e8`): E8 lattice residual, 2-16 bits per
  coordinate, with one parity bit per 8D block.

Both stay opt-in. The default lane is still `packed-residual-e8` 6+5
(`e8.v1.d64.b8.q6.r5`), and existing lanes, defaults, codecs, and snapshot
formats are unchanged. Measured high-recall rows live in
`labs/data/high_recall_lane_evidence_t278_631v2.json`; the default selector
loads them as opt-in rows and hides them unless you ask for them.

## Selecting a high-recall lane

Python:

```python
from mycelium import select_lane

high = select_lane(64, include_high_recall=True)
# e8-hp.v1.d64.b8.q6.r10, 133 B

near = select_lane(64, near_exact=True)
# e8-hp.v1.d64.b8.q6.r10, 133 B, recall@10 >= 0.999

best_mse = select_lane(64, near_exact=True, prefer="mse")
# e8-e8.v1.d64.b8.q6.r16, 182 B

scalar_zero_miss = select_lane(
    64, kernel="e8-hp", min_recall=1.0, prefer="bytes"
)
# e8-hp.v1.d64.b8.q6.r14, 165 B

lattice_zero_miss = select_lane(
    64, kernel="e8-e8", min_recall=1.0, prefer="bytes"
)
# e8-e8.v1.d64.b8.q6.r14, 166 B

sift_near = select_lane(128, near_exact=True)
# 128D SIFT-measured row
```

CLI:

```bash
mycelium lane-recommend --dim 64 --high-recall --json
mycelium lane-recommend --dim 64 --near-exact --json
mycelium lane-recommend --dim 128 --near-exact --json
mycelium lane-recommend --dim 64 --near-exact --prefer mse --json
mycelium lane-recommend --dim 64 --kernel e8-e8 --min-recall 1.0 --prefer bytes --json
```

How opt-in selection works:

- Default calls still consider only the existing `d4`/`e8` rows.
- `include_high_recall=True` (CLI `--high-recall`) chooses only the measured
  high-recall rows, so it never returns a `d4` or `e8` row. With the default
  `balanced` preference it picks `e8-hp.v1.d64.b8.q6.r10` (133 B) at 64D. Use
  `prefer="recall"`, `prefer="mse"`, `prefer="bytes"`, `max_bytes`, `max_mse`,
  or `min_recall` to pick another high-recall row. It fails closed when the
  report has no high-recall rows.
- `near_exact=True` (CLI `--near-exact`) also chooses high-recall rows and
  requires `recall_at_10 >= 0.999`.
- `min_recall >= 0.999` also allows the opt-in rows.
- `kernel="e8-hp"` or `kernel="e8-e8"` explicitly selects its rows.
- Unknown dimensions that have no measured rows still fail closed.

## Measured widths: 6+10, 6+14, or 6+16

T278 measured six lanes (base 6, residual 10/14/16 bits) on 64D real data
(20 Newsgroups TF-IDF LSA and standardized digits; three folds each, 5,100
queries) and a 128D SIFT1M subset (5,000 train rows per fold, 500 test queries
per fold across three folds, 1,500 distinct queries; exact truth recomputed
inside the sampled train rows). Queries stay unquantized and search is an
exhaustive flat scan.

`hp` means `e8-hp` (scalar residual). `e8` means `e8-e8` (E8 lattice
residual). Recall is recall@10. "fail" is exact-order failures out of all
queries.

| width | 64D bytes hp / e8 | 128D bytes hp / e8 | real recall; missed; fail (hp -> e8) | SIFT recall; missed; fail (hp -> e8) | e8 MSE gain (real / SIFT) |
| --- | ---: | ---: | --- | --- | ---: |
| 6+10 | 133 / 134 | 262 / 264 | 0.999843 -> 0.999863; 8 -> 7; 38 -> 36 | 1.000000 -> 0.999933; 0 -> 1; 9 -> 6 | 6.2% / 11.6% |
| 6+14 | 165 / 166 | 326 / 328 | 1.000000; 0; 4 -> 0 | 1.000000; 0; 5 -> 3 | 4.5% / 11.8% |
| 6+16 | 181 / 182 | 358 / 360 | 1.000000; 0; 0 -> 0 | 1.000000; 0; 4 -> 5 | 6.7% / 11.8% |

Practical choices:

- **6+10**: the smallest near-exact option. At 64D `e8-e8` lowered real
  missed queries from 8 to 7 and exact-order failures from 38 to 36, but on
  SIFT it added 1 missed query (0 -> 1) while cutting exact-order failures
  from 9 to 6. Choose `e8-hp` when a missed top-10 on SIFT matters more than
  exact order, or to save 1 B at 64D (2 B at 128D); choose `e8-e8` if its lower
  MSE and order gains are worth the extra bytes.
- **6+14**: the zero-miss near-exact option. Both kernels had 0 missed
  top-10 queries on real embeddings and SIFT. `e8-e8` cut exact-order failures
  from 4 to 0 on real embeddings and from 5 to 3 on SIFT. Pay the extra byte
  at 64D (2 B at 128D) when exact order matters; otherwise `e8-hp` saves bytes.
- **6+16**: the exact-order option. On real embeddings both kernels had 0
  exact-order failures; on SIFT `e8-hp` had 4 failures versus 5 for `e8-e8`.
  `e8-hp` also saves 1 B at 64D (2 B at 128D), so choose `e8-e8` at 6+16 only
  when its lower MSE (about 6.7% real / 11.8% SIFT) or a tighter error bound
  is worth the extra bytes.

## Is the extra byte for `e8-e8` worth it?

`e8-e8` adds one parity bit per 8D residual block. That costs **+1 B per code
at 64D** (8 blocks) and **+2 B at 128D** (16 blocks). On the T278 holdout:

- At **6+14**, yes, when top-10 order matters: the extra byte (64D) / two
  bytes (128D) cut exact-order failures on both real embeddings (4 -> 0) and
  SIFT (5 -> 3), with no missed top-10 queries for either kernel.
- At **6+16**, no for exact order alone: both kernels had 0 missed queries and
  `e8-hp` matched or beat `e8-e8` on exact order while using fewer bytes.
  Choose `e8-e8` only for lower MSE.
- At **6+10**, it is a tradeoff: `e8-e8` lowers MSE and slightly cuts real
  misses and order failures (8 -> 7 missed, 38 -> 36 fail), but on SIFT it
  introduces 1 missed query where `e8-hp` had 0 (while cutting SIFT
  exact-order failures 9 -> 6). Keep `e8-hp` if a missed top-10 is worse than
  a rank swap.

These are finite-holdout measurements, not a proof of zero miss rate. T277 also
showed that seeded Hadamard mixing can change high-recall order results in a
seed-dependent way; the selector rows use the identity transform. Use exact
rerank when the store keeps original vectors and order or ties matter.

## Scale choice and fit precision

T279 checked whether the residual scale rule or lower-precision fit storage
caps the 14-16 bit gain. It used the same fixed 64D real and 128D SIFT subset
data as T278, and kept all lanes, defaults, codecs, and formats unchanged.

- **Residual scale.** The product codecs set one scale per vector from the
  largest residual coordinate. An experiment-only prototype tested scales
  from the 2nd, 4th, or 8th largest coordinate, which let 1, 3, or 7 outlier
  coordinates clip at the same code bytes. Clipping was never better: at
  14-16 bits it raised MSE by about 78,000x to 105,000,000x, added many missed
  queries and exact-order failures (for example, 64D 6+14 `e8-hp` went from
  0 missed and 4 exact-order failures to 203 missed and 1,118 failures for
  `clip1`), and the clipping error did not shrink at 16 bits. The max-error
  scale is not the limit; keep it.
- **Fit storage.** Rounding fitted E8 base centers and scales from float64 to
  float32, bfloat16, or float16 changed MSE by at most about 2% at 14-16
  bits. Float32 added no missed queries and no exact-order failures (it
  removed 4 of the 21 baseline exact-order failures). Float16 and bfloat16
  flipped near-tie order in both directions and added failures (float16:
  +1 missed query, +5 exact-order failures; bfloat16: +6 exact-order
  failures) while removing some too (float16 removed 5, bfloat16 removed 4).
  Use float32 fit storage if a compact fit is needed; keep float64 fit
  storage if exact-order results must match the T278 baseline at 14-16 bits.
  The product now takes the first option (T326): every codec declares its fit
  at float32, so a snapshot's codes, `fit_sha256`, and a reloaded codec agree.
  The float32 row above is the cost of that choice, and it is the row that
  added no missed queries.

These are finite-holdout results from an experiment-only harness. Details:
`labs/data/high_recall_scale_fit_t279_gzxbd.json` and
`labs/reports/T279_CORE_GZXBD_SCALE_FIT_LIMITS.md`.

## Promotion evidence

The T278 promotion gate evaluated all six candidates against these gates:
lane spec, Python conformance, real embeddings, SIFT corpus, Node conformance,
sharded portable round trip, mutation rejection, opt-in-only rows, unchanged
default lane, and migration note. All six are evidence-ready with recommendation
`opt_in`; `binding` and `default_changed` stay false because no default change
was requested or decided.

- Evidence receipt: `labs/data/high_recall_lane_evidence_t278_631v2.json`
- Gate receipt: `labs/data/high_recall_gate_t278_631v2.json`
- Report: `labs/reports/T278_CORE_631V2_HIGH_RECALL_PROMOTION.md`
- Rerun gate: `python -m experiments.lane_promotion_gate --high-recall`

Conformance covers Python and Node product snapshots on real-embedding and
SIFT samples, including sharded portable exports and mutation rejection (48/48
checks passed). The browser lane lab also supports the six reviewed opt-in
lanes through the shared browser codec core. The default 56-lane sweep,
default lane, task manifest, and existing receipts stay unchanged; the opt-in
high-recall option adds the six lanes to the default 56 (62 total at 64D) and
emits `task_id` `local-synthetic-62` with `corpus.high_recall: true`. The
trusted browser verifier and receipt checks accept these receipts and
recompute all 62 lanes. Browser fit, encode, and decode conformance is pinned
against Python golden and cross-language tests.

## Hard-query and performance regression checks

T286 adds a deterministic near-tie query set and regression checks for the
high-recall codecs. The set places 16 clusters of 12 documents on orthonormal
Hadamard directions and uses near-equal query direction coefficients, so every
query has a top-10 boundary gap between about 4e-9 and 6.2e-9 in squared L2.
It is a constructed stress set, not a real-corpus holdout. On 64 queries per
dimension, at 6+14 both kernels have exact-order failures (64D: 21 for `e8-hp`
and 27 for `e8-e8`; 128D: 16 and 40) and some are pure order swaps with no
missed top-10 query (128D `e8-hp`: 16). At 6+16 both kernels match exact ordered
top-10 on all 64 queries in both dimensions, with zero missed queries. Python,
Node, and native produce the same code hashes and order counts.

T286 also measures Python and native speed, memory, and snapshot sizes for both
kernels at 64D and 128D across 6+10, 6+14, and 6+16. Code widths stay 133/165/181 B
for `e8-hp` and 134/166/182 B for `e8-e8` at 64D (262/326/358 B and
264/328/360 B at 128D). `tests/test_high_recall_perf.py` checks the near-tie
results, Python/Node/native parity, generous speed and memory caps, and exact
code widths and raw codes-section sizes in compact `.npz`, MYCS3, and MYCS4
snapshots. The receipt is
`labs/data/hard_query_speed_t286_75gs4.json` and the report is
`labs/reports/T286_CORE_75GS4_HARD_QUERY_SPEED.md`. Existing lanes, defaults,
codecs, and snapshot formats remain unchanged.
