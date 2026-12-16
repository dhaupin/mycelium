---
permalink: db
layout: default
title: "Database contract"
description: "Mycelium is a local vector database, not a benchmark wrapper: one writer per path, WAL replay, and atomic snapshots."
---

# Database contract

Mycelium is a local vector database, not a benchmark wrapper. The installed
object is `MyceliumDB`; the public surface must behave predictably under normal
database use and failure. The shared byte contract is in
[FORMAT.md](/mycelium/format).

## What is guaranteed now

- **One writer per path.** Opening a writable database acquires an exclusive
  `<path>.lock`; a second writer raises `DatabaseLockedError`.
- **Shared readers.** `MyceliumDB.open(path, readonly=True)` takes a shared
  lock. Multiple readers can coexist; a writable open is blocked while they
  hold it, and readers are blocked while a writer holds the exclusive lock.
  A reader only flocks the lock sidecar, so it needs read access, not write
  access: a readonly open works when the sidecar is not writable (for example
  on a read-only mount). If the sidecar is absent it is still created, so the
  directory must be writable for a first-ever readonly open.
- **Default index profile.** A new database uses `index="auto"`: exact `flat`
  below 50,000 vectors, then `e8ivf` for 8-aligned dimensions, `ivf` for
  4-aligned dimensions, and `flat` for other dimensions. The resolved index is
  persisted; existing snapshots keep their stored index. Pass `index=` to
  choose a different profile. See [LANES.md](/mycelium/lanes).
- **Snapshot layout.** `persist_index=False` omits the saved index arrays and
  rebuilds them from the codes on open; `snapshot_compresslevel` accepts 0-9.
  The default still persists the index at level 6. On IVF lanes,
  `persist_q8=False` omits the warmed int8 scan matrix and falls back to the
  float32 decode on the next open; the default is `True`.
- **Compact storage.** Vector rows keep their input `float32` or `float64`
  width; compact snapshots record `vector_dtype` and restore that width. E8 IVF
  codes use the smallest safe integer dtype (`int8`, `int16`, `int32`, or
  `int64`) and promote automatically if a later chunk needs more range. On 1M
  SIFT this keeps steady RSS at 1.4 GB and the snapshot at 224 MB. Index build
  fits a 10k sample and adds 100k chunks.
- **Adaptive search.** `E8IVFPQIndex`/`D4IVFPQIndex` accept
  `adaptive_nprobe` and `adaptive_extra`; a query probes extra cells when the
  next centroid is close to the nearest one. The default remains fixed nprobe.
  `search_batch()` shares one warmed index across a batch.
- **Read-only means read-only.** A readonly handle supports reads, search,
  `backup` and `export_portable` (when its WAL is empty), and `verify`; `put`,
  `put_many`, `delete`, and `flush` raise `PermissionError`.
- **Context manager.** `with MyceliumDB.open(...) as db:` closes and flushes on
  exit, including when the body raises.
- **Closed means closed.** Reads and writes after `close()` raise `RuntimeError`.
- **Keys and iteration.** `keys()`, `__iter__`, `__contains__`, `__len__`,
  `items()`, and `__getitem__` are available on the package facade.
- **Point and batch reads.** `get` returns a `(vector, payload)` tuple and
  raises `KeyError` on a miss; `get_many` returns `GetItem` objects in input
  order and reports misses as `found=False`. See [READS.md](/mycelium/reads).
- **Partial updates.** `update` replaces the vector or payload, or shallow-merges
  a payload object. See [UPDATES.md](/mycelium/updates).
- **Prefix deletion.** `delete_prefix` and `clear` remove a key range through
  one batch-delete WAL frame. See [PREFIX_DELETE.md](/mycelium/prefix-delete).
- **Conditional writes.** `compare_and_set`, `delete_if`, and `delete_many`
  add compare-and-set, conditional delete, and one-frame batch delete. See
  [CONDITIONAL_WRITES.md](/mycelium/conditional-writes).
- **Atomic mixed batches.** `write_batch` applies ordered puts and deletes
  through one `batch` WAL frame. See [BATCHES.md](/mycelium/batches).
- **Filtered counts and deletion.** `count(where=...)` and
  `delete_where(where)` reuse the payload planner; deletion is one
  `delete_many` frame. See [FILTERS.md](/mycelium/filters).
- **Filtered payload updates.** `update_where(where, payload=...)` or
  `merge_payload=...` updates matching payloads and preserves vectors. See
  [UPDATES.md](/mycelium/updates).
