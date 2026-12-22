---
permalink: native
layout: default
title: "Optional native codec"
description: "mycelium can use the Rust core through a PyO3 extension, with auto, off, on, and shadow selection modes."
---

# Optional native codec

`mycelium` can use the Rust core through a PyO3 extension. The extension is
optional: a normal `pip install mycelium-db` keeps using the pure-Python codec.
Install the published wheel with `pip install mycelium-db-native`.

## Modes

Set `MYCELIUM_NATIVE` before importing `mycelium`:

| Value | Behavior |
| --- | --- |
| `auto` (default) | Use `mycelium_core` when it imports; otherwise fall back. |
| `off` | Always use the Python codec. |
| `on` | Require `mycelium_core`; raise on the first encode/decode if missing. |
| `shadow` | Run Python, also run native, and raise on any byte or float-bit drift. |

An unknown value raises `ValueError` instead of silently falling back. The
switch covers `PackedD4Codec`, `PackedE8Codec`, `PackedResidualE8Codec`,
`PackedResidualE8HPCodec`, and `PackedResidualE8LatticeCodec`.
The native squared-L2 scan backs the non-graph store indexes: flat, D4, E8, and
IVF. The optional graph lane uses faiss HNSW over float32 vectors. Fit, state
loading, manifests, locks, and shard routing remain Python-owned.

The write-ahead log splits the same way. `encode_wal_put` and
`encode_wal_put_many_json` assemble the frame rows -- key prefixes, the float32
copy, the frame header and its CRC32 -- while the payload JSON stays Python's:
the batch's payloads go through ONE `json.dumps` and the native side cuts the
array back into per-row slices with a structural scan, so the stored payload
bytes are identical to the Python encoder's by construction. A batch whose rows
are ragged (the format allows a different width per row) stays on the Python
encoder. Reading, replay, repair, and the legacy `MYCW1`/JSON logs remain
Python-owned.

## Portable snapshots

`packed-e8` is a first-class snapshot codec alongside `packed-d4` and
`packed-residual-e8`. Python writes and reads it; Node and the WASM binding read
it. Node reads and writes all six registered codecs, including `packed-d4`,
`scalar-int8`, and the two high-recall codecs. The golden fixture
`labs/data/codec_golden/packed_e8_base.mycs` proves a Node read of a base-E8
`MYCS3` file.

The two opt-in high-recall codecs, `packed-residual-e8-hp` and
`packed-residual-e8-e8`, are also first-class in the Rust core and optional
native extension. `E8HPCodec` and `E8E8Codec` implement encode, float64 decode,
and float32-ordered decode; snapshot dispatch and manifest validation accept
both ids. The PyO3 extension exposes `NativeE8HP` and `NativeE8E8`; the WASM
binding exposes `encode_e8_hp`/`decode_e8_hp`, `encode_e8_e8`/`decode_e8_e8`,
`WasmE8HP`, and `WasmE8E8`. Rust parity tests decode the committed golden
fixtures `labs/data/codec_golden/packed_residual_e8_hp.json` and
`packed_residual_e8_e8.json` and round-trip `MYCS3` snapshots.

The WASM exports are executed, not only compiled. `experiments/rust_wasm_check.mjs`
calls every free function and `Wasm*` struct against the high-recall golden
fixtures, the base-E8 fixture, and all conformance lanes, and checks format
exports (`snapshot_code_nbytes`, `delta_record_count`, `crc32`). The Rust CI
job builds the `wasm32-unknown-unknown` artifact with `--features wasm,format`,
installs the pinned wasm-bindgen 0.2.130 CLI, and runs the script plus
`tests/wasm_high_recall.test.mjs`. To reproduce locally after
`rustup target add wasm32-unknown-unknown`:

```bash
cargo build --target wasm32-unknown-unknown --no-default-features --features wasm,format
wasm-bindgen --target nodejs --out-dir /tmp/mycelium_wasm \
  target/wasm32-unknown-unknown/debug/mycelium_core.wasm
node experiments/rust_wasm_check.mjs /tmp/mycelium_wasm
MYCELIUM_WASM_DIR=/tmp/mycelium_wasm node --test tests/wasm_high_recall.test.mjs
```

Both high-recall codecs are opt-in lanes with LaneSpec ids:
`e8-hp.v1.d64.b8.q6.r10` and `e8-e8.v1.d64.b8.q6.r10` (at 64D, 6 base bits,
10 residual bits). Snapshots record the matching lane receipt, and the default
`packed-residual-e8` 6+5 lane is unchanged.

## Build for development

```bash
cargo build --release --features python
mkdir -p /tmp/mycelium_py
cp target/release/libmycelium_core.so /tmp/mycelium_py/mycelium_core.so
PYTHONPATH=/tmp/mycelium_py MYCELIUM_NATIVE=on python -m pytest -q tests/test_native_bridge.py
```

`tests/test_native_bridge.py` skips the native-only cases when the extension is
absent and still covers the fallback path.

## Shadow check

