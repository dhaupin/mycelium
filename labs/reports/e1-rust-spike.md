# E1 Rust spike parity report

Date: 2026-12-10
Scope: the codec crate (now `mycelium-db`), packed formats, CRC, `MYCS3`
envelope, `MYCD3` frames, PyO3 binding, WASM binding, and benchmark harness.

> **Status update (2026-12-16):** follow-ups 1 and 4 landed. Phase 3 uses the
> PyO3 bridge, the native wheel ships on Linux x86_64, Linux aarch64, macOS
> arm64, and Windows x86_64, and `cargo test --workspace` runs in CI. The
> browser stays on the JavaScript codec; the WASM no-go stands.

## Verdict

**Go for the native Rust core and PyO3 path.** The crate reproduces every golden
vector byte for byte, compiles as a Python extension, and is materially faster
than both current runtimes.

**No-go for replacing the browser JavaScript codec with WASM in E1.** The
codec-only WASM build is about 57 KiB gzip plus 2 KiB of glue, versus 3.2 KiB
gzip for `shared/codec-core.js`. Its speed is mixed: E8 encode is faster, D4
decode is slower, and the browser budget is not defined yet. Keep the JavaScript
codec in the browser until a codec-only build is smaller or a measured workload
pays for the download.

## Parity evidence

| Check | Result |
| --- | --- |
| `cargo test --workspace` | 2 unit + 5 integration tests pass |
| Packed E8 golden vectors | 4 cases / 8 vectors: encode bytes and Node-order float32 decode match |
| Conformance lanes | 3 lanes / 6 vectors: code bytes and decoded SHA-256 match |
| `MYCS3` envelope | rebuild is byte-identical; checksum and truncation rejected |
| `MYCD3` journal | 4 records; re-encode is byte-identical; corrupt CRC rejected |
| PyO3 smoke | D4, E8, snapshot, and delta checks pass |
| WASM smoke | D4 and E8 encode/decode match the JavaScript core |

Commands:

```sh
cargo test --workspace
cargo build --release --features python
PYTHONPATH=/tmp/mycelium_py python -m experiments.rust_binding_check
cargo build --target wasm32-unknown-unknown --release \
  --no-default-features --features wasm
wasm-bindgen --target nodejs --out-dir /tmp/mycelium_wasm_codec \
  target/wasm32-unknown-unknown/release/mycelium_core.wasm
wasm-opt -Oz /tmp/mycelium_wasm_codec/mycelium_core_bg.wasm \
  -o /tmp/mycelium_wasm_codec/mycelium_core_bg.wasm
node experiments/rust_wasm_check.mjs /tmp/mycelium_wasm_codec
```

## Performance

500 iterations over the six conformance vectors, nanoseconds per operation.
`labs/reports/e1-rust-spike-bench.json` is the machine-readable result.

| Lane | Runtime | Encode | Decode |
| --- | --- | ---: | ---: |
| d4_6 | Rust native | 1,015 | 478 |
| d4_6 | Rust WASM | 3,286 | 1,944 |
| d4_6 | Node JS | 3,862 | 1,248 |
| d4_6 | Python | 200,625 | 45,284 |
| e8_6_5 | Rust native | 2,368 | 763 |
| e8_6_5 | Rust WASM | 3,745 | 2,500 |
| e8_6_5 | Node JS | 8,748 | 2,226 |
| e8_6_5 | Python | 486,737 | 50,441 |
| e8_7_5 | Rust native | 2,468 | 821 |
| e8_7_5 | Rust WASM | 2,919 | 1,660 |
| e8_7_5 | Node JS | 5,348 | 1,895 |
| e8_7_5 | Python | 493,894 | 50,762 |

Native Rust is roughly 2-4x faster than Node on these kernels and roughly 200x
faster than the pure-Python per-vector codec oracle. The 200x is a codec-kernel
result, not an end-to-end database claim. The Python column runs
`mycelium/store/packed.py`, whose `encode_batch` and `decode_batch` are Python
loops; WAL, fsync, indexing, JSON, and process overhead dominate real
put/search latency. Measure the full path before quoting a database speedup.
WASM beats Node on E8 encode, is near parity on E8 decode, and is slower on D4
decode. That is not a clear browser win.

## Bundle size

| Artifact | Raw | gzip |
| --- | ---: | ---: |
| Codec-only WASM (`--no-default-features --features wasm`) | 139,842 B | 56,744 B |
| Codec-only JS glue | 13,479 B | 2,222 B |
| Full WASM with envelope and delta | 210,150 B | 83,967 B |
| `shared/codec-core.js` | 16,629 B | 3,169 B |

The WASM path is about 18x the gzip size of the current browser codec. Most of
the cost is `wasm-bindgen` plus `serde_json` for manifest parsing. If browser
WASM is revisited, the next experiment should pass typed arrays instead of JSON
manifests and target a codec-only artifact under 20 KiB gzip.

## Findings

- `serde_json` without `float_roundtrip` parses some manifest decimals one ULP
  away from Python. That changed decoded bytes even though the code bytes
  matched. The crate enables `float_roundtrip`; this is required for parity.
- Node decodes E8 by rounding the base to float32 before adding the residual.
  Python keeps float64. The crate exposes `decode` (float64) and `decode_f32`
  (Node order) so both products can be checked exactly.
- The E8 tie-break loop is written as an explicit stable scan. It must not use
  `max_by_key`, which can choose a different coordinate on ties.

## Follow-up

1. Use the PyO3 engine (now published as `mycelium-db-native`) in E1 Phase 3,
   keeping
   `mycelium.portable` as the reference for one release.
2. Keep `shared/codec-core.js` as the browser and Node implementation for now.
3. If WASM is revisited, add a typed-array API and a codec-only package, then
   rerun `experiments/rust_bench.py --wasm-dir ...`.
4. Add `cargo test --workspace` to CI after the spike is merged.
