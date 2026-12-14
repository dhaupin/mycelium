# T170 - pure-Python top-k fast path

## What changed

`mycelium/store/l2.py` now uses `numpy.argpartition` plus a distance/index
`lexsort` for the no-native fallback when `k < len(rows)`. When `k` covers the
whole row set it uses a stable argsort. The result keeps the native tie order:
lowest distance first, then lowest row index.

This path is used by source installs without `mycelium-db-native`, by flat
searches, and by the Python subset fallback. The native PyO3 scan is unchanged.

## Measurement

100,000 x 64 float32 rows, top-10, Python fallback, three repetitions:

| Path | Time |
| --- | --- |
| `argsort` | 5.30-5.80 ms |
| `argpartition` + lexsort | 1.32-1.77 ms |

The output row ids were identical. The measured speedup is about 3-4x on this
sandbox; it is a fallback improvement, not a native-path claim.

## Evidence

```text
python -m pytest -q tests/test_l2.py
2 passed
```

The tests cover distance/index tie order and `k` larger than the row count. The
full pure-Python suite is 971 passed, 23 skipped.
