# T270-CORE-ZYMF3 - Rotation and 4D+ block-order sweep

Date: 2026-12-19
Receipt: `labs/data/rotation_sweep_t270_zymf3.json`

## Question

Do orthogonal rotations or 64D block permutations improve E8/D4/residual
quantization at identical bytes, especially near the high-recall shelf?
Existing Hadamard was negative on low-bit text lanes (T83), so this pass
rechecks real corpora across D4, E8, and residual configs, including
experimental high-bit residual probes.

## Method

- Corpora: 20newsgroups-lsa, sklearn-digits, repository-text-lsa, synthetic-clustered.
- Fixed k=10 stable top-k; transforms are applied to fit and query vectors.
- Transforms: identity, DCT-II, seeded Hadamard, seeded dense orthogonal QR, and two 64D block permutations (8x8 transpose and even/odd pairing).
- Exact distance truth is untransformed; orthogonal maps preserve distances up to float rounding.
- Configs: D4 6/8 bit, packed E8 6 bit, residual E8 6+5 and 6+8, plus local 6+12 / 6+16 probes.

## Best transform by corpus and config

| corpus | config | best | recall@10 | recall@1 | exact query rate | MSE |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 20newsgroups-lsa | d4-q6 | dct | 0.9726 | 0.9540 | 0.2020 | 1.331e-03 |
| 20newsgroups-lsa | d4-q8 | orthogonal-s123 | 0.9942 | 0.9940 | 0.6280 | 7.861e-05 |
| 20newsgroups-lsa | e8-q6 | hadamard-s123 | 0.9762 | 0.9600 | 0.2680 | 9.282e-04 |
| 20newsgroups-lsa | e8-q6r5 | orthogonal-s7 | 0.9994 | 0.9980 | 0.9420 | 1.995e-06 |
| 20newsgroups-lsa | e8-q6r8 | hadamard-s7 | 1.0000 | 1.0000 | 0.9940 | 2.913e-08 |
| 20newsgroups-lsa | e8-q6r12-local | orthogonal-s123 | 1.0000 | 1.0000 | 1.0000 | 1.040e-10 |
| 20newsgroups-lsa | e8-q6r16-local | dct | 1.0000 | 1.0000 | 1.0000 | 0.000e+00 |
| sklearn-digits | d4-q6 | perm-transpose8 | 0.9593 | 0.9333 | 0.1200 | 2.814e-01 |
| sklearn-digits | d4-q8 | perm-transpose8 | 0.9903 | 0.9867 | 0.5550 | 4.717e-02 |
| sklearn-digits | e8-q6 | perm-transpose8 | 0.9715 | 0.9600 | 0.1650 | 2.620e-01 |
| sklearn-digits | e8-q6r5 | hadamard-s7 | 0.9978 | 0.9950 | 0.8333 | 7.180e-04 |
| sklearn-digits | e8-q6r8 | hadamard-s123 | 1.0000 | 1.0000 | 0.9800 | 1.104e-05 |
| sklearn-digits | e8-q6r12-local | hadamard-s7 | 1.0000 | 1.0000 | 1.0000 | 3.848e-08 |
| sklearn-digits | e8-q6r16-local | hadamard-s7 | 1.0000 | 1.0000 | 1.0000 | 1.500e-10 |
| repository-text-lsa | d4-q6 | hadamard-s123 | 0.9843 | 0.9833 | 0.4033 | 1.269e-03 |
| repository-text-lsa | d4-q8 | dct | 0.9980 | 0.9967 | 0.8100 | 7.945e-05 |
| repository-text-lsa | e8-q6 | orthogonal-s7 | 0.9903 | 0.9900 | 0.4600 | 9.101e-04 |
| repository-text-lsa | e8-q6r5 | hadamard-s123 | 0.9997 | 1.0000 | 0.9633 | 1.792e-06 |
| repository-text-lsa | e8-q6r8 | hadamard-s1 | 1.0000 | 1.0000 | 0.9900 | 2.511e-08 |
| repository-text-lsa | e8-q6r12-local | hadamard-s123 | 1.0000 | 1.0000 | 1.0000 | 9.600e-11 |
| repository-text-lsa | e8-q6r16-local | dct | 1.0000 | 1.0000 | 1.0000 | 0.000e+00 |
| synthetic-clustered | d4-q6 | dct | 0.9075 | 0.8375 | 0.0000 | 1.416e-01 |
| synthetic-clustered | d4-q8 | hadamard-s42 | 0.9785 | 0.9650 | 0.2175 | 8.567e-03 |
| synthetic-clustered | e8-q6 | dct | 0.9213 | 0.8825 | 0.0025 | 1.036e-01 |
| synthetic-clustered | e8-q6r5 | orthogonal-s123 | 0.9962 | 0.9975 | 0.7925 | 2.220e-04 |
| synthetic-clustered | e8-q6r8 | dct | 0.9998 | 1.0000 | 0.9625 | 3.058e-06 |
| synthetic-clustered | e8-q6r12-local | dct | 1.0000 | 1.0000 | 1.0000 | 1.179e-08 |
| synthetic-clustered | e8-q6r16-local | dct | 1.0000 | 1.0000 | 1.0000 | 4.600e-11 |

## High-recall shelf highlights

