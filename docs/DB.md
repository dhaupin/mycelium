---
permalink: db
layout: default
title: "Database contract"
description: "Mycelium is a local vector database, not a benchmark wrapper: one writer per path, WAL replay, and atomic snapshots."
---

# Database contract

Mycelium is a local vector database, not a benchmark wrapper. `MyceliumDB` must
behave predictably under normal use and failure; bytes are in [FORMAT.md](/mycelium/format).

## What is guaranteed now

- **One writer per path.** Opening a writable database acquires an exclusive
  `<path>.lock`; a second writer raises `DatabaseLockedError`.
- **Shared readers.** `MyceliumDB.open(path, readonly=True)` takes a shared lock.
  Readers coexist; writers wait for readers, and readers wait for a writer's
  exclusive lock. A reader only flocks the sidecar, so a readonly open works on
  a read-only mount if the sidecar exists; a first-ever readonly open still
  needs a writable directory.
- **Default index profile.** `index="auto"` uses exact `flat` below 50,000
  vectors, then `e8ivf` for 8-aligned dims, `ivf` for 4-aligned dims, and
  `flat` otherwise. The resolved index persists; existing snapshots keep it.
  Pass `index=` for another profile. See [LANES.md](/mycelium/lanes).
- **Snapshot layout.** `persist_index=False` omits saved index arrays and
  rebuilds them from codes on open; `snapshot_compresslevel` accepts 0-9
  (default 6, persists the index). On IVF lanes, `persist_q8=False` omits the
  warmed int8 scan matrix and falls back to float32 decode; default `True`.
- **Compact storage.** Vector rows keep their input `float32` or `float64`
  width; compact snapshots record `vector_dtype` and restore it. E8 IVF codes
  use the smallest safe integer dtype (`int8`, `int16`, `int32`, or `int64`)
  and promote if a later chunk needs more range. On 1M SIFT: 1.4 GB steady RSS,
  224 MB snapshot; index build fits a 10k sample and adds 100k chunks.
- **Adaptive search.** `E8IVFPQIndex`/`D4IVFPQIndex` accept `adaptive_nprobe`
  and `adaptive_extra`; a query probes extra cells when the next centroid is
  close to the nearest one. The default remains fixed nprobe.
  `search_batch()` shares one warmed index across a batch.
- **Read-only means read-only.** A readonly handle supports reads, search,
  `backup`, `export_portable` (with an empty WAL), and `verify`; `put`,
  `put_many`, `delete`, and `flush` raise `PermissionError`.
- **Context manager and close.** `with MyceliumDB.open(...) as db:` closes and
  flushes on exit, including when the body raises; reads and writes after
  `close()` raise `RuntimeError`.
- **Keys and iteration.** `keys()`, `__iter__`, `__contains__`, `__len__`,
  `items()`, and `__getitem__` are available on the package facade.
- **Point and batch reads.** `get` returns a `(vector, payload)` tuple and
  raises `KeyError` on a miss; `get_many` returns `GetItem` objects in input
  order and reports misses as `found=False`. See [READS.md](/mycelium/reads).
- **Partial updates.** `update` replaces the vector or payload or shallow-merges
  a payload object. See [UPDATES.md](/mycelium/updates).
- **Prefix deletion.** `delete_prefix` and `clear` remove a key range through
  one batch-delete WAL frame. See [PREFIX_DELETE.md](/mycelium/prefix-delete).
- **Conditional writes.** `compare_and_set`, `delete_if`, `delete_many`:
  compare-and-set, conditional delete, one-frame delete. See
  [CONDITIONAL_WRITES.md](/mycelium/conditional-writes).
- **Atomic mixed batches.** `write_batch` applies ordered puts and deletes
  through one `batch` WAL frame. See [BATCHES.md](/mycelium/batches).
- **Filtered counts and deletion.** `count(where=...)` and `delete_where(where)`
  reuse the payload planner; deletion is one `delete_many` frame. See
  [FILTERS.md](/mycelium/filters).
- **Filtered payload updates.** `update_where(where, payload=...)` or
  `merge_payload=...` updates matching payloads and keeps vectors. See
  [UPDATES.md](/mycelium/updates).
- **Explicit compaction.** `compact()` flushes pending WAL frames into the
  snapshot and reports the WAL bytes consumed. See [CLI.md](/mycelium/cli).
