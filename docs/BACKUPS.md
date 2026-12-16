---
permalink: backups
layout: default
title: "Backup snapshots"
description: "BackupStore keeps checksummed, named snapshots of a flushed Mycelium database."
---

# Backup snapshots

`BackupStore` keeps checksummed, named snapshots of a flushed Mycelium
database. It is separate from branches: there is no parent, `HEAD`, checkout, or
merge. Use it for retention, pre-upgrade copies, and restore drills.

The existing `mycelium backup PATH OUTPUT` command copies one snapshot to a
single file. `backup-snapshot` creates a managed entry in a backup directory.

## Python

```python
from mycelium import MyceliumDB

with MyceliumDB.open("notes.npz", dim=64) as db:
    db.put_many(keys, vectors, payloads)
    store = db.backup_store()
    manifest = store.create("before-upgrade", message="pre-0.3")
    print(manifest["sha256"])

    restored = store.restore("before-upgrade", "notes-restored.npz")
    restored.close()

    print(store.verify("before-upgrade"))
    print(store.prune(keep=5))
```

A backup directory is:

```text
notes.npz.backups/
  backups/
    before-upgrade/
      backup.json
      snapshot.myc
```

`backup.json` records the source path, creation time, snapshot SHA-256, byte
size, count, dimension, lane, and message.

## CLI

```bash
mycelium backup-snapshot ./notes.npz --name before-upgrade --message "pre-0.3"
mycelium backups ./notes.npz
mycelium backup-show ./notes.npz before-upgrade
mycelium backup-verify ./notes.npz before-upgrade
mycelium backup-restore ./notes.npz before-upgrade ./notes-restored.npz
mycelium backup-delete ./notes.npz before-upgrade
mycelium backup-prune ./notes.npz --keep 5
```

`--root DIR` replaces the default `<db>.backups` root; entries still live under
`DIR/backups/<name>/`. `backup-restore` refuses an existing target unless
`--overwrite` is set. It removes the target's
old WAL so stale writes cannot replay over the restored snapshot.

## Integrity

- `create` flushes a writable database before reading the snapshot.
- A read-only handle with pending WAL records is refused rather than backed up
  stale.
- The manifest and snapshot are written in a temporary directory and renamed
  into place.
- `list`, `get`, and `verify` recompute the snapshot SHA-256. A tampered or
  truncated backup fails closed.
- Restore validates the backup before touching the target.

## Limits

- Backups are local directories; there is no object-store upload or scheduler.
- There is no encryption, compression beyond the snapshot codec, or retention
  policy beyond `prune`.
- A backup is a point-in-time copy only after `flush()`; concurrent writers are
  not coordinated.
- Backup names are user-visible and restricted to `[A-Za-z0-9][A-Za-z0-9._-]*`.
- A symlinked backup directory or snapshot is rejected; entries must be regular
  files under the backup root.

## Tests

```bash
python -m pytest -q tests/test_backup.py
```

The tests cover create, list, verify, restore, prune, tamper detection, invalid
names, and the CLI.
