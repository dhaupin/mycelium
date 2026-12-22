# T319-SQL-S2FQQ: the SQL door and the /srv filter agree on the shared fixture

## What was missing

`T318-SYN-R7HTM` committed `srv/rust/tests/fixtures/corpus.mycs3` plus
`expected.json` as the `/srv` contract: the Rust sidecar and the Python reader
assert the same bytes. It also gave the Rust `search`/`search_batch` an optional
`where` payload filter — equality only.

The SQL door was not held to that artifact. Two doors over one snapshot could
drift: the sidecar matching `{"i": {"$gt": 4}}` and the engine answering
`WHERE i > 4` are the same question about the same bytes.

## What this adds

`tests/test_srv_fixture_sql.py` opens the committed fixture with
`open_collection` and pins two things to it:

1. **Filter parity.** Nine predicates — `=`, `<>`, `>`, `>=`, `<`, `<=`, `IN`,
   `AND`, `OR` — are run twice: once as a SQL `WHERE` clause through the engine,
   once as the JSON filter through `mycelium.filters.compile_where`, which is
   the matcher the `/srv` shape is defined by. The selected keys must be equal.
   A Rust sidecar that adopts an operator can use this table as its oracle.
2. **The index paths on the shared bytes.** The unfiltered page, `DISTINCT`,
   the range-start page, and the key tiebreak all answer `v0..v7` correctly from
   the portable artifact, and `/v1/query` over `HttpApiServer(open_collection())`
   returns the same keys as the filter language.

## Why it matters

The first consumer integrates through a Rust sidecar that reads a `MYCS3`
snapshot. `T318-SQL-45K78` made the Python and HTTP doors serve that artifact;
this task proves the doors agree with the filter language the sidecar exposes.
The Rust `where` filter is equality-only today; the nine-case table is the
contract to grow into, and it runs on every Python CI job.

## Evidence

- `tests/test_srv_fixture_sql.py` (12 tests: fixture identity, nine filter
  cases, four index paths, one HTTP case).
- Full suite: 3,204 passed, 55 skipped.
- No engine, storage, or format change. One test module.
