# C1 community store receipt

Date: 2026-12-12; snapshot regenerated 2026-12-16 for T225
Status: shipped
Command:

```bash
python -m experiments.community_store
python -m experiments.build_web
python -m pytest -q tests/test_community_store.py tests/test_community_web.py
node --test tests/community_reader.test.mjs
```

## Result

- 26 records in an 8-dimensional compact MyceliumDB.
- Types: store, role, observer, proposal, ballot, decision, quorum, tally,
  authority, conflict-of-interest, signoff, evidence, submission, and receipt.
- Public `MYCS3`: `labs/data/community/community.mycs`, 5,859 bytes.
- Snapshot SHA-256:
  `6fe088d087e56053c096ab4c05295d963adc3864d1527afa13a4275dca09ef64`.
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
- Stale pointer byte size and a missing pointer size: rejected.
- Roster and vote records: empty. No synthetic voters or ballots were added.
- T41 simulated panel: stored as synthetic evidence with no authority.

## Tests

- Python: 6 community-store tests and 3 community-web tests.
- Node: 5 community-reader tests, including stale pointer byte size and a
  missing pointer size.
- Original 2026-12-12 suite run after merging the T80 visibility fixes: 578
  Python passed, 9 skipped; 216 Node passed. The count is historical; the
  snapshot-specific tests above are the current pins.

## Boundary

This is a local/embedded store and a read-only public snapshot. There is no
writable edge, no second database, and no arbitrary code. Real roster and vote
collection remains closed until the project explicitly opens it.
