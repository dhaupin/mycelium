# T278 high-recall promotion evidence and selection

Schema: `mycelium-high-recall-lane-evidence@1`

Task key: `T278-CORE-631V2`

Generated: 2026-12-20T07:38:21.998525+00:00

Command: `python3 experiments/high_recall_evidence.py --sift /tmp/sift-128-euclidean.hdf5`

Elapsed: 25.09 s (fast=False)

## Question

What measured evidence do the opt-in high-recall lanes have on real embeddings and SIFT, which precision width should a caller choose, and when is the extra byte for `e8-e8` worth it? Existing defaults and lanes are unchanged.

## Summary

- Lane widths: `e8-hp` and `e8-e8` at base 6 with residual 10, 14, 16 bits.
- Real embeddings: 64D 20 Newsgroups, digits, and repository text; aggregated rows cover 5100 queries.
- SIFT: 128D SIFT1M subset; aggregated rows cover 1500 queries.
- Conformance: 48/48 checks passed; python_node_parity=True, sharded_portable=True, mutations_rejected=True.

## Measured rows

### Real embeddings (64D, aggregated)

| config | lane | bytes | recall@10 | missed q | zero-miss q | exact-order fail | mean MSE |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `e8-hp.v1.d64.b8.q6.r10` | `e8-hp` | 133 | 0.999843 | 8 | 5092 | 38 | 1.7334e-06 |
| `e8-e8.v1.d64.b8.q6.r10` | `e8-e8` | 134 | 0.999863 | 7 | 5093 | 36 | 1.6265e-06 |
| `e8-hp.v1.d64.b8.q6.r14` | `e8-hp` | 165 | 1.000000 | 0 | 5100 | 4 | 6.63617e-09 |
| `e8-e8.v1.d64.b8.q6.r14` | `e8-e8` | 166 | 1.000000 | 0 | 5100 | 0 | 6.33584e-09 |
| `e8-hp.v1.d64.b8.q6.r16` | `e8-hp` | 181 | 1.000000 | 0 | 5100 | 0 | 4.22957e-10 |
| `e8-e8.v1.d64.b8.q6.r16` | `e8-e8` | 182 | 1.000000 | 0 | 5100 | 0 | 3.94511e-10 |

### SIFT (128D, subset)

| config | lane | bytes | recall@10 | missed q | zero-miss q | exact-order fail | mean MSE |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `e8-hp.v1.d128.b8.q6.r10` | `e8-hp` | 262 | 1.000000 | 0 | 1500 | 9 | 0.000384967 |
| `e8-e8.v1.d128.b8.q6.r10` | `e8-e8` | 264 | 0.999933 | 1 | 1499 | 6 | 0.000340432 |
| `e8-hp.v1.d128.b8.q6.r14` | `e8-hp` | 326 | 1.000000 | 0 | 1500 | 5 | 1.50238e-06 |
| `e8-e8.v1.d128.b8.q6.r14` | `e8-e8` | 328 | 1.000000 | 0 | 1500 | 3 | 1.32443e-06 |
| `e8-hp.v1.d128.b8.q6.r16` | `e8-hp` | 358 | 1.000000 | 0 | 1500 | 4 | 9.38126e-08 |
| `e8-e8.v1.d128.b8.q6.r16` | `e8-e8` | 360 | 1.000000 | 0 | 1500 | 5 | 8.27804e-08 |

## Per-corpus results

### 20newsgroups

| config | bytes | recall@10 | missed q | exact-order fail | mean MSE |
| --- | ---: | ---: | ---: | ---: | ---: |
| `hp_scalar_b6_r10` | 133 | 0.999976 | 1 | 16 | 4.47972e-09 |
| `hp_e8_b6_r10` | 134 | 0.999952 | 2 | 16 | 4.04717e-09 |
| `hp_scalar_b6_r14` | 165 | 1.000000 | 0 | 0 | 1.7449e-11 |
| `hp_e8_b6_r14` | 166 | 1.000000 | 0 | 0 | 1.5761e-11 |
| `hp_scalar_b6_r16` | 181 | 1.000000 | 0 | 0 | 1.09e-12 |
| `hp_e8_b6_r16` | 182 | 1.000000 | 0 | 0 | 9.84e-13 |

### digits

