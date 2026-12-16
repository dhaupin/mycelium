# T57 payload-index edge report

> **Update 2026-12-16:** T59 later adds ordered and negative index
> candidates, and T127-T130 persist, incrementally maintain, and port the
> payload index to Node. The limits below are the T57 snapshot; see
> `docs/FILTERS.md` and those reports.

Date: 2026-12-10

Scope: the Python in-memory payload index and its interaction with
`MyceliumDB.search(where=...)`. At T57, the Node CLI kept its full-scan filter
path; T130 adds a read-only Node index.

## Attack surface

- Candidate planning for literal equality, `$eq`, `$in`, `$exists`, `$and`, and
  `$or`.
- Conservative plans that mix supported and unsupported conditions.
- Top-k interaction when a conservative candidate set contains records that do
  not satisfy the full predicate.
- Puts, deletes, WAL replay, and reopen.
- Empty databases, empty candidate sets, and empty `$and`/`$or`.
- JSON equality for numbers, booleans, strings, lists, and objects.
- Approximate (`e8ivf`) databases.

## Findings

### Fixed: conservative candidate set plus `k` could lose matches

The first integration asked the store for the nearest `k` records inside a
conservative candidate set, then applied the full predicate. A predicate such
as `{"$and": [{"bucket": 1}, {"i": {"$gte": 10}}]}` produced a `bucket`-only
candidate set. The nearest `k` in that set could all fail `i >= 10`, so the
result was shorter than it should be even though later candidates matched.

Fix: rank every candidate in the conservative set, apply the full predicate,
then take the first `k`. This keeps the index reduction without changing the
result contract. Regression coverage is in
`tests/test_payload_index.py::test_index_assisted_search_matches_full_scan`.

### Verified: unsupported operands stay on the scan path

At T57, `$ne`, `$nin`, and ordered comparisons returned `mode: "scan"`. T59
extends the index to those operators for scalar operands; a non-indexable
operand such as `$gte: true` still returns `mode: "scan"`. A top-level `$or`
with an unsupported branch also falls back, while a top-level `$and` may use a
supported sibling as a conservative restriction.

### Superseded by T127/T128: mutation invalidation

At T57, `put`, `put_many`, and `delete` discarded the index.
`payload_index_stats()` returned `{"built": false}` until the next plan or
filtered search. T128 updates a loaded index in place instead; a mutation still
changes the next candidate count.

### Superseded by T127/T128: reopen persistence

At T57, the snapshot format was unchanged and a readonly reopen rebuilt the
index from keys and payloads on first use. T127 adds an optional snapshot state
with a payload digest, and T128 updates that state incrementally. A stale or
malformed state still falls back to a lazy rebuild.

### Verified: JSON equality

`1` and `1.0` share a posting; `true` and `1` do not. Nested lists and objects
use canonical recursive keys. Non-object payloads have no field postings, so
only `$exists: false` can select them.

### Verified: approximate index databases

When the planner returns a candidate set, filtered search ranks exact decoded
vectors over that set. This avoids the approximate index's candidate order for
the supported filter case. The scan fallback still uses the database's normal
approximate search path.

## Remaining limits at T57

- At T57, the index was rebuilt per handle and cost O(records × fields) memory;
  T127/T128 persist it and keep it current on writes.
- Broad equality filters still rank most records.
- At T57, ordered comparisons, `$ne`, and `$nin` had no index; T59 adds scalar
  support.
- At T57, the Node reader had no index and scanned; T130 adds a read-only Node
  index.
- No SQL, no full-text search, no distributed execution.
