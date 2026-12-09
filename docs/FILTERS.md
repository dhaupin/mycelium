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

## Search semantics

Filtered search asks the store for all current candidates, filters their
payloads, and returns the nearest `k`. Flat search is exact. Approximate indexes
still use their own candidate order, so filtered approximate search is only as
exact as the underlying index. There is no filter pushdown or secondary index
yet.

`where=None` is the existing unfiltered search path.

## Node read-only CLI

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
candidates before the global top-k. The Node module uses strict equality and
only compares numbers with numbers or strings with strings.
