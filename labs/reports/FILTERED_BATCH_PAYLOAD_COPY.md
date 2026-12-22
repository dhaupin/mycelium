# Filtered batch search: faster Match payload copies

## Problem

`MyceliumDB.search_batch(where=...)` returns a `Match` for every query hit, and
each hit owns a deep copy of the stored payload through `clone_payload()`.
For 16 queries and `k = 10`, that is 160 payload copies per call. A 50k,
64D equality-filtered batch spent about a quarter millisecond in those copies
and in per-hit `Match` conversion, even when the candidate scan was small.

The recursive copy checked every scalar and allocated a path string for each
child. That work is necessary for nested values and invalid payloads, but the
common payload is a flat JSON object of scalar values.

## Change

- `mycelium/jsonutil.py`: `clone_payload()` has exact-type fast paths for
  `dict`, `list`, and JSON scalars, and copies scalar children inline without
  formatting unused path strings. It still rejects non-string keys, non-finite
  floats, circular containers, and unsupported types, and keeps the fallback
  path for `Mapping`, `list`, `tuple`, and scalar subclasses.
- `mycelium/store/kv.py`: `nearest_batch_keys()` converts compact hit positions
  and distances once, then converts only the selected rows. The ranking,
  distance values, tie order, payload ownership, and public result types are
  unchanged.

No codec, snapshot format, filter semantics, distance calculation, or result
format changed. The benchmark digest includes every key and exact float hex
distance, so matching digests prove identical keys and distances.

## Measurements

Host: shared CPU-pinned container, Python 3.12.3, CPU 0. Corpus: deterministic
Gaussian `float32` vectors, 50,000 x 64D, flat index, payload `{"g": n % 100}`,
16 queries, `k = 10`, seed 20261220. Baseline is staging `948566b`; candidate
is this branch. Six alternating rounds, three trials per worker, separate fresh
subprocesses. The available native extension has `nearest_l2_subset_batch`
disabled, so both sides use the one-copy batch subset fallback.

| Filter | `search_batch` baseline -> candidate | Median speedup (round range) | Direct ranking baseline -> candidate | Median speedup | Digest |
| --- | ---: | ---: | ---: | ---: | --- |
| equality 1% | 0.8814 -> 0.7976 ms | 1.12x (1.05-1.18x) | 0.8234 -> 0.7318 ms | 1.14x | match |
| range 10% | 3.1413 -> 3.2944 ms | 0.99x (0.92-1.09x) | 2.7496 -> 2.7587 ms | 1.00x | match |
| `$or` pair 2% | 1.1301 -> 1.0521 ms | 1.08x (1.00-1.18x) | 1.0587 -> 0.9697 ms | 1.10x | match |
| range all 100% | 26.8515 -> 28.0873 ms | 0.98x (0.89-1.02x) | 23.9775 -> 24.8743 ms | 0.97x | match |

The narrow filters improve because payload copying is a larger part of their
total. The range rows are dominated by the candidate scan and key-set
materialization; their medians are within host noise, and some individual
rounds were slower. This receipt does not claim a gain for wide filters.

A direct call microbenchmark (2,000 calls, minimum of 9 samples) measured
`clone_payload({"g": 1})` at 1.534 -> 0.904 us per call (1.70x) and a nested
object/list payload at 4.502 -> 2.270 us per call (1.98x). This microbenchmark
is separate from the committed receipt.

## Verification

- `tests/test_0_4_core_safety.py`: copy ownership, strict JSON equality,
  circular rejection, scalar/subclass fallback, and nested error paths.
- `tests/test_payload_json.py`: strict JSON rejection on write, flush, and
  verify paths.
- `tests/test_filtered_search_prefilter.py`, `tests/test_payload_index.py`,
  `tests/test_kv.py`, `tests/test_filters.py`, and `tests/test_0_4_collection.py`:
  filtered search, payload index, batch search, filter, and collection behavior.

Focused Python set: 90 passed, 1 skipped.

## Reproduce

```bash
PYTHONPATH=. python3 experiments/filtered_batch_subset_speed.py \
  --count 50000 --trials 3 --cpu 0 --alternating-median --rounds 6 \
  --baseline-source /path/to/staging-948566b \
  --baseline-native-dir /path/to/native-out \
  --candidate-source /path/to/this-branch \
  --candidate-native-dir /path/to/native-out \
  --out labs/data/filtered_batch_clone_50k.json
```

Receipt: `labs/data/filtered_batch_clone_50k.json`.

## Limits

- One shared host and one 50k x 64D synthetic corpus; this is not a 1M or
  production latency claim.
- The measured extension lacks `nearest_l2_subset_batch`, so the benchmark
  covers the Python fallback ranking path. The payload-copy saving applies to
  both native and fallback paths because `Match` assembly is shared Python
  code.
- Wide filters and rows dominated by scanning show no measurable gain.
- The public API still clones every returned payload. This change does not
  weaken payload ownership.
