# E1 Rust core edge hunt

Date: 2026-12-11
Scope: `crates/mycelium-core` at `0bb05c8` (D4/E8 codecs, `MYCS3` snapshot
parsing, `MYCD3` delta parsing, PyO3 and WASM-facing surfaces).
Oracle: the Python reference in `mycelium/store/packed.py`,
`mycelium/store/delta.py`, and `mycelium/portable.py`.

Environment: rustc/cargo 1.85.0, Python 3.13.15, numpy 2.5.5, Linux x86_64.

## Verdict

The Rust core matches the Python oracle on every well-formed input in the
matrix and is deliberately stricter on malformed input. Two real failures were
found and fixed; two low-severity gaps remain:

| # | Finding | Class | Severity |
| --- | --- | --- | --- |
| 1 | Finite but out-of-range coordinates overflow `i64` and panic in `nearest_d4`/`nearest_d8`; release builds wrap and can emit different bytes than Python | crash + silent-corruption | **high** |
| 2 | A zlib manifest stream with trailing bytes is accepted (`MYCS2`/`MYCS3`); Python rejects it | bug | **medium** |
| 3 | `MYCD3` payload bytes are not validated as UTF-8 JSON; Python rejects malformed payloads | gap | low |
| 4 | `E8Codec::decode` accepts a code longer than `code_nbytes`; Python rejects some over-long codes | gap | low |

Findings 1 and 2 are fixed and covered by un-ignored regression tests in
`crates/mycelium-core/tests/edge_contract.rs`. Findings 3 and 4 remain reported
only: 3 is a deliberate byte-level split (host owns JSON), and 4 cannot occur
when a reader slices codes by the manifest's `code_nbytes`.

## Method

A temporary cross-language probe drove the same inputs through both runtimes
and compared accept/reject plus exact bytes:

- 14 codec cases (D4 at 4/6 bits, E8 at 2+2/6+5 bits, dims 8 and 64, random,
  exact half-integer ties, 360 fuzzed parity-tie points, zero-variance fits,
  NaN/Inf, `1e300`, `1e18`, `1e-300`, truncated/over-long codes).
- 36 snapshot cases (empty, short header, magic-only, bad magic, `MYCS4`,
  truncated manifest/codes/checksum, checksum and code flips, trailing bytes,
  `MYCS1`/`MYCS2`, zlib trailing/truncation, duplicate keys, count mismatch,
  `code_nbytes` mismatch, wrong dim, dim 0, wrong version/format/metric,
  negative/float count, missing keys/payloads, `NaN`/`Infinity` JSON literals,
  huge length fields, empty and single-record snapshots).
- 35 delta cases (empty, magic-only, bad magic, truncated header/key/payload/
  vector/CRC, bad CRC, unknown op, delete-with-payload/vector, invalid UTF-8
  key, malformed payload JSON, huge dim/key/payload lengths, trailing partial
  header, duplicate keys, delete-then-put, `MYCD1`/`MYCD2`/`MYCD3`, empty key,
  zero payload, put without vector).

The probe and its Rust example were scratch files under `/tmp` and were removed
before the commit. The retained reproduction is
`crates/mycelium-core/tests/edge_contract.rs`.

Result: 35 divergences, of which 31 are Rust rejecting input that Python
tolerates (expected and documented below), 2 are finding 1, 1 is finding 2, and
1 is finding 3.

## Finding 1: `i64` overflow on finite out-of-range coordinates

Hypothesis: the packed codecs convert scaled coordinates to `i64` with a bare
`as` cast and sum them without a range check, so a finite vector far outside
the fitted scale overflows.

Observed (debug / `cargo test` profile):

```text
thread 'finite_extreme_vector_encode_must_not_panic' panicked at
crates/mycelium-core/src/codec.rs:33:9: attempt to add with overflow
```

`nearest_d4` (line 33) and `nearest_d8` accumulate `sum += rounded[index]`;
`round_even(v) as i64` saturates to `i64::MAX`/`i64::MIN`, and either the sum or
the parity repair (`codec.rs:41`, `rounded[selected] += 1`) overflows.

