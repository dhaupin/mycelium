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
| D4 encode / vector | 208,936 ns | 4,274 ns | 48.9x |
| D4 decode / vector | 47,715 ns | 1,789 ns | 26.7x |
| D4 encode batch / vector | 201,638 ns | 2,834 ns | 71.1x |
| D4 decode batch / vector | 45,801 ns | 1,263 ns | 36.3x |
| E8 6+5 encode / vector | 491,064 ns | 9,093 ns | 54.0x |
| E8 6+5 decode / vector | 51,616 ns | 1,853 ns | 27.9x |
| E8 6+5 encode batch / vector | 481,274 ns | 7,307 ns | 65.9x |
| E8 6+5 decode batch / vector | 52,486 ns | 2,641 ns | 19.9x |

The binding reads contiguous NumPy buffers directly and returns NumPy arrays.
The remaining gap to pure Rust is the per-call Python boundary.

## Import overhead

Importing `mycelium` took 81 ms with `MYCELIUM_NATIVE=off` and 91 ms with the
extension available on this host. The extension adds about 10 ms once per
process.

## Storage and DB path

| Operation | Python | Native | Speedup |
| --- | ---: | ---: | ---: |
| `PortableSnapshot` decode, 128 vectors | 7.71 ms | 0.44 ms | 17.4x |
| `put_many` + first `save`, 1000 vectors | 523.7 µs/vector | 23.9 µs/vector | 21.9x |
| `MyceliumKV.load`, 1000 vectors | 53.1 ms | 4.5 ms | 11.9x |
| `MyceliumKV.nearest`, per query | 121.5 µs | 67.7 µs | 1.8x |

The first save includes fit, encode, and file write. The flat index now uses a
native squared-L2 top-k scan, so query latency improves too. This is the honest
end-to-end picture: codec, load, first write, and nearest search are all faster.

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