| corpus | config | identity recall@10 | best transform | best recall@10 | identity MSE | best MSE | MSE change |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: |
| 20newsgroups-lsa | d4-q8 | 0.9908 | orthogonal-s123 | 0.9942 | 1.383e-04 | 7.861e-05 | -43.2% |
| 20newsgroups-lsa | e8-q6 | 0.9666 | hadamard-s123 | 0.9762 | 1.818e-03 | 9.282e-04 | -48.9% |
| 20newsgroups-lsa | e8-q6r5 | 0.9976 | orthogonal-s7 | 0.9994 | 5.133e-06 | 1.995e-06 | -61.1% |
| 20newsgroups-lsa | e8-q6r8 | 1.0000 | hadamard-s7 | 1.0000 | 7.188e-08 | 2.912e-08 | -59.5% |
| 20newsgroups-lsa | e8-q6r12-local | 1.0000 | orthogonal-s123 | 1.0000 | 2.770e-10 | 1.040e-10 | -62.5% |
| sklearn-digits | d4-q8 | 0.9592 | perm-transpose8 | 0.9903 | 1.588e-01 | 4.717e-02 | -70.3% |
| sklearn-digits | e8-q6 | 0.8765 | perm-transpose8 | 0.9715 | 2.734e+00 | 2.620e-01 | -90.4% |
| sklearn-digits | e8-q6r5 | 0.9912 | hadamard-s7 | 0.9978 | 1.118e-02 | 7.180e-04 | -93.6% |
| sklearn-digits | e8-q6r8 | 0.9987 | hadamard-s123 | 1.0000 | 1.465e-04 | 1.104e-05 | -92.5% |
| sklearn-digits | e8-q6r12-local | 1.0000 | hadamard-s7 | 1.0000 | 5.816e-07 | 3.848e-08 | -93.4% |
| repository-text-lsa | d4-q8 | 0.9947 | dct | 0.9980 | 1.002e-04 | 7.945e-05 | -20.7% |
| repository-text-lsa | e8-q6 | 0.9820 | orthogonal-s7 | 0.9903 | 1.213e-03 | 9.101e-04 | -25.0% |
| repository-text-lsa | e8-q6r5 | 0.9997 | hadamard-s123 | 0.9997 | 2.673e-06 | 1.792e-06 | -33.0% |
| repository-text-lsa | e8-q6r8 | 1.0000 | hadamard-s1 | 1.0000 | 3.736e-08 | 2.511e-08 | -32.8% |
| repository-text-lsa | e8-q6r12-local | 1.0000 | hadamard-s123 | 1.0000 | 1.450e-10 | 9.600e-11 | -33.8% |
| synthetic-clustered | d4-q8 | 0.9765 | hadamard-s42 | 0.9785 | 9.299e-03 | 8.567e-03 | -7.9% |
| synthetic-clustered | e8-q6 | 0.9165 | dct | 0.9213 | 1.192e-01 | 1.036e-01 | -13.1% |
| synthetic-clustered | e8-q6r5 | 0.9952 | orthogonal-s123 | 0.9962 | 2.694e-04 | 2.220e-04 | -17.6% |
| synthetic-clustered | e8-q6r8 | 0.9998 | dct | 0.9998 | 3.738e-06 | 3.058e-06 | -18.2% |
| synthetic-clustered | e8-q6r12-local | 1.0000 | dct | 1.0000 | 1.443e-08 | 1.179e-08 | -18.3% |

## Findings

The gain comes from orthogonal mixing itself: DCT-II, seeded Hadamard,
and dense seeded QR all reduce reconstruction MSE substantially at the
same code bytes on the real corpora. DCT or dense QR sometimes edges
out Hadamard on one corpus/config, but no one basis wins everywhere.
Permutations are mixed: even/odd pairing mostly ties identity, while the
8x8 transpose helps structured pixels (digits) and some other rows but
loses on many configs. Re-blocking alone is not a universal win.

Decision: keep existing opt-in Hadamard as the shipped transform and do
not add a new transform in this task. Hadamard already captures the
orthogonal-mixing gain without storing a matrix or adding a SciPy/QR
dependency. DCT/QR would require matching Python/Node/Rust transform
contracts for only inconsistent marginal difference. The default lane
and existing identity/Hadamard hashes stay unchanged.

## Transform win/loss counts

| transform | recall@10 wins | losses | ties | real-corpus wins |
| --- | ---: | ---: | ---: | ---: |
| dct | 14 | 4 | 10 | 12 |
| hadamard-s1 | 12 | 6 | 10 | 12 |
| hadamard-s123 | 14 | 5 | 9 | 12 |
| hadamard-s42 | 15 | 4 | 9 | 12 |
| hadamard-s7 | 13 | 5 | 10 | 12 |
| orthogonal-s123 | 13 | 7 | 8 | 11 |
| orthogonal-s7 | 13 | 5 | 10 | 12 |
| perm-even-odd | 0 | 0 | 28 | 0 |
| perm-transpose8 | 11 | 8 | 9 | 9 |

Read the per-corpus/config deltas in the receipt before promoting any
transform. A transform is kept opt-in only when it clears the lane
promotion gates on more than one real corpus; noise-scale single-run
gains do not change the default lane. This sweep uses one deterministic
split per corpus; a promotion vote still needs its multi-seed gate.

## Reproduce

```bash
PYTHONPATH=. python3 -m experiments.rotation_sweep
PYTHONPATH=. python3 -m pytest -q tests/test_0_5_transforms.py
```

## Notes

- Timings are from a shared VM and are comparative only.
- `e8-q6r12-local` and `e8-q6r16-local` are probe rows, not a shipped codec.
- Existing identity and Hadamard transform IDs, seeds, and hashes are unchanged.
