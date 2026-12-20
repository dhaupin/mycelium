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
mycelium lane-recommend --dim 64 --near-exact --json
mycelium lane-recommend --dim 128 --near-exact --json
mycelium lane-recommend --dim 64 --near-exact --prefer mse --json
mycelium lane-recommend --dim 64 --kernel e8-e8 --min-recall 1.0 --prefer bytes --json
```

How opt-in selection works:

- Default calls still consider only the existing `d4`/`e8` rows.
- `include_high_recall=True` (CLI `--high-recall`) adds the measured
  high-recall rows to the candidate pool. Pair it with `prefer="recall"`,
  `prefer="mse"`, `max_bytes`, `max_mse`, or `min_recall` to pick one.
- `near_exact=True` (CLI `--near-exact`) adds them and requires
  `recall_at_10 >= 0.999`.
- `min_recall >= 0.999` also unlocks the opt-in rows.
- `kernel="e8-hp"` or `kernel="e8-e8"` explicitly unlocks its rows.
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
checks passed). Browser high-recall lane support remains a separate task.
