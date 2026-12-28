---
permalink: native
layout: default
title: "Optional native codec"
description: "mycelium can use the Rust core through a PyO3 extension, with auto, off, on, and shadow selection modes."
---

# Optional native codec

`mycelium` can use the Rust core through an optional PyO3 extension. A normal
`pip install mycelium-db` uses pure Python; install the wheel with `pip install mycelium-db-native`.

## Modes

Set `MYCELIUM_NATIVE` before importing `mycelium`:

| Value | Behavior |
| --- | --- |
| `auto` (default) | Use `mycelium_core` when it imports; otherwise fall back. |
| `off` | Always use the Python codec. |
| `on` | Require `mycelium_core`; raise on the first encode/decode if missing. |
| `shadow` | Run Python, also run native, and raise on any byte or float-bit drift. |

An unknown value raises `ValueError` instead of silently falling back. The switch
covers `PackedD4Codec`, `PackedE8Codec`, `PackedResidualE8Codec`,
`PackedResidualE8HPCodec`, and `PackedResidualE8LatticeCodec`. The native squared-L2
scan backs non-graph store indexes (flat, D4, E8, IVF); the graph lane
(`mycelium-db[graph]`) uses faiss HNSW over float32 vectors. Fit, state loading,
manifests, locks, and shard routing stay Python-owned.

The write-ahead log splits the same way. `encode_wal_put` and
`encode_wal_put_many_json` assemble frame rows (key prefixes, float32 copy, frame
header and CRC32) while payload JSON stays Python's: batch payloads go through one
`json.dumps` and the native side cuts the array into per-row slices with a
structural scan, so stored payload bytes match the Python encoder by construction.
Ragged batches, reading, replay, repair, and legacy `MYCW1`/JSON logs stay Python-owned.

## Portable snapshots

`packed-e8` is a first-class snapshot codec alongside `packed-d4` and
`packed-residual-e8`; Python writes and reads it, and Node and WASM read it. Node
reads and writes all six registered codecs, including `packed-d4`, `scalar-int8`,
and the two high-recall codecs. The golden fixture
`labs/data/codec_golden/packed_e8_base.mycs` proves a Node read of a base-E8 `MYCS3` file.

The opt-in high-recall codecs, `packed-residual-e8-hp` and
`packed-residual-e8-e8`, are also first-class in the Rust core and native extension.
`E8HPCodec` and `E8E8Codec` implement encode, float64 decode, and float32-ordered
decode; snapshot dispatch and manifest validation accept both ids. PyO3 exposes
`NativeE8HP` and `NativeE8E8`; WASM exposes `encode_e8_hp`/`decode_e8_hp`,
`encode_e8_e8`/`decode_e8_e8`, `WasmE8HP`, and `WasmE8E8`. Rust parity tests decode
committed golden fixtures `labs/data/codec_golden/packed_residual_e8_hp.json` and
`packed_residual_e8_e8.json` and round-trip `MYCS3` snapshots.

The WASM exports are executed, not only compiled. `experiments/rust_wasm_check.mjs`
calls every free function and `Wasm*` struct against the high-recall golden fixtures,
the base-E8 fixture, and all conformance lanes, and checks format exports
(`snapshot_code_nbytes`, `delta_record_count`, `crc32`). Rust CI builds the
`wasm32-unknown-unknown` artifact with `--features wasm,format`, installs
wasm-bindgen 0.2.130, and runs the script plus `tests/wasm_high_recall.test.mjs`.
Reproduce locally after `rustup target add wasm32-unknown-unknown`:

```bash
cargo build --target wasm32-unknown-unknown --no-default-features --features wasm,format
wasm-bindgen --target nodejs --out-dir /tmp/mycelium_wasm target/wasm32-unknown-unknown/debug/mycelium_core.wasm
node experiments/rust_wasm_check.mjs /tmp/mycelium_wasm
MYCELIUM_WASM_DIR=/tmp/mycelium_wasm node --test tests/wasm_high_recall.test.mjs
```

Both high-recall codecs are opt-in lanes with LaneSpec ids
`e8-hp.v1.d64.b8.q6.r10` and `e8-e8.v1.d64.b8.q6.r10` (64D, 6 base bits, 10 residual
bits). Snapshots record the matching lane receipt; default `packed-residual-e8` 6+5 is unchanged.

## Build for development

```bash
cargo build --release --features python
mkdir -p /tmp/mycelium_py && cp target/release/libmycelium_core.so /tmp/mycelium_py/mycelium_core.so
PYTHONPATH=/tmp/mycelium_py MYCELIUM_NATIVE=on python -m pytest -q tests/test_native_bridge.py
```

`tests/test_native_bridge.py` skips native-only cases without the extension while
still covering the fallback path.

## Shadow check

```bash
PYTHONPATH=/tmp/mycelium_py MYCELIUM_NATIVE=shadow python -m pytest -q
```

Shadow mode is the migration gate: it keeps the Python result and fails on any
mismatch, so it can run over receipts and golden corpora before native is default.

## Measured effect

On a 1000 x 64 synthetic corpus with the current manifest parameters:

