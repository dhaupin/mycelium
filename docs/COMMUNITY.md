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
python -m experiments.community_store
python -m experiments.build_web   # refresh web/public/data
npm run build                      # render web/dist
```

The generator writes:

- `labs/data/community/community.mycs` - the public `MYCS3` snapshot;
- `labs/data/community/community.manifest.json` - the pointer with the snapshot
  SHA-256, byte count, record count, source hashes, and status;
- `labs/data/community/community_receipt.json` - the round-trip, checksum,
  tamper, and stale-pointer receipt.

`experiments.build_web` copies those three files to
`web/public/data/community/`; `npm run build` renders `/community` from
`web/src/pages/Community.jsx`.

## Records

Every record uses the envelope `mycelium-community-record@1`:

| Field | Meaning |
| --- | --- |
| `schema` | `mycelium-community-record@1` |
| `type` | `store`, `role`, `observer`, `proposal`, `ballot`, `roster`, `vote`, `signoff`, `tally`, `quorum`, `authority`, `evidence`, `submission`, or `receipt` |
| `id` | stable id within the type |
| `status` | current state |
| `source` | repository path the record came from |
| `generated` | source date |
| `synthetic` | true only for the labeled T41 simulation |
| `data` | the source object |

The MyceliumDB key is `<type>/<id>`. The store is 8-dimensional and compact; the
records are payload-first and use zero vectors so the slice stays small while
still exercising the codec, snapshot, WAL, and portable reader.

The first snapshot contains 25 records from the T52 vote packet, the lane worker
submission, and the evidence gate. The roster and vote records are empty on
purpose. No names, aliases, or generated voters are added. The T41 panel is
stored as synthetic evidence with no authority.

## Fail-closed path

The browser reader (`web/public/js/community-reader.mjs`) checks, in order:

1. the pointer schema and the snapshot SHA-256, byte count, and record count;
2. the `MYCS3` magic and internal SHA-256 checksum;
3. the snapshot format and version;
4. `lane_visibility == "public"`;
5. the key and payload counts;
6. every record envelope and its `type` and `id`.

A stale pointer, tampered byte, unknown schema, non-public lane, or malformed
record fails closed. The page shows no records. The generator also runs a byte
flip and a stale-pointer check and writes both results into the receipt.

## T42 and T52

C1 removes the storage objection to opening real community collection. T42 real
votes and T52 roster collection can now use this store. They are not open yet:
the roster is still empty and no ballots exist. Opening them remains a separate
decision and must keep the conflict-of-interest, quorum, tally, and sign-off
rules in `labs/data/lane_vote_packet.json`.
