# C1 community store receipt

Date: 2026-12-12
Status: shipped
Command:

```bash
python -m experiments.community_store
python -m experiments.build_web
python -m pytest -q tests/test_community_store.py tests/test_community_web.py
node --test tests/community_reader.test.mjs
```

## Result

- 25 records in an 8-dimensional compact MyceliumDB.
- Types: store, role, observer, proposal, ballot, quorum, tally, authority,
  conflict-of-interest, signoff, evidence, submission, and receipt.
- Public `MYCS3`: `labs/data/community/community.mycs`, 5,063 bytes.
- Snapshot SHA-256:
  `0273b15de22124326b45f63c7e7af2b566de2705c908d96e4dee8e221a565cc0`.
- Pointer: `labs/data/community/community.manifest.json`.
- Receipt: `labs/data/community/community_receipt.json`.
- Static page: `/community`, reading the pointer and snapshot through
  `web/dist/js/community-reader.mjs`.

## Checks

- DB verify: keys, vectors, payloads, compact codes, and backing snapshot pass.
- Payload filters: `type=proposal` returns one; prefix `role/` returns four.
- Portable round-trip: key order, payloads, count, visibility, and checksum match.
- Byte flip: rejected.
- Stale pointer hash: rejected.
- Roster and vote records: empty. No synthetic voters or ballots were added.
- T41 simulated panel: stored as synthetic evidence with no authority.

## Tests

- Python: 6 community-store tests and 3 community-web tests.
- Node: 3 community-reader tests.
- Full suite after merging the T80 visibility fixes: 578 Python passed, 9
  skipped; 216 Node passed.

## Boundary

This is a local/embedded store and a read-only public snapshot. There is no
writable edge, no second database, and no arbitrary code. Real roster and vote
collection remains closed until the project explicitly opens it.
