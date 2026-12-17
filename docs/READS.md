---
permalink: reads
layout: default
title: "Point and batch reads"
description: "get(key) returns a plain (vector, payload) tuple and raises KeyError when the key is missing."
---

# Point and batch reads

## Single-key get

`get(key)` returns a plain `(vector, payload)` tuple and raises `KeyError` when
the key is missing. It does not return a `GetItem`.

```python
vector, payload = db.get("doc-1")
```

Use `get_many([key])` when a miss should be returned as data instead of an
exception.

## Batch get_many

`get_many` reads several keys with one call while preserving the caller's
order. Its return shape is deliberately different from `get`: it returns
`GetItem` objects so a missing key can be represented without raising.

```python
items = db.get_many(["doc-2", "missing", "doc-1", "doc-2"])
for item in items:
    if item.found:
        print(item.key, item.vector, item.payload)
```

Each result is a `GetItem` with `key`, `vector`, `payload`, and `found`.
Missing keys are returned with `found=False`, `vector=None`, and
`payload=None`; they do not raise. Duplicate keys are repeated in the result.
A present key with a null payload has `found=True` and `payload=None`.

Vectors are copies owned by the caller. Input must be an iterable of strings;
a bare string, bytes, or a non-string key raises `TypeError`. `get_many([])`
returns an empty list. Batch reads work on read-only handles.

## CLI

```bash
python -m mycelium get-many demo.npz --keys '["doc-1","missing","doc-2"]'
python -m mycelium get-many demo.npz --keys '["doc-1","missing"]' --json
```

The JSON result has `requested`, `found`, and a `results` array in input order.
Each result has `key`, `found`, `vector`, and `payload`; missing entries use
null vector and payload.

## Node

```bash
node integrations/vant/bin/mycelium-db.js get demo.mycs --key doc-1 --json
node integrations/vant/bin/mycelium-db.js get-many demo.mycs \
  --keys '["doc-1","missing"]' --json
```

Node `get` exits `3` for a missing key. Node `get` and `get-many` read a single
snapshot file; shard directories are rejected for these point reads. Node
`get-many` follows the same order and miss rules as Python.