- **Explicit refit.** `refit(vectors=None)` refits the compact codec, re-encodes
  every code, increments `fit_generation`, and saves atomically. `fit_policy`
  (`"warn"` default, `"refit"`, `"error"`, `"ignore"`) handles clipped writes;
  `"refit"` runs before encoding so new vectors are not lost. `stats()` and
  `verify()` report `fit_generation`, `fit_sha256`, `fit_basis`, `saturation`,
  and `reconstruction`. See [LANES.md](/mycelium/lanes#fit-lifecycle-t95).
- **Node-created snapshots.** The Node CLI `init` creates a new `MYCS3` file,
  optionally seeded from a batch, and Python can import it; see
  [vant README](https://github.com/dhaupin/mycelium/blob/main/integrations/vant/README.md).
- **Durability.** Writes append to the `MYCW2` WAL with a CRC-32 per frame and
  the fsync policy; a failed append is truncated back before returning, so an
  unacknowledged frame cannot replay. Flush writes a temporary snapshot and
  atomically replaces it; portable export is checksummed. Legacy `MYCW1` logs
  stay readable and rewrite as `MYCW2` on append; a pre-`MYCW2` binary cannot
  read the new magic, so flush before downgrading.
- **Backup and restore.** `backup(destination)` flushes first, copies the
  snapshot atomically, and returns `path`, `bytes`, `count`, `dim`, and
  `sha256`. `MyceliumDB.restore(backup, target, overwrite=False)` validates
  first, refuses a source with a non-empty WAL or an existing target unless
  `overwrite=True`, removes stale WAL, and returns a writable handle.
- **Portable import.** `MyceliumDB.import_portable(source, target,
  overwrite=False)` creates a writable database from `MYCS1`-`MYCS4`, keeping
  keys, payloads, codes, and vectors. Bad checksums and delta journals fail
  closed before the target changes.
- **Keyspace scan.** `scan(prefix=None, where=None, limit=100, after=None,
  before=None, reverse=False, include_vectors=False, start=None, end=None)`
  returns a `ScanPage` with key-ordered items, an exclusive cursor, and
  `has_more`. See [SCAN.md](/mycelium/scan).
- **Payload filters.** `search(..., where=...)` filters payloads before the top
  `k`; equality, membership, and ordered predicates use a payload index, and
  non-indexable operands fall back to a scan. `build_payload_index()` persists
  postings in the next snapshot; later opens load them, and writes update them
  in place. `plan_filter(where)`, `payload_index_stats()`, and
  `stats()["payload_index"]` expose the plan and size. `search_with_budget()`
  returns matches plus a `SearchExplain` record for candidates, bytes, latency,
  recall target, and fallback; with `calibration=...` it accepts a
  `mycelium-search-perf@1` receipt or `SearchCalibration` and reports measured
  recall for the selected fixed plan. See [FILTERS.md](/mycelium/filters) and
  [BUDGET.md](/mycelium/budget).
- **Lane scope.** `stats()["lane_visibility"]` reports `public` or `private`.
  A private lane reads, writes, backs up, and restores locally, but
  `export_portable()` requires `release_lane=True`; visibility is publication
  control, not encryption. It is fixed at creation: reopening with another
  `lane_visibility` raises `ValueError`, so release only happens through an
  explicit `release_lane=True` export.
- **Reproducible export.** `export_portable(sort_keys=True, timestamps=False)`
  orders records by key and omits `created`, so equal stores export
  byte-identically. `format="mycs4"` writes the section-directory container for
  ranged reads; default `mycs3`. See [FORMAT.md](/mycelium/format).
- **Delta conflicts.** A portable handle reports `stats()["delta"]` with
  `records`, `deletes`, `duplicates`, and `duplicate_records`; replay is
  last-write-wins, and `verify()["snapshot"]` repeats the counts. See
  [GIT_DELTA.md](/mycelium/git-delta).
- **Verify.** `verify()` checks count, dimension, key uniqueness, readable
  vectors and payloads, compact code widths, and the backing snapshot or
  portable checksum. Corrupt, truncated, and wrong-dimension data raise
  `ValueError`; a closed handle raises `RuntimeError`. A torn WAL tail repaired
  during this open makes `ok` false and `degraded` true until
  `acknowledge_repair()`; see [WAL repair reporting](#wal-repair-reporting).
- **Recovery.** The WAL replays on open; a deleted key is not resurrected. A
  truncated or corrupt tail is truncated at the last good frame, and the repair
  is reported, not silent.

## WAL repair reporting

A crash can leave a partial frame in the WAL. A writable open stops at the last
complete frame, truncates the unreadable tail, and records what it dropped:

```python
with MyceliumDB.open("demo.npz") as db:
    db.stats()["wal"]["repaired"]
    # {"truncated_bytes": 136, "dropped_frames": 3,
    #  "keys": ["k3", "k4", "k5"]}
    # A checksum failure adds "reason": "checksum".
    db.verify()["ok"]  # False: this open lost acknowledged frames
    db.acknowledge_repair()  # returns the report; verify() is ok again
```

`stats()` and `verify()` expose the same `wal` block:

| Field | Meaning |
| --- | --- |
| `path` | WAL sidecar path, or `null` when logging is off |
| `pending` | the WAL still holds unflushed frames |
| `repaired` | `null` for a clean log, otherwise the report below |
| `acknowledged` | this handle called `acknowledge_repair()` |

`repaired` holds `truncated_bytes` (bytes removed, `0` if truncate failed),
`dropped_frames` (complete frames removed after the damaged one), and `keys`.
A `MYCW2` checksum failure adds `reason: "checksum"`. An incomplete frame is not
counted as dropped, but its bytes are in `truncated_bytes`.

A read-only open does not truncate. It reports `truncated_bytes: 0` and
`deferred: true`, so `verify()["ok"]` is false and a reader cannot accept a
damaged tail. A later writable open truncates it, records the removed bytes,
and stays degraded until `acknowledge_repair()`; the next open starts clean.
Acknowledge only after accepting the lost frames; truncation is never undone,
so a bad tail cannot block later appends.

## Not guaranteed yet

- Multi-writer concurrency or automatic failover across a replica cluster.
- Cross-process transactions or rollback of a committed batch.
- Offset pagination on core scan (HTTP record pages use keyset cursors;
  `/rest/v1` has offset). Live `scan()` is not isolated; use `scan_view()` for
  a consistent multi-page view.
- General secondary indexes beyond the payload index, or SQL on the core
  `MyceliumDB` object. SQL runs through the optional `mycelium_ext` adapters
  and connectors; see [SQL.md](/mycelium/sql).
- Online rebalancing across shards.
- Automatic stale-lock cleanup: the OS lock is authoritative, so a stale
  `.lock` file is harmless but remains on disk.

## Minimal use

```python
from mycelium import DatabaseLockedError, MyceliumDB

with MyceliumDB.open("demo.npz", dim=64, compact=True, auto_flush=False) as db:
    db.put("doc-1", vector, {"source": "example"})
    vector_out, payload = db["doc-1"]
    hits = db.search(query, k=5)
    db.export_portable("demo.mycs")

with MyceliumDB.open("demo.npz", readonly=True) as reader:
    hits = reader.search(query, k=5)
```

## Lifecycle

```python
from mycelium import MyceliumDB

with MyceliumDB.open("demo.npz", dim=64, compact=True, auto_flush=False) as db:
    db.put("doc-1", vector, {"source": "example"})
    backup = db.backup("demo-backup.npz")
    report = db.verify()
    assert report["ok"] and report["snapshot"]["sha256"] == backup["sha256"]

restored = MyceliumDB.restore("demo-backup.npz", "demo-restored.npz")
restored.put("doc-2", vector, {"source": "restored"})
restored.close()

imported = MyceliumDB.import_portable("demo.mycs", "demo-imported.npz")
imported.verify()
imported.close()
```

Semantics:

- `backup` flushes a writable handle first. A readonly handle is copied only
  with an empty WAL; otherwise the call raises `RuntimeError` (stale snapshot).
  The copy uses a temporary file, fsync, and atomic replace.
- `restore` loads and validates the backup before replacing `target`. It raises
  `FileNotFoundError` for a missing backup, `RuntimeError` for a source with a
  non-empty `<backup>.wal`, `ValueError` for a corrupt, truncated,
  wrong-dimension, or portable backup, `FileExistsError` for an existing target
  without `overwrite=True`, and `DatabaseLockedError` when another writer holds
  the target.
- `import_portable` reads the base snapshot and applies its `MYCD3` delta
  through the portable reader. A checksum, truncation, or delta error raises
  `ValueError` before the target is created. The store keeps the snapshot's
  codec, width, keys, payloads, and codes, then opens writable with a WAL.
- `verify` is read-only and works on writable, readonly, and portable handles.
  It reports `ok`, `degraded`, `count`, `dim`, `index`, `compact`, `codec`,
  `portable`, per-area flags, `wal_pending`, a `wal` block (`repaired`,
  `acknowledged`), and a `snapshot` block (`bytes`, `sha256`, `count`, `dim`).
  Unflushed compact stores report `codes_ok: null` until a flush fits a codec; a
  repaired WAL sets `degraded: true` and `ok: false` until `acknowledge_repair()`.

The restored and imported files are ordinary Mycelium snapshots: reopen them
with `MyceliumDB.open`, back them up again, or export them as portable.

## Tests

Lifecycle tests cover the context manager, iteration/items, reopen after close,
second-writer rejection, lock release, closed-state errors, shared read-only
readers, writer/reader exclusion, and read-only mutation rejection; distributed
semantics are not claimed. `tests/test_db_lifecycle.py` covers backup/restore
round trips, point-in-time backup, target refusal, overwrite, stale-WAL
removal, corrupt and truncated backups, portable import from Python and
Node-written `MYCS3` snapshots (delta journal and `packed-d4` lane), bad
checksums and deltas, verify on all handles, wrong dimensions, readonly
restrictions, a locked target, and crash-replay after import.

The end-to-end receipt is `labs/data/db_vslice_report.json`, regenerated by
`python -m experiments.db_vslice`. It crosses create, batch write, get, search,
delete, export, import, backup, restore, Python CLI, and Node CLI on a 128x64D
collection, and fails if any check or expected count drifts.
