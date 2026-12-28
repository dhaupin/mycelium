---
permalink: filters
layout: default
title: "Payload filters"
description: "MyceliumDB.search(..., where=...) ranks only records whose payload matches a small JSON predicate."
---

# Payload filters

`MyceliumDB.search(..., where=...)` ranks only records whose payload matches a
small JSON predicate. This is a local payload filter, not SQL and not full-text
search.

```python
hits = db.search(
    query,
    k=5,
    where={"bucket": 2, "score": {"$gte": 0.5}},
)
```

The same object is accepted by the Python CLI:

```bash
python -m mycelium search demo.npz \
  --vector '[0.1, 0.2, ...]' \
  --where '{"bucket": 2, "score": {"$gte": 0.5}}' \
  -k 5 --json
```

## Predicate forms

A field value can be a literal, which means equality, or an operator object:

| Operator | Meaning |
| --- | --- |
| `$eq` | equal |
| `$ne` | not equal |
| `$in` | member of a list |
| `$nin` | not a member of a list |
| `$gt`, `$gte`, `$lt`, `$lte` | ordered comparison |
| `$exists` | field presence, with a boolean value |

Multiple operators on one field are combined with AND. Multiple fields are also
combined with AND. Top-level `$and` and `$or` take lists of predicate objects.

```json
{"$or": [{"bucket": 1}, {"source": {"$in": ["a", "b"]}}]}
```

A missing field does not match any field operator except `$exists: false`.
Non-object payloads do not match field operators. Equality is JSON-aware:
booleans, numbers, and strings are distinct kinds, while integer and floating
point numbers compare numerically. Ordered comparisons require two numbers or
two strings. Invalid operators, malformed operator values, and non-object
predicates raise `ValueError` before ranking.

## Counts and deletion

`count(where=None, *, prefix=None, after=None, before=None, start=None,
end=None)` returns the number of matching records. With a filter it uses the
payload index when possible. Exact index plans return matches directly;
conservative plans apply the full predicate to the candidate set.

`prefix`, `after`, `before`, `start`, and `end` restrict the keyspace. `after`
is exclusive lower, `before` is exclusive upper, `start` is inclusive lower,
`end` is exclusive upper, and `prefix` is a string prefix. Bounds compose with
`where` using AND.

```python
assert db.count({"kind": "drop"}) == 2
assert db.count(prefix="doc-", after="doc-0010", before="doc-0020") == 9
assert db.delete_where({"kind": "drop"}) == 2
```

`delete_where(where)` removes every matching key in key order through one
`delete_many` WAL frame. A missing filter is rejected; use `clear()` to delete
everything. No matches writes no frame. The Node CLI supports `count` for single
snapshots and portable shard directories; `delete_where` writes one `MYCS3`
snapshot.

`update_where(where, payload=...)` or `update_where(where,
merge_payload=...)` changes payloads on matching records while preserving their
vectors. The Python path commits one `batch` WAL frame; Node replaces payloads
in place and saves one snapshot. See [UPDATES.md](/mycelium/updates).

## Search semantics

Filtered search returns the nearest `k` records whose payload matches the
predicate. With no index plan, the store scans every payload and keeps only
matching keys before ranking. Python ranks matching keys with exact vectors,
even when the configured search index is approximate. The `source="codes"`
path still ranks decoded codes and applies the predicate afterwards.

`where=None` is the existing unfiltered search path.

## Payload index

A local payload index accelerates scalar filters. It is built lazily from the
current records and kept in memory. `build_payload_index()` persists the
postings in the snapshot, and a later open loads them before the first filtered
query.

The index can produce candidates for literal equality, `$eq`, `$in`, `$exists`,
`$ne`, `$nin`, ordered comparisons on numbers or strings, and `$and`/`$or`
trees whose branches use those forms. Ordered values are kept in sorted
per-field lists. When an operand is not indexable, or a combinator is empty,
the planner falls back to a scan. When a predicate mixes supported and
unsupported conditions, the index supplies a conservative superset and the
full predicate is applied before the final top-k.

The planner is visible through `MyceliumDB.plan_filter` and the CLI
`--explain` flag:

```python
db.plan_filter({"bucket": 2})
# {"mode": "index", "indexed": True, "candidate_count": 3}

db.plan_filter({"score": {"$gte": 0.5}})
# {"mode": "index", "indexed": True, "candidate_count": 64}

db.plan_filter({"score": {"$gte": True}})
# {"mode": "scan", "indexed": False, "candidate_count": 128}
```

```bash
python -m mycelium search demo.npz --vector '[0.1, 0.2, ...]' \
  --where '{"bucket": 2}' --explain --json
```

For the Python `MyceliumDB` path, exact index plans return matching keys
without rechecking every payload; conservative plans filter the candidate set
with the full predicate first, and only matching keys are ranked. This keeps
the exact top-k when a conservative plan returns extra candidates and avoids
ranking candidates that cannot match. Both indexed and scan filters rank
matching keys with exact vectors, so filtered search is exact even when the
database's normal search index is approximate. Ordered candidates use
the same JSON ordering as the predicate: numbers compare with numbers and
strings with strings. Python updates a loaded index in place on writes. The
Node CLI uses the snapshot's stored payload index when present and otherwise
builds an in-memory index from the snapshot payloads for `search`, `scan`,
`count`, `update-where`, and `delete-where`. Node never writes a payload
index.

`MyceliumDB.payload_index_stats()` reports the built index size:

```python
{"built": True, "keys": 128, "fields": 3, "values": 12, "postings": 384}
```

The index can be built explicitly with `MyceliumDB.build_payload_index()` or
`python -m mycelium build-payload-index PATH`. The next flush stores the
posting state in the snapshot, and a later open loads it before serving the
first filtered query. `stats()["payload_index"]` reports the loaded or built
index. Puts, deletes, and WAL replay update a loaded index in place; if no
index is loaded, writes do not build one and the next filtered query does. A
flush with a built index stores the current postings, and a flush without one
omits them. A payload digest in the snapshot causes a stale index to be
ignored rather than trusted.

The state uses a versioned binary columnar layout (`MYPI`), key indexes rather
than repeated key strings, and canonical value encoding. The T129 receipt
measures 101,465 bytes versus 619,379 bytes for the equivalent JSON state on
10,000 records, an 83.62% reduction before snapshot compression. Legacy JSON
states remain readable. The state is still a conservative posting list, not a
second copy of the payloads; it grows with distinct `(field, value)` pairs and
postings, so it is best for selective fields.

## Node CLI

The same predicate is available without Python:

```bash
node integrations/vant/bin/mycelium-db.js search single.mycs \
  --vector '[0.1, 0.2, ...]' --k 5 \
  --where '{"bucket": 2, "score": {"$gte": 0.5}}' --json

node integrations/vant/bin/mycelium-db.js search shards/ \
  --vector '[0.1, 0.2, ...]' --k 5 \
  --where '{"bucket": 2}' --json
```

A directory target uses the portable shard manifest and scans every shard's
candidates before the global top-k. The Node module uses the snapshot's stored
payload index when present and otherwise builds a read-only payload index from
the snapshot payloads. It uses the candidate set before the compiled predicate;
it uses strict equality and only compares numbers with numbers or strings with
strings. It does not write a payload index, so a built index is rebuilt for
each CLI invocation.
