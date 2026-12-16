# E1 Phase 3 - Python native bridge

**Date:** 2026-12-11
**Status:** bridge and wheel build landed; the native wheel now ships on Linux
x86_64, Linux aarch64, macOS arm64, and Windows x86_64; index publishing
remains disabled.

> **Update 2026-12-16:** the `mycelium-db-native` wheel now publishes on all four
> platforms in the current release. The measurements below are the 2026-12-11
> snapshot.

## What landed

- PyO3 `NativeD4` and `NativeE8` classes in `crates/mycelium-core/src/python.rs`.
- `mycelium/store/native.py` loader with `auto`, `off`, `on`, and `shadow`
  modes.
- `PackedD4Codec` and `PackedResidualE8Codec` use the native codec when
  available and keep the Python path as the fallback.
- `tests/test_native_bridge.py` covers fallback, native parity, shadow parity,
  missing-extension behavior, and drift detection.
- A `native-python` CI job builds an abi3 `mycelium-db-native` wheel with maturin,
  installs it, runs the native tests with `MYCELIUM_NATIVE=on`, and runs the
  full suite with `auto`.

## Parity

All three conformance lanes pass byte-for-byte and float-for-float:

- `d4_6`
- `e8_6_5`
- `e8_7_5`

`MYCELIUM_NATIVE=shadow` passes the full Python suite. Receipt tests that spawn
subprocesses use `auto`, so a subprocess without the extension falls back
instead of failing.

## Codec benchmark

1000 x 64 vectors, 50 iterations, `experiments/native_bench.py`:

| Operation | Python | Native | Speedup |
| --- | ---: | ---: | ---: |
| D4 encode / vector | 202,062 ns | 4,248 ns | 47.6x |
| D4 decode / vector | 46,373 ns | 1,493 ns | 31.1x |
| D4 encode batch / vector | 203,833 ns | 2,786 ns | 73.2x |
| D4 decode batch / vector | 45,276 ns | 1,260 ns | 35.9x |
| E8 6+5 encode / vector | 491,993 ns | 8,907 ns | 55.2x |
| E8 6+5 decode / vector | 51,127 ns | 1,900 ns | 26.9x |
| E8 6+5 encode batch / vector | 493,502 ns | 7,285 ns | 67.7x |
| E8 6+5 decode batch / vector | 52,615 ns | 2,132 ns | 24.7x |
| E8 base 6 encode / vector | 422,626 ns | 6,017 ns | 70.2x |
| E8 base 6 decode / vector | 36,988 ns | 1,500 ns | 24.7x |
| E8 base 6 encode batch / vector | 422,339 ns | 4,610 ns | 91.6x |
| E8 base 6 decode batch / vector | 37,151 ns | 1,282 ns | 29.0x |

The binding reads contiguous NumPy buffers directly and returns NumPy arrays.
The remaining gap to pure Rust is the per-call Python boundary.

## Import overhead

Importing `mycelium` took 81 ms with `MYCELIUM_NATIVE=off` and 91 ms with the
extension available on this host. The extension adds about 10 ms once per
process.

## Storage and DB path

| Operation | Python | Native | Speedup |
| --- | ---: | ---: | ---: |
| `PortableSnapshot` decode, 128 vectors | 7.55 ms | 0.43 ms | 17.6x |
| `put_many` + first `save`, 1000 vectors | 511.2 µs/vector | 21.4 µs/vector | 23.9x |
| `MyceliumKV.load`, 1000 vectors | 53.7 ms | 4.1 ms | 13.0x |
| `MyceliumKV.nearest`, per query | 126.9 µs | 62.9 µs | 2.0x |

The first save includes fit, encode, and file write. The flat index and every
ANN index now use a native squared-L2 top-k scan, so query latency improves too.
Compact puts and flushes use `encode_batch`. This is the honest end-to-end
picture: codec, load, first write, and nearest search are all faster.

ANN search, 1000 x 64 vectors, 50 queries, k=10:

| Index | Python | Native | Speedup | Scanned |
| --- | ---: | ---: | ---: | ---: |
| `e8pq` | 183.1 µs | 105.7 µs | 1.73x | 1000 |
| `e8ivf` | 131.8 µs | 87.2 µs | 1.51x | 287 |
| `ivf` | 122.5 µs | 87.0 µs | 1.41x | 287 |

Flat E8-PQ scans all 1000 decoded codes and improves 1.7x. IVF scans 287
candidates, so per-query Python overhead and reranking dominate.

## Repro

```bash
cargo build --release --features python
mkdir -p /tmp/mycelium_py
cp target/release/libmycelium_core.so /tmp/mycelium_py/mycelium_core.so
PYTHONPATH=/tmp/mycelium_py MYCELIUM_NATIVE=on python -m pytest -q tests/test_native_bridge.py
PYTHONPATH=/tmp/mycelium_py MYCELIUM_NATIVE=auto python -m pytest -q
PYTHONPATH=/tmp/mycelium_py python -m experiments.native_bench --iterations 3 --write
```

Wheel path:

```bash
python -m maturin build --release \
  --manifest-path crates/mycelium-core/Cargo.toml --out dist
pip install dist/*.whl
MYCELIUM_NATIVE=on python -m pytest -q tests/test_native_bridge.py
```

## Remaining

- The four `mycelium-db-native` wheels now publish in the current release; index
  publishing is still disabled.
- Run shadow mode over real receipts before changing the default.
- The `MYCELIUM_NATIVE` mode selection is documented in `docs/NATIVE.md`.
