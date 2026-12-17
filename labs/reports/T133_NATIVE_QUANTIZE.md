# T133: native int8 quantizer for the IVF candidate view

> **Update 2026-12-16:** T216 later persists the int8 scan matrix in compact
> snapshots (snapshot bytes rise 25.8%). The non-persisted limit below is the
> T133 snapshot.

Date: 2026-12-12. Scope: the int8 candidate view introduced by T132. The
quantizer is a derived index structure; it does not change snapshot bytes or
query results.

## Why

T132 builds a per-dimension int8 view after the decoded IVF rows are ordered by
cell. The NumPy build divides the 1M x 128 float32 matrix, rounds, clips, and
casts, creating several 512 MB temporaries. On a cold read-only reopen that
cost about 467 ms and a large transient RSS spike.

## What changed

- `quantize_i8_f32` in `crates/mycelium-core/src/python.rs` computes the
  per-dimension absolute maximum with a Rayon reduction, then quantizes in a
  second parallel pass. It writes the 128 MB int8 output directly and uses
  round-ties-to-even, matching `np.rint`.
- `mycelium/store/native.py` exposes `supports_i8_quantize()` and
  `quantize_i8()`. `shadow` mode compares the native bytes and scales with the
  Python path; `off` returns `None` so the caller uses NumPy.
- `mycelium/store/ivf.py` uses the native quantizer when available and keeps
  the NumPy path as the fallback.

## Measurements

Same `/tmp/t133_q8.db`, 1,000,000 x 128 decoded float32 matrix, 4 cores:

| Path | Build | Transient RSS | q8 bytes |
| --- | ---: | ---: | ---: |
| NumPy | 0.323 s | 976.4 MB | 128,000,000 |
| Native | 0.256 s | 122.2 MB | 128,000,000 |

The native path is 1.26x faster and uses 8.0x less transient memory. The
1M scale run reports `reopen_first_search_ms` 392.0 ms versus 466.9 ms in the
T132 receipt; the remaining time is the first search and decoded-order setup,
not only quantization.

The full 1M run is recall@10 0.998492, p50 5.14 ms, p95 7.61 ms, p99 9.23 ms,
179.2 QPS, 9,734 MB peak RSS. That is within run-to-run noise of T132's
4.91/7.81 ms and 182.2 QPS; the quantizer is not on the measured query path
after warmup.

Receipts:

- `labs/data/t133_q8.json` (`mycelium-scale-run@1`)
- `labs/data/t133_quantize_native.json`
- `labs/data/t133_quantize_numpy.json`

Reproduce:

```bash
python experiments/q8_quantize.py --path /tmp/t133_q8.db \
  --mode native --out labs/data/t133_quantize_native.json
python experiments/q8_quantize.py --path /tmp/t133_q8.db \
  --mode numpy --out labs/data/t133_quantize_numpy.json
```

## Tests

- `tests/test_native_bridge.py` checks exact q8 bytes, scale parity, a zero
  column, and the `on`/`shadow`/`off` modes.
- `tests/test_ivf.py` still checks q8 candidate scan against the float32
  rerank.
- Full Python suite: 895 passed native on; 893 passed and 2 skipped native off.
- Node: 247 passed. Rust workspace tests pass.

## Limits

- At T133, the view was not persisted; T216 later persists the int8 scan
  matrix in compact snapshots (snapshot bytes rise 25.8%).
- The native quantizer is only selected when the native int8 subset kernel is
  available. `MYCELIUM_NATIVE=off` uses NumPy and does not build q8.
- The quantizer is not a final distance function. It only reduces candidate
  scan bytes; exact float32 vectors rerank the result.
- aarch64 still uses the scalar int8 subset kernel; the quantizer itself is
  portable Rust and is not AVX2-specific.
