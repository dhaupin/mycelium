# E1 Phase 3 - Python native bridge

**Date:** 2026-12-11
**Status:** bridge landed; wheel packaging remains.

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
| D4 encode / vector | 198,859 ns | 5,938 ns | 33.5x |
| D4 decode / vector | 45,898 ns | 3,765 ns | 12.2x |
| D4 encode batch / vector | 197,206 ns | 5,239 ns | 37.6x |
| D4 decode batch / vector | 45,716 ns | 3,913 ns | 11.7x |
| E8 6+5 encode / vector | 482,064 ns | 10,141 ns | 47.5x |
| E8 6+5 decode / vector | 53,416 ns | 6,031 ns | 8.9x |
| E8 6+5 encode batch / vector | 490,099 ns | 9,695 ns | 50.6x |
| E8 6+5 decode batch / vector | 55,009 ns | 4,791 ns | 11.5x |

The native path still pays Python-list conversion on each call. Pure Rust is
faster; a NumPy buffer binding is the obvious next step.

## Storage and DB path

| Operation | Python | Native | Speedup |
| --- | ---: | ---: | ---: |
| `PortableSnapshot` decode, 128 vectors | 6.59 ms | 0.80 ms | 8.2x |
| `put_many` + first `save`, 1000 vectors | 519.6 µs/vector | 23.7 µs/vector | 22.0x |
| `MyceliumKV.load`, 1000 vectors | 54.2 ms | 8.4 ms | 6.5x |
| `MyceliumKV.nearest`, per query | 130.6 µs | 121.9 µs | 1.07x |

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

## Remaining

- Publish the `mycelium-core` wheel for supported platforms. The build and
  install path is now covered in CI; index publishing is not enabled.
- Add a NumPy buffer binding to remove list conversion.
- Run shadow mode over real receipts before changing the default.
- Decide whether `auto` or `off` is the package default once wheels exist.
