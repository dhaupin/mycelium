# Sharded search resident cache for repeated small batches

Date: 2026-12-22
Base: `staging` `c5560be`

## Gap

`ShardedSearch` kept only `resident_shards` decoded at once and unloaded each
group after every `search_batch()`. `search()` calls `search_batch([vector])`,
so repeated small batches paid the full group load and checksum cost again.
T240 measured true SIFT 10M with 4 resident shards: 181.5 s load, 9.79 GB RSS,
2.17 ms p50, and 446 QPS, with a documented limit that every batch reloads.

## Change

- `mycelium/store/sharding.py`: `ShardedSearch` accepts
  `resident_cache: bool = False`. The default stays bounded: with
  `resident_shards < shards`, every batch reloads and unloads its groups.
  With `resident_cache=True`, each loaded group stays in `_group_cache` and a
  later batch reuses it. Missing groups in a batch still load through
  `_run_shard_loads` with at most `resident_shards` shards per group.
- `last_timing` now also reports `loaded_shards`, `cache_hits`, and
  `cached_shards`; `stats()` reports `resident_cache` and `cached_shards`.
  `loaded_shards == 0` and `cache_hits == shards` makes a warm repeat visible.
- `verify()` still calls `_load(..., use_cache=False)`, so it always reads and
  checksums files from disk even when a group is cached. `close()` clears both
  caches and shuts down the worker pools.
- `experiments/product_fanout.py`: added `--resident-cache` and the receipt
  field `resident_cache`; the flag requires `--resident-shards`.
- `experiments/sharded_search_cache_speed.py`: small repeat-batch benchmark.

Memory is explicit: `resident_cache=True` retains every group it has loaded.
After one full fanout, all shards remain decoded, so memory equals an
all-shard handle. T240's all-loaded index-only handle used 8.76 GB. The bounded
default and the per-group `resident_shards` load cap are unchanged.

## Benchmark

Small synthetic flat shard set: 8 shards, 40,000 rows, 64 dimensions, 2
queries per batch, 5 batches, 5 alternating rounds, `resident_shards=2`,
`search_workers=1`, `k=5`, checksum verification enabled. Batch 1 warms the
cache; batches 2-5 measure warm repeats. Bounded and cached handles ran in
separate fresh handles each round, with order reversed on even rounds.

| Case | Bounded | Resident cache | Speedup |
| --- | ---: | ---: | ---: |
| Warm batch median (ms) | 90.9589 | 3.3404 | 27.23x (25.85-33.76x) |
| All 5 batches total median (ms) | 453.9512 | 103.5750 | 4.40x |

The cached handle loaded 8 shards and had 0 cache hits on batch 1, then loaded
0 shards and had 8 cache hits on each later batch. The bounded handle loaded 8
shards on every batch and kept 0 cached shards. All result digests matched the
all-shard `ShardedDB` output across all rounds:
`f51ef358dfa3f35109953ebbe4fd1e7bdfbbc6261d098009701ad178958b64b6`.

Reproduce:

```bash
python3 -m experiments.sharded_search_cache_speed \
  --shards 8 --count 40000 --dim 64 --queries 2 --batches 5 --rounds 5 \
  --resident-shards 2
```

## Verification

- `tests/test_sharded_search.py`, `tests/test_product_fanout.py`,
  `tests/test_0_4_collection.py`, and `tests/test_rd_p2_shard_engine.py`:
  33 passed.
- New tests prove the default reloads every batch, the opt-in cache does not
  reload warm repeats, filtered and unfiltered outputs/order match uncached and
  all-shard results, `verify()` still detects tampered shards with a warm
  cache, `resident_cache` is type-checked, and `close()` clears caches.
- `compileall` and `git diff --check`: passed.

## Limits

- This is a small synthetic benchmark, not a 10M SIFT run. It measures repeated
  small-batch reuse on one shared VM host.
- A warm cached batch does not re-read or re-hash its already verified groups.
  That is why repeated loads disappear; call `verify()` to check the files on
  disk again.
- Memory grows as groups load. `resident_cache=True` is opt-in for a serving
  mode that accepts all-shard memory; the bounded default stays the safe low
  memory choice.
