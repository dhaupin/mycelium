# Phase 0 conformance harness

Verdict: **parity**

Corpus: `experiments/conformance/golden/corpus.json` (6 x 64D, 32457 bytes of golden files).

| lane | codec | bytes | codes sha256 | decoded sha256 | top-1 |
| --- | --- | ---: | --- | --- | --- |
| d4_6 | packed-d4 | 48 | `0b6a5cacf71f8d2f` | `7b27cc6ea692217e` | vec-000 |
| e8_6_5 | packed-residual-e8 | 93 | `60c473c2637da806` | `9f570d1836b1889c` | vec-000 |
| e8_7_5 | packed-residual-e8 | 101 | `97061fdf6ed0738c` | `145a932af8e4a287` | vec-000 |
| e8_e8_6_10 | packed-residual-e8-e8 | 134 | `bbbf3da2c7bfd061` | `82c1139dddf9aa55` | vec-000 |
| e8_hp_6_10 | packed-residual-e8-hp | 133 | `f91caf0f235ff822` | `d951bb8cea3ec205` | vec-000 |

Checks: 185/185 passed.

Snapshot mutations rejected by both readers: 7/8 (one checksum-free variant is accepted and caught by its changed digest).
Delta mutations rejected by both readers: 4/4.
Product export codes match the golden lane: True.

## Format invariants

- `node-padded-base-bits` (same-bytes): dim=16 7+5, Python writes 29 bytes; Node encodes the same bytes as Python.

## Reproduce

```bash
python -m experiments.conformance
python -m pytest tests/test_conformance.py -q
```