Reproduce:

```sh
cargo test --test edge_contract -- --ignored finite_extreme_vector_encode_must_not_panic
```

Release builds do not panic; they wrap and silently disagree with Python. With
a zero-variance fit (`scale` floors at `1e-9`) and vector `[1e10; 8]`:

```sh
cargo build --release --features python
mkdir -p /tmp/pyext_rel
cp target/release/libmycelium_core.so /tmp/pyext_rel/mycelium_core.so
PYTHONPATH=/tmp/pyext_rel python - <<'PY'
import json, mycelium_core as m
manifest = json.dumps({"codec":"packed-d4","dim":8,"bits":6,"n_blocks":2,
    "offset":32,"mask":63,"code_nbytes":6,"center":[0.0]*8,"scale":[1e-9,1e-9]})
print("rust:", m.encode_d4(manifest, [1e10]*8).hex())
PY
```

Python oracle for the same manifest:

```sh
python - <<'PY'
import numpy as np
from mycelium.store.packed import PackedD4Codec
c = PackedD4Codec(8, 6); c.center = np.zeros((2, 4)); c.scale = np.array([1e-9, 1e-9])
print("python:", c.encode([1e10]*8).hex())
PY
```

Result: Rust release prints `ffffffffffff`, Python prints `411004411004`. The
same root cause exists in the E8 base (`nearest_d8`) and in the E8 unit repair
sum.

Impact:

- The PyO3 binding surfaces the debug panic as
  `pyo3_runtime.PanicException: attempt to add with overflow`. `PanicException`
  derives from `BaseException`, not `Exception`, so a host `except Exception`
  handler does not catch it and a host process can die on a bad vector.
- WASM builds trap instead of returning an error.
- Release builds are worse than a crash for the cross-language contract: they
  return a code that differs from the Python oracle for the same input.

Reachability: not limited to `1e18`. Any block whose fitted `scale` is tiny
(the `fit` floor is `1e-9`) overflows once a later vector is roughly `9.2e9`
away from the block center. Zero-variance or sparse blocks make this reachable
with ordinary large values.

Suggested fix: reject a vector whose scaled coordinate magnitude cannot be
represented, or clamp the rounded value to a safe integer bound before summing
(e.g. `i64::from(limit) + 2`) and use checked/saturating arithmetic. Either way
the encode should return `Error`, never panic, and the release and debug paths
must agree.

## Finding 2: zlib manifest trailing bytes accepted

Hypothesis: `flate2::read::ZlibDecoder::read_to_end` stops at the end of the
zlib stream and ignores bytes that follow it, so a manifest section with
trailing garbage is accepted.

Observed: a `MYCS2` file whose manifest section is `zlib(manifest) + b"GARBAGE"`
parses in Rust and is rejected by Python (`trailing bytes in mycelium portable
manifest`). The same holds for `MYCS3` after re-signing, because the SHA-256
covers the garbage too.

Reproduce:

```sh
cargo test --test edge_contract -- --ignored zlib_manifest_trailing_bytes_must_be_rejected
```

