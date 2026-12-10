# E1 Phase 3 - Python native bridge

**Date:** 2026-12-11
**Status:** bridge and wheel build landed; index publishing remains.

## What landed

- PyO3 `NativeD4` and `NativeE8` classes in `crates/mycelium-core/src/python.rs`.
- `mycelium/store/native.py` loader with `auto`, `off`, `on`, and `shadow`
  modes.
- `PackedD4Codec` and `PackedResidualE8Codec` use the native codec when
  available and keep the Python path as the fallback.
- `tests/test_native_bridge.py` covers fallback, native parity, shadow parity,
  missing-extension behavior, and drift detection.
- A `native-python` CI job builds an abi3 `mycelium-core` wheel with maturin,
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

1000 x 64 vectors, 3 iterations, `experiments/native_bench.py`:

| Operation | Python | Native | Speedup |
| --- | ---: | ---: | ---: |
| D4 encode / vector | 207,881 ns | 4,186 ns | 49.7x |
| D4 decode / vector | 46,456 ns | 1,494 ns | 31.1x |
| D4 encode batch / vector | 196,689 ns | 2,798 ns | 70.3x |
| D4 decode batch / vector | 46,605 ns | 1,255 ns | 37.1x |
| E8 6+5 encode / vector | 476,961 ns | 8,872 ns | 53.8x |
| E8 6+5 decode / vector | 55,475 ns | 1,862 ns | 29.8x |
| E8 6+5 encode batch / vector | 478,487 ns | 7,291 ns | 65.6x |
| E8 6+5 decode batch / vector | 54,954 ns | 2,143 ns | 25.6x |

The binding reads contiguous NumPy buffers directly and returns NumPy arrays.
The remaining gap to pure Rust is the per-call Python boundary.

## Import overhead

Importing `mycelium` took 81 ms with `MYCELIUM_NATIVE=off` and 91 ms with the
extension available on this host. The extension adds about 10 ms once per
process.

## Storage and DB path

| Operation | Python | Native | Speedup |
| --- | ---: | ---: | ---: |
| `PortableSnapshot` decode, 128 vectors | 6.84 ms | 0.45 ms | 15.3x |
| `put_many` + first `save`, 1000 vectors | 512.7 µs/vector | 21.8 µs/vector | 23.5x |
| `MyceliumKV.load`, 1000 vectors | 58.1 ms | 4.3 ms | 13.4x |
| `MyceliumKV.nearest`, per query | 144.5 µs | 68.1 µs | 2.1x |

The first save includes fit, encode, and file write. The flat index and every
ANN index now use a native squared-L2 top-k scan, so query latency improves too.
Compact puts and flushes use `encode_batch`. This is the honest end-to-end
picture: codec, load, first write, and nearest search are all faster.

ANN search, 1000 x 64 vectors, 50 queries, k=10:

| Index | Python | Native | Speedup | Scanned |
| --- | ---: | ---: | ---: | ---: |
| `e8pq` | 665.9 µs | 107.7 µs | 6.19x | 1000 |
| `e8ivf` | 130.9 µs | 95.3 µs | 1.37x | 287 |
| `ivf` | 129.6 µs | 104.7 µs | 1.24x | 287 |

The flat ADC path benefits most because it scans all 1000 decoded codes. IVF
scans 287 candidates, so per-query Python overhead and reranking dominate.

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

- Publish the `mycelium-core` wheel for supported platforms. The build and
  install path is now covered in CI; index publishing is not enabled.
- Run shadow mode over real receipts before changing the default.
- Decide whether `auto` or `off` is the package default once wheels exist.
