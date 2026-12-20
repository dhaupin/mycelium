# T274-CORE-VZSYC - High-recall codecs with e8pq and e8ivf indexes

Task key: `T274-CORE-VZSYC`  
Date: 2026-12-20

## Question

Verify that `packed-residual-e8-hp` and `packed-residual-e8-e8` work end to
end with the `e8pq` and `e8ivf` indexes that `select_lane()` now recommends.
Add tests and measurements for write, flush, compaction, reopen, shards, and
search.

## What changed

- `mycelium/store/kv.py`: fresh non-flat indexes now start dirty, and a single
  `put()` on a fresh or empty-warmed index no longer calls incremental `add()`
  before a fit. This fixes `e8ivf` raising `k must be between 1 and the number
  of points` on the first single-record write; the index builds from the full
  corpus on the next search or warm.
- `mycelium/portable_reader.py`: `PortableSnapshot.to_store()` accepts a
  validated `index` name and index keyword options.
- `mycelium/store/sharding.py`: `ShardedDB.load_portable()` passes the manifest
  storage index and options into `from_portable()`. Portable shards now reopen
  as `e8pq`/`e8ivf` and build that index lazily from decoded rows on the first
  search; before this fix they raised `shard index does not match manifest`.
- `tests/test_high_recall_indexes.py`: new end-to-end tests for both codecs
  and both recommended indexes.
- `experiments/high_recall_index_bench.py` and receipt
  `labs/data/high_recall_indexes_t274_vzsyc.json`: reproducible 5000 x 64D
  measurements for write, flush, warm, search, compaction, reopen, shards, and
  portable shards.

The default `packed-residual-e8` 6+5 lane, existing lane ids/hashes, and
snapshot formats are unchanged. `mycelium/lane_select.py` still recommends
`e8pq` by default and `e8ivf` for the `latency` preference.

## Measurements

Corpus: 5000 clustered 64D float32 vectors (16 clusters), 40 held-out queries,
k=10, seed 11. Options: `e8pq` candidates=250; `e8ivf` nlist=16, nprobe=6,
candidates=400. Base bits=6, residual bits=10. Run with the native extension
enabled (`MYCELIUM_NATIVE=on`, native int8 subset and quantize active), so
`e8ivf` persisted and reloaded its q8 scan matrix. Timings are one shared-VM
run; batch search timings are the minimum of 3 calls. See the receipt for
per-case detail.

### Search recall and scan work

| Codec | Index | Code bytes | Vector recall@10 (pre / reopen) | Codes recall@10 (pre / reopen) | Rows scanned | Batch search ms (pre / reopen) | Shard / portable recall@10 |
| --- | --- | ---: | --- | --- | ---: | ---: | --- |
| `e8-hp` | `e8pq` | 133 | 1.0 / 1.0 | 1.0 / 1.0 | 5000 (100%) | 18.6 / 23.8 | 1.0 / 1.0 |
| `e8-hp` | `e8ivf` | 133 | 1.0 / 1.0 | 1.0 / 1.0 | 1942 (38.84%) | 21.1 / 14.8 | 1.0 / 1.0 |
| `e8-e8` | `e8pq` | 134 | 1.0 / 0.9975 | 0.9975 / 0.9975 | 5000 (100%) | 18.3 / 20.7 | 1.0 / 1.0 |
| `e8-e8` | `e8ivf` | 134 | 1.0 / 0.9975 | 0.9975 / 0.9975 | 1942 (38.84%) | 16.5 / 15.0 | 1.0 / 1.0 |

Recall is measured against exact top-10 keys from the original vectors.
`e8pq` scans every decoded row; `e8ivf` scans 1942 rows after routing to 6 of
16 cells. `e8ivf` ran with the q8 scan active and `q8_loaded=true` after
reopen for both codecs.

For `e8-e8`, 3 of 40 query key lists changed on reopen versus pre-close, with
a maximum returned-distance delta of 0.00202612. The compact snapshot keeps
codes, so after reopen reranking uses decoded q10 vectors instead of the
original float32 vectors held by the writer; this is expected lane behavior,
not an index-load failure. `e8-hp` had 0/40 key-list changes on reopen.

