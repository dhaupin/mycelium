# T287 native high-recall batch encode speed

Schema: `mycelium-native-hp-encode-speed@1`

Task key: `T287-CORE-E0Z1G`

Generated: 2026-12-20T11:18:24.576527+00:00

Command: `PYTHONPATH=. python3 experiments/native_hp_encode_speed.py`

Elapsed: 3.697 s

## Question

Why was native `encode_batch` slower than pure Python for the high-recall codecs, and can it be made faster without changing code bytes?

## Cause and fix

- The PyO3 `encode_batch` binding called `E8HighCodec::encode` once per row. Each call allocated fresh bit writers, base/residual vectors, and output buffers; `BitWriter::write` looped one bit at a time; and parity repair allocated and sorted a `Vec<usize>` for every block.
- The Python wrapper's `[bytes(code) for code in ...]` pass measured only about 0.1 ms per 1024-row batch; the scalar Rust compute, not wrapper conversion, dominated the regression.
- `BitWriter::write` now writes whole masked pieces and `BitReader::read` reads whole pieces instead of iterating bit by bit. `repair_parity` uses a single pass over the 8 E8 coordinates with the same stable tie order, removing the per-block allocation and sort.
- `E8HighCodec` now has a batch path that reuses one bit-writer and scratch-vector set across rows, avoiding per-row allocations, and the PyO3 high-recall binding calls it directly.
- Code widths, bit layouts, quantization, parity repair order, and all output bytes are unchanged; the existing golden and random parity tests plus byte-for-byte batch checks cover this, and every case's `codes_sha256` matches the T286 receipt.

## Results

| dim | kernel | width | bytes | Python ms | native ms | direct ms | native vs Python | T286 native ms | native vs T286 | parity |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 64 | `e8-hp` | 6+10 | 133 | 6.248 | 4.797 | 4.818 | 1.30x | 9.424 | 1.97x | True |
| 64 | `e8-hp` | 6+14 | 165 | 6.874 | 4.774 | 4.600 | 1.44x | 12.156 | 2.55x | True |
| 64 | `e8-hp` | 6+16 | 181 | 6.977 | 4.753 | 4.638 | 1.47x | 13.049 | 2.75x | True |
| 64 | `e8-e8` | 6+10 | 134 | 9.133 | 6.360 | 6.201 | 1.44x | 14.816 | 2.33x | True |
| 64 | `e8-e8` | 6+14 | 166 | 9.936 | 6.495 | 6.547 | 1.53x | 12.776 | 1.97x | True |
| 64 | `e8-e8` | 6+16 | 182 | 10.150 | 6.582 | 6.376 | 1.54x | 13.317 | 2.02x | True |
| 128 | `e8-hp` | 6+10 | 262 | 12.670 | 9.436 | 8.950 | 1.34x | 17.671 | 1.87x | True |
| 128 | `e8-hp` | 6+14 | 326 | 13.708 | 10.185 | 9.630 | 1.35x | 20.213 | 1.99x | True |
| 128 | `e8-hp` | 6+16 | 358 | 14.225 | 11.842 | 9.314 | 1.20x | 20.139 | 1.70x | True |
| 128 | `e8-e8` | 6+10 | 264 | 19.723 | 12.622 | 12.488 | 1.56x | 21.485 | 1.70x | True |
| 128 | `e8-e8` | 6+14 | 328 | 21.196 | 15.005 | 15.225 | 1.41x | 23.429 | 1.56x | True |
| 128 | `e8-e8` | 6+16 | 360 | 18.047 | 12.905 | 15.549 | 1.40x | 25.346 | 1.96x | True |

Checks: rows_present=True, codes_match_python=True, codes_match_direct=True, scalar_batch_parity=True, batch_decode_parity=True, native_faster_than_python=True, t286_codes_sha_match=True.

## Caveats

- Latencies are single-run best and median measurements on a shared runner, not production latency claims.
- The T286 baseline is the committed receipt on the same workload; compare rows on the same machine and runner.
- The native and Python outputs are compared byte for byte, including the per-row SHA-256 of all codes.
- Existing lanes, defaults, codecs, code widths, and snapshot formats are unchanged.

## Reproduce

```bash
PYTHONPATH=. python3 experiments/native_hp_encode_speed.py
MYCELIUM_NATIVE=on python3 -m pytest -q tests/test_native_bridge.py tests/test_high_recall_perf.py
cargo test --workspace
```
