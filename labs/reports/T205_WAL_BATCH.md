# T205: batched WAL frame encoding

Status: done on `perf/t205-wal-append-batch`. Stacked on T204; not merged yet.

Scope: engine/performance only. This change does not touch SQL, dialect,
adapter, or connector files.

## Problem

`put_many` and `write_batch` already wrote one WAL frame, but building that
frame was not batched. Every item allocated a key prefix, a JSON payload
prefix, and a vector prefix, joined those pieces, then joined every item again
into the frame body. Compact writes also base64-encoded each code into the
internal record only for the encoder to decode it back to raw bytes.

The WAL format did not change. Only the encoder path changed.

## Changes

- `mycelium/store/wal.py` writes frames into one `bytearray` with
  `_write_key`, `_write_payload`, `_write_vector`, and `_write_code`.
- A `None` payload uses a shared `null` prefix instead of a fresh
  `json.dumps` call per item.
- Internal `put_many` and `put_many_code` records carry NumPy vectors and raw
  code bytes. The encoder accepts both raw bytes and base64 strings.
- `code_bytes()` normalizes replay input; `read_records()` still returns
  base64 strings for codes.
- The legacy JSON-lines WAL converts raw bytes and NumPy arrays through
  `_jsonable`, so old text logs keep working.
- `MyceliumKV.put`, `put_many`, and `write_batch` stop building Python float
  lists and base64 strings for the WAL.

## Measured

Host: the same Cloud Canvas sandbox, Python 3.13, NumPy 2.5.5, native bridge
off. 5,000 items, 64 dimensions. Each timing is the median of three runs; the
encoder timing is the median of five.

| Path | Before | After | Speedup |
| --- | ---: | ---: | ---: |
| `encode_record(put_many)` | 30.05 ms | 18.64 ms | 1.61x |
| `encode_record(put_many_code)` | 15.00 ms | 3.47 ms | 4.32x |
| plain `put_many` (WAL + state) | 92.0 ms | 40.8 ms | 2.25x |
| compact `put_many` (codec + WAL + state) | 97.1 ms | 73.6 ms | 1.32x |
| compact WAL + state (total - codec) | 43.6 ms | 29.6 ms | 1.47x |

WAL bytes are unchanged: 1.364 MB for the plain `put_many` frame and 0.549 MB
for the compact `put_many_code` frame. The codec path is unchanged; the
compact total includes codec time and is reported only for context.

## Correctness

- New frames are byte-identical to the previous encoder for all seven WAL
  operations, at both `MYCW1` and `MYCW2` frame versions.
- `tests/test_wal.py` adds raw-code and NumPy-vector round trips and a legacy
  JSON WAL append with raw values.
- Existing replay, torn-tail, checksum, and compact-WAL tests pass.

## Tests

- `python -m pytest -q tests/test_wal.py tests/test_store.py
  tests/test_write_batch.py tests/test_incremental_compact.py
  tests/test_conditional_writes.py tests/test_db_contract.py` -> 62 passed.
- Full suite and docs gates are run before the PR.

## Limits

- `put` still appends one frame per call. Callers that have many vectors
  should use `put_many` or `write_batch`, which were already one frame and one
  fsync.
- The fsync cost per frame is unchanged. This change reduces encoding and
  Python allocation, not device latency.
- A legacy JSON-lines WAL still pays base64 for code bytes because the text
  format has no raw-byte field.
