# T204: packed-codec batch paths

Status: done on `perf/t204-packed-codec-batch`. Not merged yet.

Scope: engine/performance only. This change does not touch SQL, dialect,
adapter, or connector files.

## Problem

`PackedD4Codec`, `PackedE8Codec`, and `PackedResidualE8Codec` encoded and
decoded one vector at a time. A compact `put_many` of 5,000 64D vectors spent
about 2.5 s in Python, and compact WAL replay decoded one code per record. The
D4-PQ and E8-PQ indexes also built from scalar encode/decode loops.

## What changed

- `mycelium/store/packed.py`
  - `encode_batch` and `decode_batch` now use chunked vectorized helpers for
    D4, E8, and residual E8. `_iter_chunks` reads the current `_BATCH_CHUNK`
    (8192) instead of a value captured at definition time.
  - E8 parity repair keeps the scalar tie-break: the first coordinate with the
    largest absolute value is adjusted. The batch path had used the most
    negative value, which changed one block in 333 random vectors.
  - Empty input and wrong-width code arrays still fail closed.
- `mycelium/store/kv.py`
  - `put_many_code` WAL replay decodes the record's codes in one batch and then
    applies the results in order. Per-record ordering and payloads are
    unchanged.
- `mycelium/store/d4_index.py`, `mycelium/store/e8_index.py`
  - `add()` and `load_state()` use batch encode/decode.
  - `decode_batch(..., dtype=float)` preserves the scalar float64 decoded
    values for index internals; the default remains float32 for existing
    callers.
- `experiments/codec_batch_bench.py` writes
  `labs/data/t204_codec_batch.json`.

## Exactness

The batch paths were checked against the scalar paths across:

- D4 dimensions 8, 16, 32, 64 and 2-8 bits per coordinate.
- E8 dimensions 8, 16, 24, 64 and 2-8 bits per coordinate.
- Residual E8 with base 2/4/6/8 bits and residual 2-8 bits.
- Random data, clipped `+/-1e6` vectors, chunk boundaries, and the E8 parity
  tie fixture.

Batch encode bytes equal scalar encode bytes, and batch decode arrays equal
scalar decode arrays exactly. D4-PQ and E8-PQ index codes and decoded arrays
also equal their scalar equivalents.

## Measurements

Host: the same Cloud Canvas sandbox, Python 3.13, NumPy 2.5.5, native bridge
off. 5,000 vectors, 64 dimensions. Times are per vector unless noted.

| Path | Scalar | Batch | Speedup |
| --- | ---: | ---: | ---: |
| D4 encode | 201.86 us | 3.52 us | 57.3x |
| D4 decode | 46.17 us | 2.48 us | 18.6x |
| E8 encode | 426.44 us | 6.16 us | 69.2x |
| E8 decode | 35.93 us | 2.51 us | 14.3x |
| residual E8 encode | 482.95 us | 10.40 us | 46.4x |
| residual E8 decode | 52.54 us | 5.49 us | 9.6x |

Compact WAL, 5,000 vectors:

| Path | Scalar | Batch | Speedup |
| --- | ---: | ---: | ---: |
| `put_many` | 2,528.3 ms | 106.1 ms | 23.8x |
| replay `load` | 305.8 ms | 62.7 ms | 4.9x |

The compact WAL is 0.549 MB and the base snapshot is 2 KB, so the load
measurement is WAL replay rather than a snapshot read.

PQ kernels, 5,000 vectors:

| Path | Scalar | Batch | Speedup |
| --- | ---: | ---: | ---: |
| D4-PQ encode | 177.3 ms | 13.4 ms | 13.2x |
| D4-PQ decode | 204.4 ms | 12.0 ms | 17.0x |
| E8-PQ encode | 726.0 ms | 12.0 ms | 60.4x |
| E8-PQ decode | 38.4 ms | 0.8 ms | 47.4x |

`experiments/kv_bench.py`, 10,000 x 64D, shows the same effect on the full
index path. Before T204 and after T204 on this host:

| Index | First-query index build | Snapshot load | Recall@10 |
| --- | ---: | ---: | ---: |
| D4-PQ | 896.7 ms -> 99.5 ms | 498.2 ms -> 107.9 ms | 0.968 |
| E8-PQ | 1,407.9 ms -> 111.9 ms | 243.7 ms -> 167.6 ms | 0.991 |

Flat, IVF, and E8-IVF recall and latency are unchanged.

## Tests

- `tests/test_packed.py`: chunked batch parity, clipping, wrong-width rejection.
- `tests/test_packed_e8.py`: chunked batch parity for E8 and residual E8, and
  the parity-tie fixture.
- `tests/test_store.py`, `tests/test_e8.py`: PQ index batch add equals scalar
  codes and decoded arrays.
- `decode_batch` validates every code width before native dispatch, so the
  native and Python paths raise the same `packed codes must be N bytes`
  message. The native-python CI job caught the earlier native-only wording.
- Full Python suite: 1,206 passed, 23 skipped.
- `python scripts/check_docs.py`, `check_release.py`, and
  `check_published.py` are run in the lane gate.

## Limits

- `scalar-int8` remains a scalar pilot; it was not changed.
- A WAL with many separate `put_code` records still decodes one code per
  record. The batched path covers `put_many_code`.
- The native PyO3 bridge already had batch methods; this change is the pure
  Python fallback and the compact replay/index build around it.
