# Incremental replication

`mycelium/replication.py` copies the difference between two open databases. It
is a one-way sync: the source is read-only and the target receives writes. It
does not use a network, vector clock, or conflict resolver.

Use it to refresh a local replica, seed a second database, or move a snapshot
forward without rewriting the whole file.

## Compare first

```python
from mycelium import compare

diff = compare(source, target)
print(diff.to_dict())
# {"to_write": 2, "to_delete": 1, "same": 98,
#  "source_count": 100, "target_count": 99}
```

A record is unchanged only when both its vector and payload match exactly.
`to_write` contains `(key, vector, payload)` tuples; `to_delete` contains
target-only keys.

## Replicate

```python
from mycelium import replicate

result = replicate(source, target, batch_size=500)
# {"to_write": 2, "to_delete": 1, "same": 98,
#  "source_count": 100, "target_count": 99,
#  "applied_writes": 2, "applied_deletes": 1, "batches": 1,
#  "dry_run": False}
```

Puts and deletes are applied through `write_batch`, so each batch is one WAL
frame. The second run is a no-op when the target already matches.

- `delete_missing=True` (default) removes target-only keys.
- `delete_missing=False` keeps extra target keys and only applies source
  changes.
- `dry_run=True` computes the diff and writes nothing.
- `batch_size` must be positive.

The source and target must have the same dimension and different paths. The
target must be writable.

## CLI

```bash
mycelium replicate ./source.npz ./target.npz --dry-run
mycelium replicate ./source.npz ./target.npz --batch-size 1000
mycelium replicate ./source.npz ./new-target.npz --dim 64
```

`--keep-extra` disables deletes. `--dim` is required when the target file does
not exist yet. JSON output includes the same counts as the Python result.

## Limits

- One-way only. There is no bidirectional merge, conflict resolution, or
  tombstones retained for deleted keys.
- There is no remote transport. Both databases must be local files.
- There is no consistent cut across concurrent writers. Quiesce the source and
  target before replicating, or accept a best-effort snapshot of each.
- The whole key space is compared in memory. This is intended for local
  snapshots, not a million-key production replica.
- Replication is idempotent for identical inputs but does not preserve vector
  codes byte for byte; the target re-encodes through its configured lane.

## Tests

```bash
python -m pytest -q tests/test_replication.py
```

The tests cover compare counts, writes, deletes, idempotence, `keep_extra`,
dry runs, dimension mismatch, and the CLI.
