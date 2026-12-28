---
permalink: updates
layout: default
title: "Partial updates"
description: "MyceliumDB.update changes part of a record without requiring a full read-modify-write in the caller."
---

# Partial updates

`MyceliumDB.update` changes part of a record without requiring a full
read-modify-write in the caller.

```python
db.update("doc-1", vector=new_vector)
db.update("doc-1", payload={"state": "ready"})
db.update("doc-1", merge_payload={"state": "ready", "attempts": 2})
```

- `vector` replaces the stored vector.
- `payload` replaces the payload.
- `merge_payload` shallow-merges an object into the current payload. Nested
  objects are replaced, not recursively merged; `None` values are stored as
  null.
- At least one of `vector`, `payload`, or `merge_payload` is required.
  `payload` and `merge_payload` are mutually exclusive.
- A missing key returns `False`. With `create=True`, a vector is required; the
  initial payload is the given `payload`, `merge_payload` merged into `{}`, or
  `null` when neither is given.
- Merging into a non-object payload raises `TypeError`.
- The check and write run under the database writer lock. The write is a normal
  `put` WAL record, so replay and reopen see the final record.

`update` is not a compare-and-set. Use `compare_and_set` when the write must
depend on the previous state.

## Bulk payload updates

`update_where` applies the same payload replacement or shallow merge to every
record that matches a payload filter.

```python
db.update_where({"kind": "drop"}, merge_payload={"seen": True})
db.update_where({"score": {"$gte": 4}}, payload={"kind": "top"})
```

It updates payloads only; vectors are preserved. All matching keys are written
through one `batch` WAL frame, so the bulk change is atomic with respect to
replay. `where=None` is rejected. A missing `payload` and `merge_payload`, both
at once, or a non-object merge is an error. No matches writes no frame.

The Node CLI applies the same filter, validates the same options, and saves one
snapshot. It replaces payloads in place, so keys and vectors keep their order.

```bash
python -m mycelium update-where demo.npz --where '{"kind":"drop"}' \
  --merge-payload '{"seen":true}' --json
python -m mycelium update-range demo.npz --start doc-0010 --end doc-0020 \
  --merge-payload '{"seen":true}' --json
node integrations/vant/bin/mycelium-db.js update-where demo.mycs \
  --where '{"kind":"drop"}' --merge-payload '{"seen":true}' --json
node integrations/vant/bin/mycelium-db.js update-range demo.mycs \
  --start doc-0010 --end doc-0020 --merge-payload '{"seen":true}' --json
```

`update_where` is not a compare-and-set. It reads matching records under the
writer lock and then commits the batch.

## Key-range payload updates

`update_range` applies the same payload replacement or shallow merge to keys in
`[start, end)`; either bound may be omitted.

```python
db.update_range("doc-0010", "doc-0020", merge_payload={"seen": True})
db.update_range("doc-0010", payload={"state": "ready"})
db.update_range(None, "doc-0010", payload={"state": "ready"})
```

Vectors are preserved. Matching keys are written through one `batch` WAL frame.
Both bounds omitted is an error; use `update_where` or `clear` instead. The
same payload/merge validation as `update_where` applies, including rejecting a
merge into a non-object payload. No matches writes no frame.

## CLI

```bash
python -m mycelium update demo.npz --key doc-1 --vector '[0.1, 0.2, 0.3, 0.4]'
python -m mycelium update demo.npz --key doc-1 \
  --merge-payload '{"state":"ready","attempts":2}' --json
python -m mycelium update demo.npz --key doc-2 --vector '[0.4, 0.3, 0.2, 0.1]' \
  --merge-payload '{"state":"new"}' --create --json
```

A missing key without `--create` is a successful command with
`updated: false`. Invalid combinations, a bad merge object, or a create without
`--vector` exit `2`.

## Node

```bash
node integrations/vant/bin/mycelium-db.js update demo.mycs --key doc-1 \
  --merge-payload '{"state":"ready"}' --json
node integrations/vant/bin/mycelium-db.js update demo.mycs --key doc-2 \
  --vector '[0.4,0.3,0.2,0.1]' --create --json
```

Node follows the same merge, create, and miss rules and rewrites the full
`MYCS3` snapshot for a single-file store that uses any of the six registered
codecs.