- **Explicit compaction.** `compact()` flushes pending WAL frames into the
  snapshot and reports the WAL bytes consumed. See [CLI.md](/mycelium/cli).
- **Explicit refit.** `refit(vectors=None)` refits the compact codec,
  re-encodes every code, increments `fit_generation`, and saves atomically.
  `fit_policy="warn"` (default), `"refit"`, `"error"`, or `"ignore"` decides
  what happens when an incoming write would be clipped; `"refit"` runs before
  encoding so the new vectors are never lost. `stats()` and `verify()` report
  `fit_generation`, `fit_sha256`, `fit_basis`, `saturation`, and
  `reconstruction`. See [LANES.md](/mycelium/lanes#fit-lifecycle-t95).
- **Node-created snapshots.** The Node CLI `init` creates a new `MYCS3` file,
  optionally seeded from a batch, and Python can import it. See
  [../integrations/vant/README.md](https://github.com/dhaupin/mycelium/blob/main/integrations/vant/README.md).
- **Durability.** Writes append to the `MYCW2` WAL with a CRC-32 on every frame
  and the configured fsync policy; a failed append is truncated back to its
  previous length before the error returns, so an unacknowledged frame cannot
  replay later. Flush uses a temporary snapshot and atomic replace; portable
  export is checksummed. Legacy `MYCW1` logs remain readable and are rewritten
  as `MYCW2` on the next append. A pre-`MYCW2` binary does not read the new
  magic, so flush before downgrading.
- **Backup and restore.** `backup(destination)` flushes first, copies the
  snapshot atomically, and returns `path`, `bytes`, `count`, `dim`, and
  `sha256`. `MyceliumDB.restore(backup, target, overwrite=False)` validates the
  backup before touching `target`, refuses a source with a non-empty WAL,
  refuses an existing target unless `overwrite=True`, removes the target's
  stale WAL, and returns a writable handle.
- **Portable import.** `MyceliumDB.import_portable(source, target,
  overwrite=False)` creates a writable database from a `MYCS1`/`MYCS2`/`MYCS3`/
  `MYCS4` snapshot, preserving keys, payloads, codes, and decoded vectors. Bad
  checksums and bad delta journals fail closed before the target changes.
- **Keyspace scan.** `scan(prefix=None, where=None, limit=100, after=None,
  before=None, reverse=False, include_vectors=False, start=None, end=None)`
  returns a `ScanPage` with key-ordered items, an exclusive cursor, and
  `has_more`. See [SCAN.md](/mycelium/scan).
- **Payload filters.** `search(..., where=...)` filters payloads before returning
  the top `k`; equality, membership, and ordered predicates use a payload index,
  while non-indexable operands fall back to a scan. `build_payload_index()`
  persists the posting state in the next snapshot; a later open loads it, and
  writes update the loaded postings in place. `plan_filter(where)`,
  `payload_index_stats()`, and
  `stats()["payload_index"]` expose the plan and size. `search_with_budget()`
  returns the matches plus a `SearchExplain` record for candidates, bytes,
  latency, recall target, and fallback. `search_with_budget(calibration=...)`
  accepts a `mycelium-search-perf@1` receipt or `SearchCalibration` and reports
  the selected fixed plan's measured recall. See [FILTERS.md](/mycelium/filters)
  and [BUDGET.md](/mycelium/budget).
- **Lane scope.** `stats()["lane_visibility"]` reports `public` or `private`.
  A private lane reads, writes, backs up, and restores locally, but
  `export_portable()` requires `release_lane=True`. Visibility is publication
  control, not encryption. It is fixed when the database is created: reopening
  with a different `lane_visibility` raises `ValueError` instead of silently
  re-scoping or rewriting the snapshot, so a release only ever happens through
  an explicit `release_lane=True` export.
- **Reproducible export.** `export_portable(sort_keys=True, timestamps=False)`
  orders records by key and omits `created`, so two stores with the same keys,
  payloads and codes export byte-identically. `export_portable(format="mycs4")`
  writes the section-directory container for ranged reads; the default is
  `mycs3`. See [FORMAT.md](/mycelium/format).
- **Delta conflicts.** A portable handle reports `stats()["delta"]` with
  `records`, `deletes`, `duplicates` and `duplicate_records`; replay is
  last-write-wins. `verify()["snapshot"]` repeats the counts. See
  [GIT_DELTA.md](/mycelium/git-delta).
- **Verify.** `verify()` checks count, dimension, key uniqueness, readable
  vectors and payloads, compact code widths, and the backing snapshot or
  portable checksum. Corrupt, truncated, and wrong-dimension backing data
  raise `ValueError`; a closed handle raises `RuntimeError`. A torn WAL tail
  repaired during this open makes `ok` false and `degraded` true until
  `acknowledge_repair()`; see [WAL repair reporting](#wal-repair-reporting).
- **Recovery.** The WAL is replayed on open; a deleted key is not resurrected.
  A truncated or corrupt tail is truncated at the last good frame so later
  appends stay on a frame boundary. The repair is reported, not silent.

## WAL repair reporting

A crash can leave a partial frame at the end of the WAL. On a writable open the
reader stops at the last complete frame, truncates the unreadable tail, and
records what it dropped:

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

`repaired` holds `truncated_bytes` (bytes removed, `0` if the media refused the
truncate), `dropped_frames` (complete frames after the damaged one that were
removed), and `keys` (keys named by those frames). A `MYCW2` checksum failure
also adds `reason: "checksum"`. A damaged frame that was never complete is not
counted as a dropped frame but its bytes are included in `truncated_bytes`.

A read-only open does not truncate. It reports the same damage with
`truncated_bytes: 0` and `deferred: true`, so `verify()["ok"]` is false and a
reader cannot silently accept a damaged tail. Reopening a writable handle later
truncates the tail, records the repair with the removed bytes, and stays
degraded until `acknowledge_repair()`; the next open after that starts clean.
Acknowledge the repair only after deciding the lost frames are acceptable; the
truncation itself is never undone, so a bad tail cannot block later appends.

## Not guaranteed yet

- Multi-writer concurrency or automatic failover across a replica cluster.
- Cross-process transactions or rollback of a committed batch.
- Offset pagination on the core scan API (HTTP record pages use keyset
  cursors; `/rest/v1` has offset). Live `scan()` is not isolated; use
  `scan_view()` for a consistent multi-page view.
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
  when its WAL is empty; otherwise the call raises `RuntimeError` because the
  on-disk snapshot is stale. The copy is written to a temporary file, fsynced,
  and atomically replaced.
- `restore` loads and validates the backup before replacing `target`. It
  raises `FileNotFoundError` for a missing backup, `RuntimeError` when the
  source has a non-empty `<backup>.wal` (a live database, not a backup),
  `ValueError` for a corrupt, truncated, wrong-dimension, or portable backup,
  `FileExistsError` for an existing target without `overwrite=True`, and
  `DatabaseLockedError` when another writer holds the target.
- `import_portable` reads the base snapshot and applies its `MYCD3` delta
  through the existing portable reader. A checksum, truncation, or delta error
  raises `ValueError` before the target is created. The imported store keeps
  the snapshot's codec, code width, keys, payloads, and codes, then opens as a
  normal writable database with a WAL.
- `verify` is read-only and works on writable, readonly, and portable handles.
  It reports `ok`, `degraded`, `count`, `dim`, `index`, `compact`, `codec`,
  `portable`, per-area flags, `wal_pending`, a `wal` block with `repaired` and
  `acknowledged`, and a `snapshot` block with `bytes`, `sha256`, `count`, and
  `dim`. Unflushed compact stores report `codes_ok: null` until the first flush
  fits a codec. A WAL repaired during this open sets `degraded: true` and
  `ok: false` until `acknowledge_repair()`.

The restored and imported files are ordinary Mycelium snapshots: reopen them
with `MyceliumDB.open`, back them up again, or export them as portable.

## T46 / T50 checks

Tests cover the context manager, iteration/items, reopen after close, second
writer rejection, lock release, and closed-state errors. T50 adds shared
read-only readers, writer/reader exclusion, and read-only mutation rejection.
The current scope is one local writer plus local shared readers; distributed
semantics are not claimed.

## T55 checks

`tests/test_db_lifecycle.py` covers backup/restore round trips, point-in-time
backup, existing-target refusal, overwrite, stale-WAL removal, corrupt and
truncated backups, portable import from Python and Node-written `MYCS3`
snapshots (including a valid delta journal and the `packed-d4` lane), bad
checksum and bad delta rejection, verify on writable/readonly/portable handles,
wrong-dimension detection, readonly restrictions, a locked target, and a
subprocess crash after import that replays the WAL on reopen.

The end-to-end receipt is `labs/data/db_vslice_report.json`, regenerated by
`python -m experiments.db_vslice`. It crosses create, batch write, get, search,
delete, export, import, backup, restore, Python CLI, and Node CLI on a 128x64D
collection, and fails if any check or expected count drifts.
