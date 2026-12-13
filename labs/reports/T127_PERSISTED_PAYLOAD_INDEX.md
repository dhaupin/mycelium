# T127 persisted payload index

The payload index was in-memory only. A reopen, WAL replay, or process restart
forced the next filtered query to rebuild it from every payload. This slice
stores the posting state in the snapshot and reloads it on open.

## API

- `MyceliumDB.build_payload_index()` builds the index and flushes it when the
  database is writable.
- `python -m mycelium build-payload-index PATH` does the same from the CLI.
- `MyceliumDB.payload_index_stats()` reports the in-memory index.
- `MyceliumDB.stats()["payload_index"]` exposes the same block.
- A filtered `search` or `plan_filter` still builds lazily when no index was
  loaded.

## Snapshot state

The snapshot gains an optional `payload_index` string array:

```json
{
  "schema": "mycelium-payload-index@1",
  "fields": {
    "bucket": [
      {"value": ["number", 1], "keys": ["a", "c"]}
    ]
  },
  "payload_sha256": "..."
}
```

The state stores canonical `(field, value) -> keys` postings. Existence and
ordered views are rebuilt from the postings on load. Canonical values use the
same JSON equality as the filter compiler, so `1` and `1.0` share a posting and
`True` stays separate.

`payload_sha256` is a SHA-256 of the ordered keys and payloads in the snapshot.
A stale or tampered index state is ignored; the next filtered query rebuilds
from the payloads instead of trusting a mismatched index.

## Lifecycle

- Writes, deletes, and WAL replay update a loaded index in place (T128).
- A flush with no built index omits the state, so a later open starts lazy.
- A flush with a built index writes the current state and digest.
- Loading a valid state makes `payload_index_stats()["built"]` true before the
  first query.
- The index is derived data. A malformed state falls back to lazy rebuild rather
  than failing the database open.

## Tests

`tests/test_payload_index.py` covers:

- state round-trip for scalar, nested-list, object, boolean, and `None` values;
- ordered and negative predicates after a restore;
- persistence across a writable close and read-only reopen;
- WAL replay updating a loaded state;
- a payload change with an unchanged index state being ignored;
- the existing planner superset and search tests.

`tests/test_cli.py` covers `build-payload-index`, a later CLI search, and
`stats()["payload_index"]`.

## Limits

- The state was JSON inside the compressed `.npz` snapshot at T127; T129
  replaces it with a binary state that is 83.62% smaller on the 10k receipt.
- The index was Python-only at T127; T130 adds a Node index for read and write
  filters.
- The digest detects a stale index, not a deliberate attacker who rewrites both
  the payloads and the index state.

## Incremental maintenance

T128 removes the whole-index invalidation from the first slice. A loaded index
now applies `add`, `replace`, and `remove` for each write, including WAL replay;
see `labs/reports/T128_INCREMENTAL_PAYLOAD_INDEX.md`.
