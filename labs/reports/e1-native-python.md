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
| D4 encode / vector | 199,310 ns | 4,231 ns | 47.1x |
| D4 decode / vector | 46,244 ns | 1,483 ns | 31.2x |
| D4 encode batch / vector | 203,019 ns | 2,918 ns | 69.6x |
| D4 decode batch / vector | 46,491 ns | 1,486 ns | 31.3x |
| E8 6+5 encode / vector | 483,344 ns | 8,772 ns | 55.1x |
| E8 6+5 decode / vector | 52,812 ns | 1,828 ns | 28.9x |
| E8 6+5 encode batch / vector | 494,826 ns | 7,333 ns | 67.5x |
| E8 6+5 decode batch / vector | 52,379 ns | 2,129 ns | 24.6x |

The binding reads contiguous NumPy buffers directly and returns NumPy arrays.
The remaining gap to pure Rust is the per-call Python boundary.

## Import overhead

Importing `mycelium` took 81 ms with `MYCELIUM_NATIVE=off` and 91 ms with the
extension available on this host. The extension adds about 10 ms once per
process.

## Storage and DB path

| Operation | Python | Native | Speedup |
| --- | ---: | ---: | ---: |
| `PortableSnapshot` decode, 128 vectors | 6.59 ms | 0.45 ms | 14.7x |
| `put_many` + first `save`, 1000 vectors | 494.8 µs/vector | 22.3 µs/vector | 22.2x |
| `MyceliumKV.load`, 1000 vectors | 54.4 ms | 4.3 ms | 12.8x |
| `MyceliumKV.nearest`, per query | 127.8 µs | 124.2 µs | 1.03x |

The first save includes fit, encode, and file write. Search is near parity
because it is dominated by distance computation and index work, not codec
decode. This is the honest end-to-end picture: the codec is much faster, the DB
is faster on load and first write, and query latency barely moves.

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
