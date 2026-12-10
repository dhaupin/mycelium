# Optional native codec

`mycelium` can use the Rust core through a PyO3 extension. The extension is
optional: a normal `pip install mycelium-db` keeps using the pure-Python codec.

## Modes

Set `MYCELIUM_NATIVE` before importing `mycelium`:

| Value | Behavior |
| --- | --- |
| `auto` (default) | Use `mycelium_core` when it imports; otherwise fall back. |
| `off` | Always use the Python codec. |
| `on` | Require `mycelium_core`; raise on the first encode/decode if missing. |
| `shadow` | Run Python, also run native, and raise on any byte or float-bit drift. |

An unknown value raises `ValueError` instead of silently falling back. The
switch covers `PackedD4Codec` and `PackedResidualE8Codec`. The native squared-L2
scan backs every store index search, including flat, D4, E8, and IVF. Fit, state loading, manifests, WAL, locks, and shard routing
remain Python-owned.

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
| D4 encode, per vector | 208 µs | 4.2 µs | 50x |
| D4 decode, per vector | 46 µs | 1.5 µs | 31x |
| E8 6+5 encode, per vector | 477 µs | 8.9 µs | 54x |
| E8 6+5 decode, per vector | 55 µs | 1.9 µs | 30x |
| Snapshot decode, 128 vectors | 6.8 ms | 0.45 ms | 15.3x |
| DB put + first save, per vector | 513 µs | 21.8 µs | 23.5x |
| DB load, 1000 vectors | 58.1 ms | 4.3 ms | 13.4x |
| DB nearest, per query | 145 µs | 68 µs | 2.1x |

These are codec and storage-path numbers, not a claim that the whole database is
22x faster. Search now uses a native squared-L2 top-k scan for every index.
Flat nearest is about 2.1x faster; flat ADC over E8-PQ codes is about 6x faster.
The binding reads contiguous NumPy buffers directly; earlier list conversion
cost is gone.

ANN search, 1000 x 64 vectors, 50 queries, k=10:

| Index | Python | Native | Speedup | Scanned |
| --- | ---: | ---: | ---: | ---: |
| `e8pq` | 666 µs | 108 µs | 6.2x | 1000 |
| `e8ivf` | 131 µs | 95 µs | 1.37x | 287 |
| `ivf` | 130 µs | 105 µs | 1.24x | 287 |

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

The wheel is `mycelium-core`, supports CPython 3.11+, and contains only the
`mycelium_core` extension. `pip install mycelium-db` still needs no Rust
toolchain. The `native-python` and `native-wheel-matrix` CI jobs build and
install this wheel on Linux, macOS, and Windows before
running the full suite. Publishing to an index is not enabled yet.
