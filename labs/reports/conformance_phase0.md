# Phase 0 conformance harness

Verdict: **parity**

Corpus: `experiments/conformance/golden/corpus.json` (6 x 64D, 32476 bytes of golden files).

| lane | codec | bytes | codes sha256 | decoded sha256 | top-1 |
| --- | --- | ---: | --- | --- | --- |
| d4_6 | packed-d4 | 48 | `0b6a5cacf71f8d2f` | `87a1100d10d7153a` | vec-000 |
| e8_6_5 | packed-residual-e8 | 93 | `fc4d5177d6bcfbc1` | `7b2f378f8f8dc8c0` | vec-000 |
| e8_7_5 | packed-residual-e8 | 101 | `a5deb4778fe375da` | `55d42da43538590f` | vec-000 |
| e8_e8_6_10 | packed-residual-e8-e8 | 134 | `fafa1b5ee859dfe2` | `d1f2a4fa6fc5d081` | vec-000 |
| e8_hp_6_10 | packed-residual-e8-hp | 133 | `54ad535b3332d2a1` | `d41aa6efba1d4d28` | vec-000 |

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
