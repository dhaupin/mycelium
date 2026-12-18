---
permalink: conditional-writes
layout: default
title: "Conditional writes and batch delete"
description: "MyceliumDB exposes compare-and-set and conditional delete without adding a separate version column."
---

# Conditional writes and batch delete

`MyceliumDB` exposes compare-and-set and conditional delete without adding a
separate version column. The expected state is the current payload and/or
vector.

## Compare and set

```python
updated = db.compare_and_set(
    "doc-1",
    vector,
    {"state": "ready"},
    expected_payload={"state": "draft"},
)
```

- `compare_and_set(key, vector, payload=None, *, expected_payload=...,
  expected_vector=..., create=False)` returns `True` only when it wrote.
- A missing key is created only with `create=True` and no expected state.
- An existing key requires at least one expected value. Payloads use JSON
  equality (`1` equals `1.0`, booleans are distinct); vectors compare exactly
  against the decoded stored vector.
- A mismatch leaves the record unchanged and returns `False`.
- The check and write run under the database writer lock, so another process
  cannot interleave a write. There is no multi-key transaction.

## Conditional delete

```python
deleted = db.delete_if("doc-1", expected_payload={"state": "ready"})
```

`delete_if` returns `False` when the key is missing, when no expected state is
given, or when the current record differs. On success it deletes and returns
`True`.

## Batch delete

```python
deleted = db.delete_many(["doc-1", "doc-2", "missing"])
```

`delete_many` removes existing keys, ignores missing keys, deduplicates the
input, and returns the number removed. The batch is one WAL frame
(`delete_many`), so replay applies the whole batch or none of it. An empty list
is a no-op and writes no frame. Remaining records keep their insertion order,
and a loaded payload index updates postings in bulk for large batches.

## CLI

```bash
python -m mycelium compare-and-set demo.npz --key doc-1 \
  --vector '[0.1, 0.2, 0.3, 0.4]' --payload '{"state":"ready"}' \
  --expected-payload '{"state":"draft"}' --json

python -m mycelium delete-if demo.npz --key doc-1 \
  --expected-payload '{"state":"ready"}' --json

python -m mycelium delete-many demo.npz --keys '["doc-1","doc-2"]' --json
```

A conditional miss is a successful command with `updated` or `deleted` set to
`false`; it is not an error. Invalid JSON, a missing expected state for
`delete-if`, or a bad key list exits `2`.

## Limits

- Compare-and-set is not a versioned CAS; use a payload field if you need a
  logical revision.
- There is no multi-key conditional transaction. Use one writer process or an
  external lock for cross-key invariants.
- `delete_many` is atomic at the WAL-frame level, not an MVCC snapshot.
- The Node CLI mirrors these checks for a single `MYCS3` snapshot and writes
  with a full save. It does not take the Python file lock; use one writer.
