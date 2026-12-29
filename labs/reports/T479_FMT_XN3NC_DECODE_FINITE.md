# T479-FMT-XN3NC: residual decode fails closed on a non-finite scale

Date: 2026-12-29
Task: `T479-FMT-XN3NC`
Issue: [dhaupin/mycelium#330](https://github.com/dhaupin/mycelium/issues/330)
Sources: theorums `decode-fuzz-64` and `version-compat-64` threads
Files: `mycelium/store/packed.py`, `mycelium/store/codec_hp.py`, `mycelium/db.py`,
`tests/test_format_hardening.py`

## Hypothesis

`packed-residual-e8` and the two high-precision residual codecs store a
per-vector residual scale as four raw float32 bytes in every code. Decode read
those bytes with `view(np.float32)` and multiplied, so any payload whose
exponent bits are all ones decoded to `NaN`/`Inf` and poisoned every distance
that used the row. A code is a fixed-width byte string with no checksum of its
own, so decode has to be total: a valid length is not evidence of valid
content. Decode should raise `ValueError` instead of returning a non-finite
vector.

## Reproduce

```bash
python -m pytest -q tests/test_format_hardening.py
MYCELIUM_NATIVE=on python -m pytest -q tests/test_native_bridge.py
MYCELIUM_NATIVE=shadow python -m pytest -q tests/test_native_bridge.py
python -m pytest -q
```

## Result: the gap was real on every residual codec

Fit 256 x 64D on a seeded normal corpus, then decode three payloads of the
exact code width:

| codec | width | all-ones payload, before | after | all-zero payload | valid code |
| --- | --- | --- | --- | --- | --- |
| `packed-residual-e8` 6+5 | 109 B | non-finite vector, no error | `ValueError: residual scale must be finite` | finite | unchanged bytes |
| `packed-residual-e8-hp` 12 | 165 B | non-finite vector, no error | `ValueError: residual scale must be finite` | finite | unchanged bytes |
| `packed-residual-e8-e8` 5 | 110 B | non-finite vector, no error | `ValueError: residual scale must be finite` | finite | unchanged bytes |
| `packed-d4` q8 | 64 B | finite (no payload scale) | finite | finite | unchanged bytes |

`packed-d4` and the base `packed-e8` codec keep their scale in the fitted
codec, not in the payload, so a corrupted payload only changes bounded integer
units. They were clean before and stay clean; they now also reject a non-finite
decode result, which costs one `np.isfinite` pass on the decode path.

A seeded sweep of 200 random payloads per residual codec never returned a
non-finite vector: each one either decodes finite or raises. Before the fix,
`decode` returned `NaN`/`Inf` and `decode_batch` returned a matrix with
non-finite rows, so `search` ranked by `NaN` distances and a row silently
vanished from results.

## What changed

- `_decode_scale` and the residual reconstruct in `mycelium/store/codec_hp.py`,
  and the residual scale/reconstruct in `mycelium/store/packed.py`, reject a
  non-finite scale and a non-finite result with `ValueError`.
- The native PyO3 path (`MYCELIUM_NATIVE=on`) is wrapped by the same check.
  The native kernel returns the non-finite vector rather than raising, so the
  guard is what makes the two paths agree. Shadow mode compares the pure result
  against native and still passes.
- `MyceliumDB.verify()` decodes stored compact codes in 4,096-code chunks and
  names the first key that does not decode, so a corrupt row cannot pass as
  `ok`. The decode is bounded: a 20,000 x 64D compact store verifies in 0.171 s
  including the new pass.
- The JavaScript core has the same guard: `shared/codec-core.js` reads the
  float32 trailer through `assertFiniteScale` and checks the reconstructed
  vector in `decodeE8Into`, `decodeE8HPInto`, and `decodeE8E8Into`, so the Node
  and browser readers reject the same payloads as Python. The generated
  `web/public/js/codec-core.js` copy is regenerated from the shared file.

## Tests

`tests/test_format_hardening.py` gains three cases:

- `test_residual_decode_rejects_non_finite_scale` (three codecs, single and
  batch, valid code unchanged).
- `test_residual_decode_seeded_sweep_never_returns_non_finite` (200 payloads per
  codec: finite or `ValueError`, never a non-finite vector).
- `test_verify_reports_a_corrupt_compact_code` (a NaN scale byte on one row
  fails `verify()` and names the key).

## Gates

- `tests/test_format_hardening.py`: 21 passed.
- `tests/codec_shared.test.mjs`: 23 passed; full Node suite 393 tests, 0 failed.
- `tests/test_format_freeze.py`, `tests/test_native_bridge.py`,
  `tests/test_db.py`, `tests/test_db_contract.py`,
  `tests/test_codec_contract.py`, `tests/test_portable4.py`: 85 passed.
- Full suite: 4,965 passed, 21 skipped (258 s) with the native wheel installed.
- `python scripts/check_docs.py`: 507 files, 0 missing links, 0 heading-anchor
  issues, 0 version drift.

## Compatibility

No byte changes: the encoder is untouched, and a valid code decodes to the same
float64 vector as before. Only a payload that previously produced `NaN`/`Inf`
now raises. `docs/FORMAT_PORTABLE.md` and `docs/FORMAT_CODECS.md` record the
rule, and the theorums `version-compat-64` result (previous-release codes
decode byte-identically on the current release) is recorded in the
compatibility section.

## Not fixed here

- `packed-d4` and `packed-e8` payloads carry no per-vector scale, so a corrupt
  payload still decodes to a wrong-but-finite vector. That is a data-integrity
  problem for a snapshot checksum, not a codec contract violation; `MYCS3`
  and `MYCS4` already checksum the snapshot.
- The JavaScript guard was added in the same change and covered by
  `tests/codec_shared.test.mjs` (23 pass) and the full Node suite (393 tests,
  392 pass, 1 skipped).