```bash
PYTHONPATH=/tmp/mycelium_py MYCELIUM_NATIVE=shadow python -m pytest -q
```

Shadow mode is the migration gate. It keeps the Python result and fails on any
mismatch, so it can run over receipts and golden corpora before native becomes
the default.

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
24x faster. The 10M row is a synthetic, 8-shard, `flat` build on a 4-core
runtime; it reached 0.994 recall@10 at p50 1005 ms and 4.6 GB RSS. Search now
uses a native squared-L2 top-k scan for each non-graph index. T123 adds
`float32` full and subset scans: the subset form returns positions into `ids`,
so IVF reads
only probed decoded chunks. The x86_64 kernel uses AVX2/FMA when available,
AArch64 uses NEON, and other targets use a scalar fallback. Rayon parallelizes
rows. T132 adds `nearest_l2_subset_i8_f32`: IVF keeps a per-dimension int8
decoded view, scans it with AVX2/FMA (scalar on other targets), and reranks the
top candidates with exact float32 vectors. On 1M SIFT1M `e8ivf` (`nprobe=8`)
T123 cut p50 from 87.87 ms to 13.48 ms at 0.99849 recall and 65.7 QPS; T132
cuts p50/p99 to 4.91/7.81 ms and reaches 182.2 QPS at the same recall. The
native scans also release the GIL with `py.detach`, so concurrent HTTP
searches no longer serialize on the GIL. T133 adds `quantize_i8_f32`, a
parallel native builder for that view: 0.256 s and 122 MB transient RSS versus
0.323 s and 976 MB for NumPy on a 1M x 128 matrix. Flat nearest is about 2x faster; flat
ADC over E8-PQ codes is about 1.7x faster. The binding reads contiguous NumPy
buffers directly; earlier list conversion cost is gone. Shadow mode compares
bytes; E8 parity repair uses a stable coordinate order so Python, native, and
Node resolve clipped-coordinate ties the same way.

T206 reran a 10M synthetic 64D compact build on a 4-core, 15.6 GB sandbox with
the published native wheel. Eight key-hash shards built in 420.6 s, wrote
960.5 MB (96.05 B/vector), and peaked at 2.3 GB search RSS. Recall@10 was
0.9930 at p50 506.03 ms. This is a sandbox probe, not the SIFT 10M gate; the
key-hash fanout still reads the full snapshot per query. Report:
`../labs/reports/T206_NATIVE_10M_SANDBOX.md`; receipts:
`../labs/data/stream_10m_sandbox.json` and
`../labs/data/stream_10m_sandbox_resume.json`.

ANN search, 1000 x 64 vectors, 50 queries, k=10:

| Index | Python | Native | Speedup | Scanned |
| --- | ---: | ---: | ---: | ---: |
| `e8pq` | 183 µs | 106 µs | 1.73x | 1000 |
| `e8ivf` | 132 µs | 87 µs | 1.51x | 287 |
| `ivf` | 122 µs | 87 µs | 1.41x | 287 |

Full output: `labs/reports/e1-native-bench.json`. Decision record:
`labs/reports/e1-native-python.md`.

## Packaging

The extension builds as its own abi3 wheel, so the main package stays pure
Python:

```bash
python -m maturin build --release \
  --manifest-path crates/mycelium-core/Cargo.toml --out dist
pip install dist/*.whl
```

The wheel is `mycelium-db-native`, supports CPython 3.11+, and contains only
the `mycelium_core` extension. `pip install mycelium-db` still needs no Rust
toolchain. The `native-python` matrix builds and tests the Linux x86_64 and
Linux aarch64 wheels; the `windows` job runs the full pure-Python suite and
quickstart on Windows x86_64; the `native-wheel-matrix` job builds Linux x86_64,
Linux aarch64, macOS arm64, and Windows x86_64 before running the native bridge
tests. `.github/workflows/publish.yml` builds the same matrix for PyPI OIDC
publishing. The bootstrap native wheel was uploaded manually; Trusted
Publishing is configured for later versions.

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

**Linux aarch64 was the largest gap**: Arm servers such as Oracle Cloud A1
(Ampere Altra), AWS Graviton, and Ampere-based bare metal are a primary
cheap-host option, and the pure-Python codec is 13-16x slower on the 10M build.
The release matrix includes `ubuntu-24.04-arm`. For older releases, build the
wheel on the target host:

```bash
python -m pip install maturin
python -m maturin build --release \
  --manifest-path crates/mycelium-core/Cargo.toml --out dist
pip install dist/*.whl
```

The aarch64 wheel is tagged
`manylinux2014_aarch64.manylinux_2_17_aarch64`. A local source build is tagged
with the local manylinux platform tag.
Cross-compiling from x86_64 needs an aarch64 target and a manylinux
container; building natively on the Arm host is simpler. Design:
`../labs/reports/S3D_NATIVE_10M_DESIGN.md`; implementation record:
`../labs/reports/S3E_AARCH64_WHEEL.md`.
