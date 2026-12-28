---
permalink: community
layout: default
title: "Community store (C1)"
description: "The community layer uses MyceliumDB as its source of truth and exports a read-only MYCS3 snapshot for the static page."
---

# Community store (C1)

The community layer uses MyceliumDB as its source of truth. It does not use a
second database, a writable edge, or a hand-edited JSON file. The public site
reads one generated, read-only `MYCS3` snapshot at
[mycelium.creadev.org/community](https://mycelium.creadev.org/community), linked
from the site navigation. The packet is the source; the page reads the
snapshot, so a recorded packet change is not public until
`python -m experiments.community_store` rebuilds the snapshot.

## Build

```bash
python -m experiments.community_store   # labs/data + web/public/data
npm run build                           # render web/dist
```

The generator writes:

- `labs/data/community/community.mycs` - the public `MYCS3` snapshot;
- `labs/data/community/community.manifest.json` - the pointer with the snapshot
  SHA-256, byte count, record count, source hashes, and status;
- `labs/data/community/community_receipt.json` - the round-trip, checksum,
  tamper, and stale-pointer receipt.

`experiments.community_store` writes the same three files to
`web/public/data/community/`; `npm run build` renders `/community` from
`web/src/pages/Community.jsx`.

## Roster, ballot, and vote flow

`/community` shows the stored state and the next step. Roster collection is
open: the page shows four seat cards and a nomination form whose five
confirmations are first-person statements. A completed form opens a public
GitHub nomination issue; an issue is not a record. A maintainer checks the
handle, role, seat, and conflict-of-interest declaration, then records the
seat with `roster-add`; all four seats must be filled by real people before
`lane_vote_collect open` fixes the roster and opens ballots.

While ballots are open, confirmed voters submit the on-page ballot form, which
opens a prefilled GitHub issue with the exact ballot object. A maintainer
records it with `ballot-add`; only a recorded packet ballot counts. `tally`
closes the ballot and publishes counts, quorum, and result; it stays advisory
until maintainer and release sign-off plus `community-decide`, and a release
updates the default. The full seat, COI, quorum, and tally rules are in
[VOTES.md](/mycelium/votes). The page has no backend and makes no automatic
upload; forms only build GitHub issue links after local validation.

## Publish a recorded change

`lane_vote_collect` writes only `labs/data/lane_vote_packet.json`. Rebuild the
public snapshot after any recorded change:

```bash
python -m experiments.lane_vote_packet --validate
python -m experiments.community_store
python -m pytest -q tests/test_lane_vote_packet.py tests/test_lane_vote_collect.py tests/test_community_store.py tests/test_community_web.py
npm run build
```

Commit the packet with the three regenerated files in `labs/data/community/`
and their copies in `web/public/data/community/` in one change;
`tests/test_community_store.py` pins the snapshot to the current sources.

## Codec and lane proposals

Codec ideas use the contributor path in [Find and submit a codec or
lane](/mycelium/codec-proposals), not the vote packet. A lane result or codec
proposal can arrive at any time. A proposal is not a lane, and an issue is not
a recorded decision. The roster and ballot on this page exist only for a
promotion decision on a candidate lane. No codec proposal, roster seat, or vote
is invented.

## Records

Every record uses the envelope `mycelium-community-record@1`:

| Field | Meaning |
| --- | --- |
| `schema` | `mycelium-community-record@1` |
| `type` | `store`, `role`, `observer`, `proposal`, `ballot`, `roster`, `vote`, `conflict_of_interest`, `decision`, `signoff`, `tally`, `quorum`, `authority`, `evidence`, `submission`, or `receipt` |
| `id` | stable id within the type |
| `status` | current state |
| `source` | repository path the record came from |
| `generated` | source date |
| `synthetic` | true only for the labeled T41 simulation |
| `data` | the source object |

The MyceliumDB key is `<type>/<id>`. The store is 8-dimensional and compact; the
records are payload-first and use zero vectors so the slice stays small while
still exercising the codec, snapshot, WAL, and portable reader.

The committed snapshot contains 26 records from the T52 decision packet, the
lane worker submission, the evidence gate, and the Node conformance receipt.
Roster collection is open with
0 of 4 seats confirmed, so the snapshot has no roster or vote records yet. No
names, aliases, or generated voters are added. The T41 panel is stored as
synthetic evidence with no authority. The `decision` record carries the
maintainer decision and its basis.

## Fail-closed path

The browser reader (`web/public/js/community-reader.mjs`) checks:

1. the pointer schema and a positive `snapshot_bytes`;
2. the `MYCS3` magic, the snapshot SHA-256, and the byte count against the
   pointer;
3. the internal `MYCS3` length fields and SHA-256 checksum;
4. the snapshot format and version;
5. a valid `lane_visibility` (`public` or `private`);
6. the key and payload counts and the pointer record count;
7. every record envelope and its `type` and `id`.

A stale pointer (hash, byte size, or record count), tampered byte, unknown
schema, invalid `lane_visibility`, or malformed record fails closed. The page
shows no records. The page also shows an inconsistent stage, such as a
published tally while ballots are open, as not current instead of guessing.
The generator validates the vote packet (structure, roster recusal, votes,
tally counts against the recorded votes, and sign-off shape) before it builds
records, so an inconsistent packet fails closed there too. The generator
rejects a non-public snapshot before publishing; the committed snapshot is
public. The generator also runs a byte flip and a stale-pointer check and
writes both results into the receipt.

## T42 and T52

C1 removes the storage objection to opening real community collection. T42/T52
keeps the single-maintainer decision of 2026-12-16: the default stays 6+5 and
`binding` is true for that decision, not for a community vote. Roster
collection reopened on 2026-12-22 with 0 of 4 seats confirmed through the
[nomination template](https://github.com/dhaupin/mycelium/issues/new?template=lane_vote_nomination.md)
and `/community`; ballots stay closed until four distinct real people fill the
four seats. A future vote keeps the rules in `labs/data/lane_vote_packet.json`.
