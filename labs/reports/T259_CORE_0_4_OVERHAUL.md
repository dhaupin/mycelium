# T259-CORE-HC8D5 - 0.4.0 core overhaul

Date: 2026-12-19
Branch: `hypha/0.4.0-overhaul` (from staging `1903014`)

## What changed

The 0.4.0 pass tightened correctness first, then made the hot path faster and
the public model more flexible. Formats, default lane, and the core/extension
import boundary stay unchanged.

### Safety and correctness (T259-CORE, T262-REL)

- Vectors and payloads are owned copies at public write and read boundaries.
  `json_equal()` gives strict JSON semantics across filters, replication, and
  branches. Mutating a caller array or returned payload cannot corrupt a store
  or its payload index.
- `restore()` writes and fsyncs an intent marker and recovers it on open, so a
  crash between WAL removal and snapshot replacement cannot lose acknowledged
  writes or replay stale WAL records into a restored snapshot.
- `verify()` checks the live payload index and accepts intentionally
  `load_vectors=False` handles; vector-requiring calls fail with clear errors.
- Transactions materialize and prevalidate batches, own staged data, and
  deep-copy savepoints.
- Delta journals and change feeds roll back partial appends. Portable and delta
  payloads are strict JSON. Branch manifests carry `space` and reject merges
  across mismatches. Backups and branch metadata fsync files and directories.
- Shared readers open on read-only media without a writable lock sidecar and
  still never repair a torn WAL.

### Performance (T261-PERF)

- One owned contiguous vector matrix and cached squared norms serve exact flat
  search, batch search, and filtered subset search. The decoded code matrix is
  cached for `source="codes"`.
- `PayloadIndex.add_many()` merges ordered lists once for batch writes; raw-code
  WAL replay avoids base64 round-trips; IVF batch search routes and reranks in
  groups.
- 50k x 64D filtered search, compared with staging `1903014` on the same VM,
  min of 5 trials, identical result digests:

| case | single before -> after | batch before -> after |
| --- | ---: | ---: |
| equality `g=1` | 3.03 -> 1.70 ms (1.78x) | 4.73 -> 3.39 ms (1.40x) |
| all-rows range `n>=0` | 23.32 -> 15.97 ms (1.46x) | 29.10 -> 20.77 ms (1.40x) |
| `$or` `g=1 or g=2` | 6.48 -> 3.56 ms (1.82x) | 8.52 -> 6.24 ms (1.37x) |

Receipt: `labs/data/filtered_search_t261_mbwjj.json`.

Primitive probes (agent runner, same VM class): `PayloadIndex.add_many` on 30k
rows 247 -> 146 ms; IVF batch search on 3.6k x 8D, 120 queries 19.13 -> 12.82 ms;
cached-norm subset L2 on 10k x 64D 55.4 -> 22.6 ms, all with parity checks.

### Flexibility (T260-API, T264-EXT)

- `mycelium.Collection`, `collection_capabilities()`, and `open_collection()`
  give local, key-sharded, vector-sharded, and portable handles a shared query
  surface. Sharded handles now support filtered search/batch/count/scan with
  key bounds and exact merged ordering.
- HTTP collection routes use per-collection key namespaces, closing cross-table
  leakage. `/srv` validates bounded strict JSON for args and results. Extension
  modules load lazily, with in-process adapter aliases and connector capability
  metadata.

### Cross-runtime parity (T263-BRIDGE)

- Node reads and writes all four codecs, normalizes a loaded `MYCS4` snapshot
  into a valid `MYCS3` save, supports `where` and `searchBatch()`, and matches
  Python half-even 17-digit float formatting for `MYCS4` content hashes.
- Node shard and remote readers reject traversal, absolute paths, symlinks,
  bad hashes, and spec/lane/space mismatches. The Vant sidecar fixes
  `explain=true` without a filter, reports per-collection metadata, and serves
  read-role `/search-batch`; the connector adds `searchBatchAsync()`.
- Rust caps manifest inflation at 256 MiB, checks section lengths before
  integer casts, and validates `packed-e8` manifests.

### Release package (T265-DOCS)

Version 0.4.0 is updated in Python, npm, Rust, native-wheel, and lockfile
surfaces. `docs/API.md` and `docs/UPGRADING.md` document the public collection
surface and compatibility rules. README, HUMANS, and docs index use the
local-first vector database positioning and keep the measured limits.

## Checks

- Python full suite: **1746 passed, 38 skipped** (includes sidecar tests and
  SQL corpora).
- Node full suite: **263 passed**.
- Sidecar suite: **36 passed**.
- Docs check: **279 markdown files, 0 missing links, 0 version drift**.
- Release check: versions agree on **0.4.0**; release notes extract cleanly.
- Task key check, extension schemas, and npm package check: clean.
- Rust: `cargo` was not present on the final runner. The bridge agent reported
  `cargo test --workspace` 20/20 passed and format checks passed on its runner;
  rerun on a Rust host before tagging.

## Limits kept

- No snapshot/WAL/delta format changes.
- Default lane stays `packed-residual-e8` 6+5.
- `MYCS4` remains a read-only range format in Node; saving normalizes to MYCS3.
- No network shards, consensus, or cross-shard transactions were added.
- One declared SHA-256 `sha256` check in `VectorShardedRemote` is opt-in with
  `verifyChecksums` so ordinary range reads stay bounded.