### Lifecycle, compaction, and shards

| Codec | Index | Snapshot after flush (B) | Snapshot after warm (B) | Reopen index ready | Reopen snapshot (B) | Portable index types | Portable reopen batch ms |
| --- | --- | ---: | ---: | --- | ---: | --- | ---: |
| `e8-hp` | `e8pq` | 694777 | 892246 | true | 892270 | 3 x `E8PQIndex` | 52.5 |
| `e8-hp` | `e8ivf` | 694817 | 1058104 | true | 1054341 | 3 x `E8IVFPQIndex` | 56.1 |
| `e8-e8` | `e8pq` | 699816 | 897284 | true | 897307 | 3 x `E8PQIndex` | 36.5 |
| `e8-e8` | `e8ivf` | 699852 | 1063141 | true | 1059373 | 3 x `E8IVFPQIndex` | 49.9 |

- **Write and flush:** `put_many` took 42.6-157.4 ms (single run, noisy on the
  shared VM), flush 116.2-140.2 ms, and `warm_index` 206.5-265.3 ms.
- **Compaction:** adding one record and deleting one record, then `compact()`,
  flushed a 694799-699872 B snapshot with no stale `idx_*` arrays
  (`index_persisted=false`). The first search after compaction rebuilt the
  index in 113.5-160.7 ms; post-compaction batch search took 16.1-31.8 ms with
  recall 1.0. Closing after that search persisted the rebuilt index (reopen
  snapshot 892270-1059373 B, `index_ready_before_search=true`).
- **Shards:** 3 hash shards built, searched, flushed, and reopened with
  `e8pq`/`e8ivf` persisted on each shard; shard recall was 1.0 and reopened
  batch search was 34.5-51.1 ms. Portable shard exports kept the `e8-hp` or
  `e8-e8` lane receipt and `storage.index`; `load_portable()` restored all
  three shard indexes and recalled 1.0 after a lazy rebuild (first search
  122.4-181.3 ms, later batch search 36.5-56.1 ms).
- **Writes after warm:** the empty-warm regression test confirms a single
  `put()` followed by search works for both indexes; the main lifecycle test
  also covers a single `put()` before bulk writes.

## Tests

`tests/test_high_recall_indexes.py` covers:

- both codecs x both indexes across single and bulk write, flush, `warm_index`,
  snapshot index arrays, single and batch search from vectors and codes,
  mutation and `compact()`, reopen readonly with persisted index, and scan
  reduction for `e8ivf`;
- compaction dropping stale index arrays and a readonly reopen rebuilding the
  index lazily, then a writable reopen with `warm_index=True` re-persisting it;
- a single `put()` after warming an empty store for both indexes;
- persisted q8 scan arrays, reload, and search for `e8ivf` with both high-recall
  codecs (skipped unless the native int8 subset scan is built);
- 3-shard hash databases: search, flush, reopen with persisted index, portable
  export lane/index metadata, `load_portable()` index restoration, batch
  search, and `batch_queries=True`.

## Verification

- `python3 -m pytest -q tests/test_high_recall_indexes.py`: 14 passed, 2
  skipped (native-q8 cases only).
- `MYCELIUM_NATIVE=on PYTHONPATH=/workspace/chats/082a3af6c60337dfb75df414/native-out:. python3 -m pytest -q tests/test_high_recall_indexes.py`:
  16 passed.
- `python3 -m pytest -q tests/test_index_persistence.py tests/test_portable_shards.py tests/test_sharded_portable.py tests/test_lane_receipt.py tests/test_lane_visibility.py tests/test_kv.py tests/test_db_lifecycle.py tests/test_cli.py`
  in default mode: all existing tests passed (98 passed, 1 skipped); only the
  new single-record `e8ivf` fixture failed on its first run because it used
  nlist=8 with one row, and it passed after the fixture used nlist=1 for that
  case (new file re-run above).
- `MYCELIUM_NATIVE=on ... python3 experiments/high_recall_index_bench.py` exited
  0 and wrote `labs/data/high_recall_indexes_t274_vzsyc.json`.
