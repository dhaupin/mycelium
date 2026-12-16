---
permalink: changefeed
layout: default
title: "Change feed"
description: "The change feed is an opt-in, append-only JSONL log of local writes with rotation, checkpoints, and replay cursors."
---

# Change feed

The change feed is an opt-in, append-only JSONL log of local writes. Open a
database with `change_log=True` to write it to `<db>.changes`, or pass a path to
put it elsewhere. A feed can rotate into checksummed segments and track a
durable checkpoint per consumer.

```python
from mycelium import ChangeFeed, MyceliumDB

feed = ChangeFeed("notes.changes", rotate_bytes=1_000_000)
db = MyceliumDB.open("notes.npz", dim=64, change_log=feed)
db.put("a", vector, {"title": "alpha"})
db.delete("old")

for event in feed.read_new("indexer", limit=100):
    print(event["seq"], event["op"], event["key"])

db.close()
```

Each record is one line:

```json
{"created":"2026-01-01T00:00:00+00:00","key":"a","op":"put","payload":{"title":"alpha"},"seq":1,"vector":[0.1,0.2]}
```

Deletes record `seq`, `created`, `op`, and `key`.

## API

- `append(operations)` writes normalized put/delete events and returns them.
- `read(after=0, limit=100)` returns events with `seq > after`, oldest first.
  The cursor is exclusive, so pass the last `seq` you processed. Reads span
  rotated segments and the active file.
- `tail(limit=100)` returns the newest events.
- `stats()` returns the path, last sequence, active bytes, segment count,
  rotated bytes, and checkpoint count.
- `ChangeFeed(path)` can read a feed without opening the database.

### Rotation

Pass `rotate_bytes` or `rotate_records` to `ChangeFeed` (or set them on
`db.change_feed`). Rotation happens before an append when the active file
already meets the threshold, so a segment can exceed it by at most one batch.

```python
feed = ChangeFeed("notes.changes", rotate_bytes=1_000_000, rotate_records=50_000)
```

Rotated files are named `<feed>.000001`, `<feed>.000002`, and so on. A
`<feed>.manifest.json` records each segment's index, first/last sequence,
record count, byte size, and SHA-256. The manifest and checkpoint files are
written atomically. If a crash lands between the rename and the manifest write,
`read()`/`stats()` and the next rotation recover the unmanifested segment;
`verify()` reports it until recovery. `rebuild_manifest()` rebuilds the
manifest from disk.

### Consumer checkpoints

A checkpoint is a durable per-consumer cursor stored under
`<feed>.checkpoints/<consumer>.json`. Consumer names match
`[A-Za-z0-9._-]+`.

```python
feed.read_new("indexer")          # read after the checkpoint, then advance
feed.read_new("indexer", advance=False)  # read but do not advance
feed.get_checkpoint("indexer")    # {"consumer": ..., "seq": ..., "updated": ...}
feed.set_checkpoint("indexer", 42)
```

`read_new` advances only after a successful read. That gives at-least-once
delivery: a crash before the checkpoint write replays the batch, so process
events idempotently or advance the checkpoint after your own commit.

`follow(consumer, *, interval=1.0, limit=100, max_batches=None,
max_polls=None, advance=True, stop=None)` yields batches until `max_batches`,
`max_polls`, or a `stop()` callable ends it. The CLI exposes a bounded form
with `--max-polls`.

### Verify and prune

```python
feed.verify()
# {"ok": True, "segments": [...], "active": {...},
#  "checkpoints": [...], "last_seq": 120, "errors": []}

feed.prune(keep_segments=3)
# {"removed": ["feed.jsonl.000001"], "kept": ["feed.jsonl.000002", ...]}
```

`verify()` recomputes each segment's SHA-256, checks the manifest counts and
sequence continuity, flags unmanifested segments, and rejects a checkpoint
beyond the last sequence. `prune()` deletes the oldest rotated segments and
keeps the active file. Pruned events are gone; a consumer behind the oldest
remaining segment must reset its checkpoint.

All public write paths record events: `put`, `put_many`, `write_batch`,
`delete`, `delete_many`, and methods that call them (`update`, transactions,
`delete_where`, replication into the target). Reads and searches do not.

## CLI

```bash
MYCELIUM_CHANGE_LOG=1 mycelium put ./notes.npz --key a --vector '[1,0,0]'
mycelium changes ./notes.npz
mycelium changes ./notes.npz --after 42 --limit 50
mycelium changes ./notes.npz --feed /path/to/custom.changes
mycelium changes ./notes.npz --consumer indexer --checkpoint
mycelium changes ./notes.npz --consumer indexer --follow --interval 0.5
mycelium changes ./notes.npz --consumer indexer --follow --max-polls 10
mycelium changes ./notes.npz --verify
mycelium changes ./notes.npz --prune-keep 3
```

`MYCELIUM_CHANGE_LOG=1` enables the default feed for CLI writes. Set it to a
path to use a custom file, or to `0`/`false`/`off` to disable it.

`--checkpoint` reads after the consumer's stored cursor and advances it unless
`--no-save` is set. `--follow` polls until interrupted; use `--max-polls` for a
bounded run and `--interval` to set the delay. `--verify` and `--prune-keep` do
not require a consumer.

## Limits

- One writer per feed. Sequence numbers are read at open and incremented in
  process; two concurrent writers can collide.
- Rotation, segment checksums, retention, and per-consumer checkpoints exist.
  There is no compaction, remote transport, or automatic retention policy; call
  `prune()` yourself.
- Pruning can delete events a slow consumer still needs. Checkpoints do not
  protect segments from `prune()`.
- `read_new` advances the checkpoint after the read, before the caller processes
  the batch. That is at-least-once, not exactly-once. Use `advance=False` and
  checkpoint after your own commit when duplicates are expensive.
- Events contain full vectors and payloads. Do not enable it for large
  write-heavy workloads without a retention plan.
- The feed is not transactional with the WAL. A crash between the write and the
  append can leave the feed behind; replay is best-effort, not exact-once.
- Feed records are for tailing and audit. They are not a replacement for
  backups or replication.

## Tests

```bash
python -m pytest -q tests/test_changefeed.py
```

The tests cover every write path, exclusive cursors, tail, reopen sequencing,
custom paths, opt-in behavior, malformed records, rotation by records and bytes,
orphan recovery, checksum tamper detection, prune, manifest rebuild, consumer
checkpoints, bounded follow, a configured feed instance, and the CLI.
