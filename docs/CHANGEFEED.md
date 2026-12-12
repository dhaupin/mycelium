# Change feed

The change feed is an opt-in, append-only JSONL log of local writes. Open a
database with `change_log=True` to write it to `<db>.changes`, or pass a path to
put it elsewhere.

```python
from mycelium import MyceliumDB

db = MyceliumDB.open("notes.npz", dim=64, change_log=True)
db.put("a", vector, {"title": "alpha"})
db.delete("old")

for event in db.change_feed.read(after=0, limit=100):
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
  The cursor is exclusive, so pass the last `seq` you processed.
- `tail(limit=100)` returns the newest events.
- `stats()` returns the path, last sequence, and byte size.
- `ChangeFeed(path)` can read a feed without opening the database.

All public write paths record events: `put`, `put_many`, `write_batch`,
`delete`, `delete_many`, and methods that call them (`update`, transactions,
`delete_where`, replication into the target). Reads and searches do not.

## CLI

```bash
MYCELIUM_CHANGE_LOG=1 mycelium put ./notes.npz --key a --vector '[1,0,0]'
mycelium changes ./notes.npz
mycelium changes ./notes.npz --after 42 --limit 50
mycelium changes ./notes.npz --feed /path/to/custom.changes
```

`MYCELIUM_CHANGE_LOG=1` enables the default feed for CLI writes. Set it to a
path to use a custom file, or to `0`/`false`/`off` to disable it.

## Limits

- One writer per feed. Sequence numbers are read at open and incremented in
  process; two concurrent writers can collide.
- No compaction, rotation, retention, checksums, or remote transport. The file
  grows forever unless you manage it.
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
custom paths, opt-in behavior, malformed records, and the CLI.
