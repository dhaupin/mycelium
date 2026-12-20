# Native default codec batch decode: decode_into and borrowed PyBytes

Date: 2026-12-20. Scope: one shared 2-vCPU x86_64 runner, 1024 deterministic
Gaussian vectors at 64D and 128D (`seed=20261220`), default codecs
`packed-d4` (6 bits), `packed-e8` (6 bits), and `packed-residual-e8` (6+5).
This is a local speed result, not a production latency claim.

## Baseline

`experiments/native_default_batch_speed.py` measures the pure Python batch
path, the native wrapper, and the direct PyO3 batch call for encode and decode.
Every row checks exact codes and decoded bytes against Python, scalar/batch
parity, empty batches, and shape, dtype, and C-contiguity.

Before this change, on CPU 0 (minimum of 7 trials, milliseconds):

| dim | codec | Python encode | native encode | direct encode | Python decode | native decode | direct decode |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 64D | d4-6 | 1.868 | 1.368 | 1.497 | 0.681 | 0.546 | 0.394 |
| 64D | e8-6 | 3.804 | 2.598 | 3.173 | 1.022 | 0.558 | 0.466 |
| 64D | e8-6+5 | 4.782 | 4.445 | 4.187 | 0.954 | 0.862 | 0.700 |
| 128D | d4-6 | 3.849 | 2.458 | 2.382 | 1.377 | 0.761 | 0.674 |
| 128D | e8-6 | 7.074 | 5.080 | 4.986 | 1.882 | 0.790 | 0.724 |
| 128D | e8-6+5 | 6.877 | 7.542 | 7.386 | 1.637 | 1.361 | 1.250 |

The baseline native decode path copied each input `bytes` into a Rust
`Vec<Vec<u8>>`, decoded each row into a new `Vec<f64>`, and copied every row
again through `PyArray2::from_vec2`. The wrapper also validated the code list
in Python before the call.

## Change

- `D4Codec`, `E8BaseCodec`, and `E8Codec` now expose `decode_into`, which writes
  one decoded row directly into an output slice with the same arithmetic order
  as `decode`. `decode` keeps its allocation wrapper and calls `decode_into`.
- `NativeD4`, `NativeE8Base`, and `NativeE8` `decode_batch` now take
  `Vec<Bound<PyBytes>>`, borrow each input byte string without copying, allocate
  one contiguous `PyArray2<f64>`, and fill rows in place with `decode_into`.
- A reusable encode scratch was tested, then removed because the pinned
  alternating run measured no gain: wrapper encode 0.94x-1.03x (median 1.01x)
  and direct encode 0.96x-1.03x (median 1.01x) in the earlier six-round run.
  Default encode code, code widths, code bytes, and decoded outputs are
  unchanged.

## Results

Eight alternating pinned rounds on CPU 0, 9 repeats per round, order reversed
each round. Each number is the median of the per-round speedup ratios.

| dim | codec | wrapper before ms | wrapper after ms | wrapper speedup | direct before ms | direct after ms | direct speedup |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 64D | d4-6 | 0.551 | 0.441 | 1.20x | 0.459 | 0.339 | 1.35x |
| 64D | e8-6 | 0.571 | 0.452 | 1.28x | 0.467 | 0.358 | 1.35x |
| 64D | e8-6+5 | 0.852 | 0.776 | 1.11x | 0.738 | 0.652 | 1.12x |
| 128D | d4-6 | 0.872 | 0.782 | 1.09x | 0.769 | 0.641 | 1.19x |
| 128D | e8-6 | 1.015 | 0.813 | 1.24x | 0.956 | 0.693 | 1.43x |
| 128D | e8-6+5 | 1.645 | 1.429 | 1.13x | 1.487 | 1.308 | 1.13x |

Summary:

- Wrapper decode: 1.09x-1.28x across rows, median 1.16x.
- Direct decode: 1.12x-1.43x across rows, median 1.27x.
- Wrapper encode: 1.00x-1.03x, median 1.02x (unchanged code).
- Direct encode: 0.91x-1.02x, median 0.99x (unchanged code).

The normal pinned run after the change measured native decode at 1.34x-2.28x
faster than the pure Python path across the six rows. Encode stays within
shared-runner noise of the baseline because it was not changed.

## Verification

- `cargo check --features python`: passed.
- `cargo test --workspace`: passed, including the new
  `default_codec_decode_into_matches_scalar` test for all three codecs. The test
  compares `decode_into` with `decode`, and checks truncated codes and wrong
  output lengths fail.
- `MYCELIUM_NATIVE=on python3 -m pytest -q tests/test_native_bridge.py
  tests/test_packed_e8.py tests/test_0_5_codec_speed.py tests/test_packed.py`:
  129 passed with the candidate extension.
- The normal and alternating receipts report matching code and decoded SHA-256
  hashes between baseline and candidate, distinct native extensions, and pinned
  rounds.
- `python3 scripts/check_docs.py`, `python3 scripts/task_ids.py check`,
  `python3 scripts/generate_releases.py --check`, `python3
  scripts/check_release.py`, and `git diff --check` passed.

## Reproduce

```bash
# Baseline extension was built from the unmodified tree:
# CARGO_TARGET_DIR=/tmp/baseline cargo build --release --features python
# cp /tmp/baseline/release/libmycelium_core.so /tmp/baseline/mycelium_core.so

PYTHONPATH=.:/tmp/baseline python3 experiments/native_default_batch_speed.py \
  --cpu 0 --out labs/data/native_default_batch_speed_baseline.json

# Candidate extension:
# CARGO_TARGET_DIR=/tmp/candidate cargo build --release --features python
# cp /tmp/candidate/release/libmycelium_core.so /tmp/candidate/mycelium_core.so

PYTHONPATH=.:/tmp/candidate python3 experiments/native_default_batch_speed.py \
  --cpu 0 --baseline-receipt labs/data/native_default_batch_speed_baseline.json \
  --out labs/data/native_default_batch_speed.json

PYTHONPATH=.:/tmp/candidate python3 experiments/native_default_batch_speed.py \
  --alternating-median --baseline-source . \
  --baseline-native-dir /tmp/baseline \
  --candidate-source . --candidate-native-dir /tmp/candidate \
  --rounds 8 --trials 9 --cpu 0 \
  --out labs/data/native_default_batch_speed_alternating.json
```

Receipts: `labs/data/native_default_batch_speed_baseline.json`,
`labs/data/native_default_batch_speed.json`, and
`labs/data/native_default_batch_speed_alternating.json`.

## Limits

- This runner is shared. One earlier alternating run overlapped other CPU-heavy
  jobs and produced noise on unchanged encode rows. The reported speedups come
  from the clean pinned CPU 0 run with 8 rounds and 9 repeats, but small
  differences are still within host noise.
- The workload is 1024 vectors at 64D and 128D only. It does not cover larger
  batches, higher dimensions, or multi-threaded callers.
- Default native encode is near the Python batch path on these cases. A faster
  Rust lattice quantizer or a batch buffer API is separate future work.