| Path | Python | Native | Speedup |
| --- | ---: | ---: | ---: |
| D4 encode, per vector | 202 µs | 4.2 µs | 48x |
| D4 decode, per vector | 46 µs | 1.5 µs | 31x |
| E8 6+5 encode, per vector | 492 µs | 8.9 µs | 55x |
| E8 6+5 decode, per vector | 51 µs | 1.9 µs | 27x |
| E8 base 6 encode, per vector | 423 µs | 6.0 µs | 70x |
| E8 base 6 decode, per vector | 37 µs | 1.5 µs | 25x |
| Snapshot decode, 128 vectors | 7.6 ms | 0.43 ms | 17.6x |
| DB put + first save, per vector | 511 µs | 21.4 µs | 23.9x |
| DB load, 1000 vectors | 53.7 ms | 4.1 ms | 13.0x |
| DB nearest, per query | 127 µs | 63 µs | 2.0x |
| 20k streaming build (4 shards) | 22.7 s | 1.39 s | 16.4x |
| 10M streaming build (8 shards) | ~3.2 h extrapolated | 832.7 s | ~13.7x |

These are codec and storage-path numbers, not a claim that the whole database is
24x faster. The 10M row is a synthetic, 8-shard, `flat` build on a 4-core runtime
(0.994 recall@10, p50 1005 ms, 4.6 GB RSS). Search uses a native squared-L2 top-k
scan for each non-graph index; x86_64 uses AVX2/FMA, AArch64 NEON, other targets
scalar, and Rayon parallelizes rows. `float32` full and subset scans return positions
into `ids` for IVF; `nearest_l2_subset_i8_f32` scans a per-dimension int8 decoded
view and reranks candidates in exact float32. Native scans release the GIL with
`py.detach`, so concurrent HTTP searches do not serialize, and `quantize_i8_f32`
builds the int8 view in parallel. Flat nearest is about 2x faster and flat ADC over
E8-PQ about 1.7x. The binding reads contiguous NumPy buffers directly; E8 parity
repair uses a stable coordinate order so Python, native, and Node resolve ties the same way.

T206 reran a 10M synthetic 64D compact build on a 4-core, 15.6 GB sandbox with the
published wheel: eight key-hash shards built in 420.6 s, wrote 960.5 MB, peaked at
2.3 GB search RSS, and reached 0.9930 recall@10 at p50 506.03 ms. That is a sandbox
probe, not the SIFT 10M gate (`../labs/reports/T206_NATIVE_10M_SANDBOX.md`).

ANN search, 1000 x 64 vectors, 50 queries, k=10:

| Index | Python | Native | Speedup | Scanned |
| --- | ---: | ---: | ---: | ---: |
| `e8pq` | 183 µs | 106 µs | 1.73x | 1000 |
| `e8ivf` | 132 µs | 87 µs | 1.51x | 287 |
| `ivf` | 122 µs | 87 µs | 1.41x | 287 |

Full output: `labs/reports/e1-native-bench.json`. Decision record:
`labs/reports/e1-native-python.md`.

## Packaging

The extension builds as its own abi3 wheel, so the main package stays pure Python:

```bash
python -m maturin build --release \
  --manifest-path crates/mycelium-core/Cargo.toml --out dist
pip install dist/*.whl
```

The wheel is `mycelium-db-native`, supports CPython 3.11+, and contains only the
`mycelium_core` extension; `pip install mycelium-db` needs no Rust toolchain. CI's
`native-python` matrix builds and tests Linux x86_64 and aarch64 wheels; `windows`
runs the pure-Python suite and quickstart on Windows x86_64; `native-wheel-matrix`
builds Linux x86_64, aarch64, and Windows x86_64 wheels and runs native bridge tests.
`.github/workflows/macos.yml` builds and tests the macOS arm64 wheel nightly and on
demand; `.github/workflows/publish.yml` builds all four platforms for PyPI OIDC
publishing. The bootstrap wheel was manual; Trusted Publishing handles later versions.

### Published platforms

The current release publishes four wheels.

| Platform | Current wheel | CI build | Notes |
| --- | --- | --- | --- |
| Linux x86_64 | yes | yes | `manylinux` |
| Linux aarch64 | yes | yes | `ubuntu-24.04-arm` |
| macOS arm64 | yes | yes | `macos-latest` |
| macOS x86_64 | no | no | build from source |
| Windows x86_64 | yes | yes | |
| Windows arm64 | no | no | build from source |

**Linux aarch64 was the largest gap**: Arm servers such as Oracle Cloud A1 (Ampere
Altra), AWS Graviton, and Ampere bare metal are a cheap-host option, and pure Python
is 13-16x slower on the 10M build. The matrix includes `ubuntu-24.04-arm`; for
older releases, build on the target host:

```bash
python -m pip install maturin
python -m maturin build --release \
  --manifest-path crates/mycelium-core/Cargo.toml --out dist
pip install dist/*.whl
```

The aarch64 wheel is tagged
`manylinux2014_aarch64.manylinux_2_17_aarch64`; a local source build gets the local
manylinux tag. Cross-compiling from x86_64 needs an aarch64 target and a manylinux
container; native build on the Arm host is simpler. Design and implementation:
`../labs/reports/S3D_NATIVE_10M_DESIGN.md`, `../labs/reports/S3E_AARCH64_WHEEL.md`.
