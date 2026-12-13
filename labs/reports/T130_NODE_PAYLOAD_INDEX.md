# T130 Node payload index

The Node CLI previously ranked every record and applied the payload predicate
after ranking. T130 adds a read-only `PayloadIndex` in
`integrations/vant/lib/payload-index.js` and uses its candidate set in
`search`, `scan`, `count`, `update-where`, and `delete-where`.

## Candidate planner

The module mirrors the Python planner:

- literal equality, `$eq`, `$ne`, `$in`, `$nin`, `$exists`;
- `$gt`, `$gte`, `$lt`, `$lte` for numbers or strings;
- top-level `$and` and `$or`.

Canonical values are type-tagged and recursively sort object keys, matching
the Node predicate's strict JSON equality. Ordered entries are sorted by
`(value, key)` and use binary search. Unsupported operands return `null`, so
the caller keeps the full-scan path. The compiled predicate still runs before
a result is returned; the index only narrows candidates.

`MyceliumSnapshot.search(vector, topK, indices)` accepts an optional row
subset. The CLI maps candidate keys to snapshot positions and ranks only those
rows. Sharded search applies the same filter per shard before the global merge.
Scan and count filter their item stream with the same candidate set.

## Verification

- `tests/payload_index_node.test.mjs` compares candidate sets against the
  compiled predicate for equality, membership, ordered, existence, nested, and
  combinator cases.
- Existing single and sharded filter tests still pass; `--where` continues to
  filter before top-k.
- Full Node suite: 246 tests passing.

## Limits

- The index is rebuilt for each CLI invocation; it is not persisted.
- Writable commands build the index before mutating; later writes are not
  incrementally indexed because the command exits after the snapshot save.
- Node and Python do not share the binary state format; they share the filter
  semantics and candidate contract.
