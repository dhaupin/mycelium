---
permalink: replication
layout: default
title: "Incremental replication"
description: "mycelium/replication.py copies the difference between two open databases."
---

# Incremental replication

`mycelium/replication.py` copies the difference between two open databases. It
is a one-way sync: the source is read-only and the target receives writes. It
does not use a vector clock or conflict resolver. The target may be a local
`MyceliumDB` or an `HttpReplicationTarget` backed by the JSON HTTP API.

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

## Replicate to an HTTP API

`HttpReplicationTarget` reads the target records once with `vectors=1`, compares
them in memory, and applies batches through
`POST /v1/collections/{name}/transaction`. Each batch is one atomic
`write_batch` frame on the server.

```python
from mycelium import HttpReplicationTarget, replicate

target = HttpReplicationTarget(
    "http://127.0.0.1:8080",
    collection="documents",
    token="write-scoped-token",
)
result = replicate(source, target, batch_size=500)
```

The token needs the `write` or `admin` scope. A `read` token is rejected with
HTTP 403 and the client raises `ReplicationError`.

### Resume after a failure

Operations are applied in key order. If a batch fails, the error carries the
last committed key:

```python
from mycelium import ReplicationError

try:
    replicate(source, target, batch_size=500)
except ReplicationError as error:
    replicate(source, target, batch_size=500, start_after=error.resume_after)
```

`start_after` is an exclusive key cursor. The result includes `next_after` so a
caller can persist the cursor. A resumed run skips the final count check because
keys before the cursor may intentionally be absent.

### Optimistic guards

`expected_count` and `expected_fit_sha256` abort before writing when the target
changed since the caller read its stats. They raise `ReplicationConflict`. After
a full, non-resumed run with `delete_missing=True`, `replicate` also verifies
that the target count matches the source count and reports a concurrent writer
instead of claiming success.

## CLI

```bash
mycelium replicate ./source.npz ./target.npz --dry-run
mycelium replicate ./source.npz ./target.npz --batch-size 1000
mycelium replicate ./source.npz ./new-target.npz --dim 64
mycelium replicate ./source.npz \
  --target-url http://127.0.0.1:8080 \
  --target-token-file ./target.token \
  --after key-0042
```

`--keep-extra` disables deletes. `--dim` is required when the local target file
does not exist yet. `--target-url` selects the HTTP target; the token comes from
`--target-token-file` or the `--target-token-env` variable (default
`MYCELIUM_REPLICATION_TOKEN`). `--after` resumes from an exclusive key cursor.
`--expect-count` and `--expect-fit-sha256` apply the optimistic guards before
writing. JSON output includes the same counts as the Python result plus
`next_after`.

## Limits

- One-way only. There is no bidirectional merge, conflict resolution, or
  tombstones retained for deleted keys.
- The source must be a local database. The target may be local or HTTP; there is
  no remote source reader in this pass.
- The HTTP target reads the whole key space into memory once. It is not a
  streaming replica for millions of keys.
- There is no consistent cut across concurrent writers. Quiesce the source and
  target before replicating, or accept a best-effort snapshot of each. The
  guards check the target before writing, and a full non-resumed run with
  `delete_missing=True` checks the final count; neither closes the window for a
  write that lands between the last batch and the final check.
- Replication is idempotent for identical inputs but does not preserve vector
  codes byte for byte; the target re-encodes through its configured lane.
- The HTTP path needs a `write`/`admin` token and does not add TLS. Put it behind
  a trusted proxy.
- HTTP responses are capped at 64 MiB. A larger success or error body fails with
  `ReplicationError` instead of being read into memory.

## Tests

```bash
python -m pytest -q tests/test_replication.py tests/test_replication_http.py
```

The tests cover compare counts, writes, deletes, idempotence, `keep_extra`,
dry runs, dimension mismatch, the CLI, HTTP round-trip, scoped-token rejection,
resume cursors, interruption recovery, and the count/fit guards.