| config | bytes | recall@10 | missed q | exact-order fail | mean MSE |
| --- | ---: | ---: | ---: | ---: | ---: |
| `hp_scalar_b6_r10` | 133 | 0.999222 | 7 | 22 | 9.80169e-06 |
| `hp_e8_b6_r10` | 134 | 0.999444 | 5 | 20 | 9.19793e-06 |
| `hp_scalar_b6_r14` | 165 | 1.000000 | 0 | 4 | 3.75235e-08 |
| `hp_e8_b6_r14` | 166 | 1.000000 | 0 | 0 | 3.58295e-08 |
| `hp_scalar_b6_r16` | 181 | 1.000000 | 0 | 0 | 2.39167e-09 |
| `hp_e8_b6_r16` | 182 | 1.000000 | 0 | 0 | 2.23097e-09 |

### sift

| config | bytes | recall@10 | missed q | exact-order fail | mean MSE |
| --- | ---: | ---: | ---: | ---: | ---: |
| `hp_scalar_b6_r10` | 262 | 1.000000 | 0 | 9 | 0.000384967 |
| `hp_e8_b6_r10` | 264 | 0.999933 | 1 | 6 | 0.000340432 |
| `hp_scalar_b6_r14` | 326 | 1.000000 | 0 | 5 | 1.50238e-06 |
| `hp_e8_b6_r14` | 328 | 1.000000 | 0 | 3 | 1.32443e-06 |
| `hp_scalar_b6_r16` | 358 | 1.000000 | 0 | 4 | 9.38126e-08 |
| `hp_e8_b6_r16` | 360 | 1.000000 | 0 | 5 | 8.27804e-08 |

## Width guide: 6+10, 6+14, or 6+16

| width | 64D bytes (hp / e8) | 128D bytes (hp / e8) | real e8-e8 gain | SIFT e8-e8 gain |
| --- | ---: | ---: | --- | --- |
| 6+10 | 133 / 134 | 262 / 264 | mse 6.1672% lower, -2 exact-order fail, -1 missed | mse 11.5686% lower, -3 exact-order fail, +1 missed |
| 6+14 | 165 / 166 | 326 / 328 | mse 4.5256% lower, -4 exact-order fail, +0 missed | mse 11.8445% lower, -2 exact-order fail, +0 missed |
| 6+16 | 181 / 182 | 358 / 360 | mse 6.7255% lower, +0 exact-order fail, +0 missed | mse 11.7599% lower, +1 exact-order fail, +0 missed |

**Decision rule:** Pay for e8-e8 when its measured +byte(s) buy lower misses or exact-order failures you need, or when lower MSE is worth the smaller compression; keep e8-hp when accuracy is equal and bytes matter.

**Measured decision:** real-embeddings-64d: e8-e8 costs +1 B/code over e8-hp at this dimension. It lowers MSE at widths [10, 14, 16], cuts missed-query counts at [10], and cuts exact-order failures at [10, 14]. sift1m-subset-128d: e8-e8 costs +2 B/code over e8-hp at this dimension. It lowers MSE at widths [10, 14, 16], cuts missed-query counts at none, and cuts exact-order failures at [10, 14].

Practical choices:

- **6+10**: smallest near-exact codes; use when a small miss rate is acceptable and bytes matter. At 64D `e8-hp` had fewer missed queries on SIFT and saves 1 B; `e8-e8` trades that for lower MSE and one fewer real-holdout exact-order failure.
- **6+14**: near-exact or zero-miss target. Both kernels had zero missed top-10 on the real and SIFT holdouts; pay the extra byte(s) for `e8-e8` only when its measured exact-order gain matters.
- **6+16**: exact-order target. On the real holdout both kernels had zero failures, and on SIFT `e8-hp` had fewer exact-order failures; it also saves bytes. Choose `e8-e8` only for its lower MSE.

The full per-scope numeric comparison is in the receipt under `findings.width_tradeoffs` and `findings.e8_e8_extra_byte`.

## Conformance harness

Schema: `mycelium-high-recall-conformance@1`

Checks passed: 48/48; parity=True.
Python/Node parity: True; sharded portable: True; mutation rejection: True.

Sample corpora: `20newsgroups`, `sift`.

