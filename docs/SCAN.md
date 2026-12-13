---
permalink: scan
layout: default
title: "Keyspace scan"
description: "MyceliumDB.scan enumerates records in key order without a vector query."
---

# Keyspace scan

`MyceliumDB.scan` enumerates records in key order without a vector query. It
supports prefix and payload filters, forward or reverse pages, and exclusive
lower and upper key bounds.

```python
page = db.scan(prefix="doc-", where={"bucket": 2}, limit=50)
for item in page.items:
    print(item.key, item.payload)

if page.has_more:
    page = db.scan(prefix="doc-", where={"bucket": 2}, limit=50,
                   after=page.next_after)
```

## Contract

- `scan(prefix=None, where=None, limit=100, after=None, before=None,
  reverse=False, include_vectors=False, start=None, end=None)` returns a
  `ScanPage`.
- `items` is a list of `ScanItem(key, payload, vector)`, sorted by key.
- `after` is exclusive. The next page starts strictly after that key. With
  `reverse=True`, the order is descending and the next page starts strictly
  before the cursor.
- `before` is an exclusive upper bound: only keys `< before` are returned, in
  either direction. Use `after` and `before` together for a `(after, before)`
  range.
- `start` and `end` are an explicit half-open range: `start <= key < end`.
  They are absolute bounds, so they do not change with `reverse`. `after` and
  `before` remain cursor bounds and compose with `start`/`end`.
- `prefix` is a string prefix. `where` is the payload predicate documented in
  [FILTERS.md](/mycelium/filters); supported equality predicates use the payload index
  to narrow the candidate set, then apply the full predicate.
- `limit` must be positive. `next_after` is the last returned key when
  `has_more` is true; otherwise it is `None`.
- `include_vectors=False` leaves `ScanItem.vector` as `None`. `True` returns a
  copy of the decoded vector.

The cursor is a key, not an offset. A key inserted before the cursor is not
seen by later pages; a key inserted after the cursor is seen. Live `scan` is
not a consistent snapshot and is not a transaction.

## Snapshot-isolated scans

Use `scan_view()` when a multi-page scan must not observe later writes:

```python
view = db.scan_view(prefix="doc-", where={"bucket": 2})
page = view.page(limit=50)
while page.has_more:
    page = view.page(limit=50, after=page.next_after)
```

`scan_view(prefix=None, where=None, reverse=False, include_vectors=False)`
captures keys, payloads, and optional vectors at creation. Prefix and predicate
filtering also happen at creation. Later puts, updates, deletes, and WAL replay
do not change the view. `view.keys` lists the selected keys; `view.page(...)`
accepts `limit`, `after`, `before`, `start`, and `end` with the same cursor
rules as `scan`.
Each page returns fresh payload and vector copies, so mutating a result cannot
change the view. The view is in memory, so its cost is proportional to the
selected payloads (and vectors when requested).

## CLI

```bash
python -m mycelium scan demo.npz --limit 50
python -m mycelium scan demo.npz --prefix doc- --where '{"bucket": 2}' --json
python -m mycelium scan demo.npz --limit 50 --after doc-0049
python -m mycelium scan demo.npz --start doc-0050 --end doc-0100
python -m mycelium scan demo.npz --after doc-0049 --before doc-0100
python -m mycelium scan demo.npz --limit 50 --reverse --vectors
```

`--json` returns `has_more`, `next_after`, and `results[{key, payload}]`.
`--vectors` adds `vector` to each result.

## Node

The Node CLI uses the same cursor semantics:

```bash
node integrations/vant/bin/mycelium-db.js scan demo.mycs --prefix doc- --limit 50
node integrations/vant/bin/mycelium-db.js scan shards/ --where '{"bucket": 2}' --json
node integrations/vant/bin/mycelium-db.js scan demo.mycs --start doc-0050 --end doc-0100 --json
node integrations/vant/bin/mycelium-db.js scan demo.mycs --after doc-0049 --before doc-0100 --json
```

For a sharded directory the union is globally key-ordered and duplicate keys
are reported once. Sharded results also carry `shard`.

## Cost

Scan is a full key enumeration plus predicate evaluation. The payload index can
reduce predicate work for supported filters, but it does not make scan
sublinear. `scan_view` also copies the selected records. Use `search` for
nearest-neighbour queries.
