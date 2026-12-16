---
permalink: community
layout: default
title: "Community store (C1)"
description: "The community layer uses MyceliumDB as its source of truth and exports a read-only MYCS3 snapshot for the static page."
---

# Community store (C1)

The community layer uses MyceliumDB as its source of truth. It does not use a
second database, a writable edge, or a hand-edited JSON file. The public site
reads one generated, read-only `MYCS3` snapshot.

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

The first snapshot contains 26 records from the T52 decision packet, the lane
worker submission, and the evidence gate. The roster and vote records are empty
on purpose. No names, aliases, or generated voters are added. The T41 panel is
stored as synthetic evidence with no authority. The `decision` record carries
the maintainer decision and its basis.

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
shows no records. The generator rejects a non-public snapshot before publishing;
the committed snapshot is public. The generator also runs a byte flip and a
stale-pointer check and writes both results into the receipt.

## T42 and T52

C1 removes the storage objection to opening real community collection. T42/T52
is now `decided` by a single-maintainer decision: the default stays 6+5, the
roster is empty, and ballots were never opened. `binding` is true for that
maintainer decision, not for a community vote. Issue #119 remains the future
recruitment path if four distinct real people join. A future vote must keep the
conflict-of-interest, quorum, tally, and sign-off rules in
`labs/data/lane_vote_packet.json`.
