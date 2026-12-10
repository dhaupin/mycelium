# Database contract

Mycelium is a local vector database, not a benchmark wrapper. The installed
object is `MyceliumDB`; the public surface must behave predictably under normal
database use and failure. The shared byte contract is in
[FORMAT.md](FORMAT.md).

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
- **Read-only means read-only.** A readonly handle supports reads, search,
  `backup` (when its WAL is empty), `verify`, and `export_portable`; `put`,
  `put_many`, `delete`, and `flush` raise `PermissionError`.
- **Context manager.** `with MyceliumDB.open(...) as db:` closes and flushes on
  exit, including when the body raises.
- **Closed means closed.** Reads and writes after `close()` raise `RuntimeError`.
- **Keys and iteration.** `keys()`, `__iter__`, `__contains__`, `__len__`,
  `items()`, and `__getitem__` are available on the package facade.
- **Batch reads.** `get_many` preserves input order and returns misses as
  `found=False`. See [READS.md](READS.md).
- **Partial updates.** `update` replaces the vector or payload, or shallow-merges
  a payload object. See [UPDATES.md](UPDATES.md).
- **Prefix deletion.** `delete_prefix` and `clear` remove a key range through
  one batch-delete WAL frame. See [PREFIX_DELETE.md](PREFIX_DELETE.md).
- **Conditional writes.** `compare_and_set`, `delete_if`, and `delete_many`
  add compare-and-set, conditional delete, and one-frame batch delete. See
  [CONDITIONAL_WRITES.md](CONDITIONAL_WRITES.md).
- **Atomic mixed batches.** `write_batch` applies ordered puts and deletes
  through one `batch` WAL frame. See [BATCHES.md](BATCHES.md).
- **Filtered counts and deletion.** `count(where=...)` and
  `delete_where(where)` reuse the payload planner; deletion is one
  `delete_many` frame. See [FILTERS.md](FILTERS.md).
- **Filtered payload updates.** `update_where(where, payload=...)` or
  `merge_payload=...` updates matching payloads and preserves vectors. See
  [UPDATES.md](UPDATES.md).
- **Explicit compaction.** `compact()` flushes pending WAL frames into the
  snapshot and reports the WAL bytes consumed. See [CLI.md](CLI.md).
- **Node-created snapshots.** The Node CLI `init` creates a new `MYCS3` file,
  optionally seeded from a batch, and Python can import it. See
  [../integrations/vant/README.md](../integrations/vant/README.md).
- **Durability.** Writes append to the WAL with the configured fsync policy;
  flush uses a temporary snapshot and atomic replace; portable export is
  checksummed.
- **Backup and restore.** `backup(destination)` flushes first, copies the
  snapshot atomically, and returns `path`, `bytes`, `count`, `dim`, and
  `sha256`. `MyceliumDB.restore(backup, target, overwrite=False)` validates the
  backup before touching `target`, refuses an existing target unless
  `overwrite=True`, removes the target's stale WAL, and returns a writable
  handle.
- **Portable import.** `MyceliumDB.import_portable(source, target,
  overwrite=False)` creates a writable database from a `MYCS1`/`MYCS2`/`MYCS3`
  snapshot, preserving keys, payloads, codes, and decoded vectors. Bad
  checksums and bad delta journals fail closed before the target changes.
- **Keyspace scan.** `scan(prefix=None, where=None, limit=100, after=None,
  reverse=False, include_vectors=False)` returns a `ScanPage` with key-ordered
  items, an exclusive cursor, and `has_more`. See [SCAN.md](SCAN.md).
- **Payload filters.** `search(..., where=...)` filters payloads before returning
  the top `k`; equality, membership, and ordered predicates use an in-memory
  payload index, while non-indexable operands fall back to a scan.
  `plan_filter(where)` and
  `payload_index_stats()` expose the plan. See [FILTERS.md](FILTERS.md).
- **Verify.** `verify()` checks count, dimension, key uniqueness, readable
  vectors and payloads, compact code widths, and the backing snapshot or
  portable checksum. Corrupt, truncated, and wrong-dimension backing data
  raise `ValueError`; a closed handle raises `RuntimeError`.
- **Recovery.** The WAL is replayed on open; a deleted key is not resurrected.

## Not guaranteed yet

- Multi-writer concurrency or network read replicas.
- Cross-process transactions or rollback of a committed batch.
- A persisted payload index; the index is rebuilt in memory after writes or
  reopen.
- Snapshot-isolated scans or offset pagination.
- Range queries, persistent secondary indexes, or SQL.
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
  raises `FileNotFoundError` for a missing backup, `ValueError` for a corrupt,
  truncated, wrong-dimension, or portable backup, `FileExistsError` for an
  existing target without `overwrite=True`, and `DatabaseLockedError` when
  another writer holds the target.
- `import_portable` reads the base snapshot and applies its `MYCD3` delta
  through the existing portable reader. A checksum, truncation, or delta error
  raises `ValueError` before the target is created. The imported store keeps
  the snapshot's codec, code width, keys, payloads, and codes, then opens as a
  normal writable database with a WAL.
- `verify` is read-only and works on writable, readonly, and portable handles.
  It reports `ok`, `count`, `dim`, `index`, `compact`, `codec`, `portable`,
  per-area flags, `wal_pending`, and a `snapshot` block with `bytes`, `sha256`,
  `count`, and `dim`. Unflushed compact stores report `codes_ok: null` until
  the first flush fits a codec.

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