This contradicts `docs/FORMAT.md` section 1 ("A reader must reject ... trailing
bytes") and the Python reader, which checks `decompressobj().unused_data`.

Suggested fix: after `read_to_end`, compare `decoder.total_in()` with
`manifest_zlib.len()` and reject a short read, or use `flate2::bufread` and
assert the input buffer is exhausted.

## Finding 3: `MYCD3` payload bytes are not JSON-validated (gap)

Rust `read_delta` stores `payload: Vec<u8>` and never parses it. Python
`read_delta` decodes UTF-8 and `json.loads`, so:

| payload bytes | Rust | Python |
| --- | --- | --- |
| `{` | accept | `JSONDecodeError` |
| `\xff` | accept | `UnicodeDecodeError` |

This is consistent with the crate's byte-level contract (the host owns JSON),
but it is a behavior change if Rust becomes the shared reader for the Python
path. Class: gap, severity low. Either validate payloads in `read_delta` or
document that payload validation is the caller's job.

## Finding 4: over-long E8 code accepted (gap)

`E8Codec::decode` checks `code.len() < code_nbytes` but ignores extra bytes.
Python `PackedResidualE8Codec.decode` slices `code[base_nbytes+residual_nbytes:]`
and calls `np.frombuffer`, which raises when the trailing slice is not a
multiple of 4 bytes. A code with two extra bytes is accepted by Rust and
rejected by Python. Readers slice by the manifest's `code_nbytes`, so this is
not reachable from a parsed snapshot. Class: gap, severity low. Consider
requiring `code.len() == code_nbytes`.

## What the Rust core gets right

These divergences are Rust rejecting input the Python oracle tolerates. They
match `docs/FORMAT.md` and should stay:

| Surface | Rust rejects, Python accepts |
| --- | --- |
| vectors | `NaN`, `+Inf`, `-Inf` before encode (FORMAT §4.3) |
| codes | a code shorter than `code_nbytes` |
| snapshot manifest | duplicate keys, `count != len(keys)`, `count * code_nbytes != len(codes)`, `code_nbytes` disagreeing with the codec, `dim == 0`, `version != 2`, wrong `format`, wrong `metric`, missing `keys`/`payloads`, negative or float `count` |
| snapshot JSON | `NaN`/`Infinity` literals (not valid JSON) |
| delta | a delete that carries a payload or vector, invalid UTF-8 keys, unknown ops, bad CRC, declared lengths beyond the frame |

Migration note: a malformed or legacy file that the current Python reader
tolerates will fail closed under the Rust reader. That is the intended
direction, but it should be stated in the release notes when the reader is
switched.

## Contract checks that matched exactly

- D4 encode/decode bytes at 4 and 6 bits, dims 8 and 64.
- E8 base+residual encode/decode at 2+2, 3+3, and 6+5 bits, dims 8 and 64,
  including 360 fuzzed exact half-integer parity-tie vectors. No tie-order
  divergence was found between Rust's stable sort and Python's `argsort`.
- `MYCS3`/`MYCS2`/`MYCS1` accept path, codes section, and manifest content.
- `MYCD1`/`MYCD2`/`MYCD3` accept path, record fields, and float32 vector bits.
- Empty snapshot, empty journal, single-record snapshot, single put/delete.
- Huge manifest/codes/delta length fields fail closed in both runtimes.

## Tests added

`crates/mycelium-core/tests/edge_contract.rs`:

- 9 green tests that lock in reader strictness and round-trips: truncation,
  trailing bytes, checksum/code tamper, legacy variants, semantic manifest
  errors, `code_nbytes` vs codec, non-finite vectors, empty/single-record
  snapshots, malformed delta frames, and all three delta versions.
- 2 `#[ignore]`d deterministic reproductions for findings 1 and 2. They fail
  today and should be un-ignored after the fixes.

## Commands run

```sh
cargo test --workspace                                   # pass (2 ignored)
cargo test --test edge_contract -- --ignored             # both repros fail
cargo clippy --workspace --all-targets -- -D warnings    # clean
cargo check --features python                            # clean
cargo check --no-default-features --features wasm \
  --target wasm32-unknown-unknown                        # clean
```

## Next

Fix finding 1 with checked arithmetic or a range rejection in
`nearest_d4`/`nearest_d8`, then un-ignore
`finite_extreme_vector_encode_must_not_panic`. Finding 2 is a two-line
`total_in()` check in `format.rs`; un-ignore
`zlib_manifest_trailing_bytes_must_be_rejected` with it.

## Resolution

`73b971b` fixes the two real failures:

- D4 and E8 encoding reject scaled coordinates outside the safe `f64` integer
  range with a named error instead of overflowing `i64`. `nearest_d4` and
  `nearest_d8` accumulate parity in `i128`.
- The legacy zlib reader checks `ZlibDecoder::total_in()` and rejects trailing
  bytes after the compressed manifest stream.

Both former repros are un-ignored and pass in `cargo test --workspace`.
Findings 3 and 4 stay as documented gaps, not crashes.