| lane_id | corpus | codec | bytes | python | node | sharded | mutations |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| `e8-e8.v1.d128.b8.q6.r10` | sift | `packed-residual-e8-e8` | 264 | True | True | True | True |
| `e8-e8.v1.d128.b8.q6.r14` | sift | `packed-residual-e8-e8` | 328 | True | True | True | True |
| `e8-e8.v1.d128.b8.q6.r16` | sift | `packed-residual-e8-e8` | 360 | True | True | True | True |
| `e8-e8.v1.d64.b8.q6.r10` | 20newsgroups | `packed-residual-e8-e8` | 134 | True | True | True | True |
| `e8-e8.v1.d64.b8.q6.r14` | 20newsgroups | `packed-residual-e8-e8` | 166 | True | True | True | True |
| `e8-e8.v1.d64.b8.q6.r16` | 20newsgroups | `packed-residual-e8-e8` | 182 | True | True | True | True |
| `e8-hp.v1.d128.b8.q6.r10` | sift | `packed-residual-e8-hp` | 262 | True | True | True | True |
| `e8-hp.v1.d128.b8.q6.r14` | sift | `packed-residual-e8-hp` | 326 | True | True | True | True |
| `e8-hp.v1.d128.b8.q6.r16` | sift | `packed-residual-e8-hp` | 358 | True | True | True | True |
| `e8-hp.v1.d64.b8.q6.r10` | 20newsgroups | `packed-residual-e8-hp` | 133 | True | True | True | True |
| `e8-hp.v1.d64.b8.q6.r14` | 20newsgroups | `packed-residual-e8-hp` | 165 | True | True | True | True |
| `e8-hp.v1.d64.b8.q6.r16` | 20newsgroups | `packed-residual-e8-hp` | 181 | True | True | True | True |

Python and Node product-path conformance on samples from real embeddings and SIFT; browser high-recall lane support is tracked separately.

## Promotion gate

Schema: `mycelium-high-recall-gate@1`; default unchanged: True; binding: False; default changed: False.

| candidate | kernel | evidence ready | recommended use | missing gates |
| --- | --- | --- | --- | --- |
| `e8-hp.v1.d64.b8.q6.r10` | `e8-hp` | True | `opt_in` | - |
| `e8-e8.v1.d64.b8.q6.r10` | `e8-e8` | True | `opt_in` | - |
| `e8-hp.v1.d64.b8.q6.r14` | `e8-hp` | True | `opt_in` | - |
| `e8-e8.v1.d64.b8.q6.r14` | `e8-e8` | True | `opt_in` | - |
| `e8-hp.v1.d64.b8.q6.r16` | `e8-hp` | True | `opt_in` | - |
| `e8-e8.v1.d64.b8.q6.r16` | `e8-e8` | True | `opt_in` | - |

Opt-in evidence gate for high-recall lanes. Passing evidence does not promote a default or bind a vote; the default 6+5 lane is unchanged and no default-change decision exists.

## Caveats

- Finite holdout: 5100 real-data queries (20 Newsgroups LSA and standardized digits; three folds each) plus 1500 distinct SIFT subset queries (fast mode uses fewer); zero failures is sample evidence, not a proof of one-in-a-trillion recall.
- SIFT uses a deterministic subset of 5,000 train rows per fold from SIFT1M and 500 test queries per fold (3 folds); exact top-10 truth is recomputed inside the subset because the stored neighbors refer to the full 1M base.
- Queries stay unquantized and search is an exhaustive flat scan in these measurements; index-specific recall and latency are out of scope.
- MSE is weighted by query count; bytes are fixed product-code bytes and do not include fit metadata or snapshot envelope overhead.
- Conformance covers Python and Node product snapshots on small samples from real embeddings and SIFT; browser high-recall lane support is a separate task.
- Existing lanes, defaults, codec formats, and snapshot formats are unchanged; these rows are opt-in measurement evidence only.

## Reproduce

```bash
python3 -m pip install h5py  # or set PYTHONPATH to an h5py install
PYTHONPATH=. python3 experiments/high_recall_evidence.py \
    --sift /workspace/data/sift-128-euclidean.hdf5
PYTHONPATH=. python3 -m experiments.lane_promotion_gate --high-recall
PYTHONPATH=. python3 experiments/high_recall_evidence.py --render-only \
    --gate labs/data/high_recall_gate_t278_631v2.json
PYTHONPATH=. python3 -m pytest -q tests/test_high_recall_evidence.py
```
