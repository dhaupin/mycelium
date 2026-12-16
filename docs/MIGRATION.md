---
permalink: migration
layout: default
title: "Lane migration note"
description: "The lane migration note: a plan for moving collections between codecs without silently rewriting the default."
---

# Lane migration note

This is a plan, not an executed default change. The default remains
`e8.v1.d64.b8.q6.r5` (6+5). The T225 maintainer decision keeps it; no community
ballot was opened, and this migration is not authorized.

## Rule

Existing collections are **not rewritten**. A snapshot keeps its existing lane
metadata, including `lane_visibility`, and remains readable by the old reader. A
private lane stays private across backup, restore, and local import; a portable
export still requires an explicit release. A collection changes lane only when
its owner explicitly creates a new collection with the new lane, or runs the
documented re-encode procedure below.

## New collection

Create a new database with the candidate lane; do not point an existing path at
new codec settings.

```python
from mycelium import MyceliumDB

with MyceliumDB.open(
    "new-collection.npz",
    dim=64,
    compact=True,
    compact_bits=7,   # candidate 7+5
    residual_bits=5,
) as db:
    db.put_many(keys, vectors, payloads)
    db.export_portable("new-collection.mycs")
```

Keeping the old path and the new path separate is the safest migration. Update
the application's collection pointer only after verification.

## Opt-in re-encode

1. Stop writers; the exclusive writer lock is the fence.
2. Back up the snapshot, WAL, lock sidecar, and portable export.
3. Open the old collection read-only in a maintenance process, or copy it first.
4. Export `MYCS3` and record its SHA-256.
5. Create a new collection with `compact_bits=7`, `residual_bits=5`.
6. Replay all keys, vectors, and payloads in a stable order.
7. Verify count, keys, payloads, checksum, and top-k against the old collection.
8. Export the new collection and verify it with the Python and Node readers.
9. Switch the application pointer atomically; keep the old collection until the
   rollback window closes.

Do not edit a snapshot's codec metadata in place. Do not assume top-1 equality
proves a successful migration; compare the decoded vectors and checksum too.

## Rollback

Point the application back to the original path. The old collection was never
rewritten, so rollback is a pointer change, not a reverse migration.

## Evidence

- T39: 20 Newsgroups LSA, 2,000 fit / 300 holdout.
- T42b: digits 64D, 1,197 fit / 600 holdout, seeds 7/11/23; 168/168 lane
  evaluations passed, 24 Pareto lanes. 7+5 gained +0.60 recall points for
  +8 B/code (-76.5% MSE). This is a larger held-out second corpus, not text.
- T42a: Node reads the 7+5 bytes with matching checksum, codec, and top-1.
- The maintainer recorded a keep decision on 2026-12-16 (T225). Real role votes
  and a community tally remain open; the keep decision does not change the
  default and needs no release.

## Not authorized

This note does not change the default, migrate an existing collection, or
authorize a binding vote. See [PROMOTION.md](/mycelium/promotion) for the gate.
