---
permalink: upgrading
layout: default
title: "Upgrading"
description: "Format compatibility, safe data ownership, and migration notes for newer Mycelium releases."
---

# Upgrading

Mycelium keeps on-disk formats stable across releases. This guide covers the
behavior changes to check when moving an existing project to a newer release.

## Compatibility promise

- Existing `MYCS3`, `MYCS4`, `MYCD3`, and `MYCW2` files stay readable.
- The default compact lane stays `packed-residual-e8` 6+5 unless a release note
  says a promotion passed the lane gates. A lane change never happens silently
  for an existing collection.
- Existing collection APIs and CLI command names stay valid. New capabilities
  are additive unless a release note names a breaking change.
- `import mycelium` stays free of `mycelium_ext`, research code, and optional
  extras.

## Additive opt-in high-recall codecs

After the 0.4 release, two opt-in codecs were added without changing any
existing format or the default lane:

- `packed-residual-e8-hp` stores an E8 base code plus a packed scalar residual
  at 2-16 bits per coordinate.
- `packed-residual-e8-e8` stores an E8 base code plus a packed E8 lattice
  residual at 2-16 bits per coordinate, with about 10% lower MSE at one extra
  byte per 64D vector.

Use `compact_codec=...` and `residual_bits=...` in Python, or `--codec ...` and
`--residual-bits ...` in the CLI. Python CLI defaults these two codecs to 10
residual bits; Python API callers should pass `residual_bits` explicitly. Node
reads and writes both codecs and round-trips `MYCS3`/`MYCS4` with Python; the
Rust core, PyO3 native extension, and WASM exports read and write both ids.
Existing snapshots do not need migration, and the default lane remains
`packed-residual-e8` 6+5.

The two codecs are opt-in `LaneSpec` kernels with canonical ids:

- `e8-hp.v1.d64.b8.q6.r10` for `packed-residual-e8-hp` at 64D, 6 base bits,
  10 residual bits;
- `e8-e8.v1.d64.b8.q6.r10` for `packed-residual-e8-e8` at the same width.

`LaneSpec`, `lane_block()`, `MYCS3`/`MYCS4` manifest receipts, sharded portable
manifests, and the lane edge validator/parser accept both kernels. Residual
bits are 2-16 for these kernels; existing `d4` and `e8` ids and hashes are
unchanged. Do not move a production lane until the promotion gates and
rollback path are satisfied.

The deterministic algorithm arena (`experiments/algo_arena.py`, schema
`schemas/algo_submission.schema.json`) is data-only tooling for comparing
proposals. It does not execute submitted code and does not change defaults.

## What changed in the latest overhaul

1. **Records are owned copies.** Vectors are copied when stored, and payloads
   are copied when stored and when returned from reads, scans, searches, and
   transactions. Code that mutated arrays or payloads returned by an earlier
   release must call an update method instead. This prevents silent corruption
   of stored data and payload indexes.
2. **Restore is crash-safe.** `restore()` writes a recovery marker beside the
   target snapshot. If a process dies during restore, the next writable open
   completes or rolls back the operation. Read-only opens still never repair a
   torn WAL.
3. **Strict JSON equality.** Filters, replication, and branch diff/merge treat
   JSON booleans and numbers as distinct (`true` is not `1`). Payloads must
   use string object keys and finite numbers.
4. **Sharded filters and scans.** Filtered `search`, `search_batch`, `count`,
   and `scan` now work on key-sharded and vector-sharded handles. `ShardedDB.count`
   accepts `start`/`end` bounds in addition to prefix and cursor bounds.
5. **Collection factory.** `open_collection(path)` detects local, portable,
   key-sharded, and vector-sharded handles. Pass `readonly=True` for local
   read-only opens. Existing constructors keep working.
6. **Node codec and container parity.** Node reads and writes `packed-d4`,
   `packed-e8`, `packed-residual-e8`, and `scalar-int8`. A `MYCS4` file loaded
   in Node saves as a valid `MYCS3` manifest by default. `MYCS4` range reads
   remain read-only.
7. **Sidecar contract.** The sidecar adds the read-role `/search-batch` route.
   Existing `/search`, `/put`, `/get`, `/scan`, `/count`, and maintenance
   routes keep their shapes. Update a pinned route table if your client copies
   one from the README.
8. **HTTP collection isolation.** `/v1/collections/{name}/...` routes use that
   collection's key namespace. The default `documents` collection no longer
   exposes rows from prefixed SQLite tables.
9. **Read-only media.** Shared readers can open on a read-only directory
   without creating a lock sidecar. Writable opens still require the exclusive
   lock.

## Migration checklist

- Replace mutations of returned payloads/vectors with `update`, `put`, or
  `write_batch`.
- If a client compares payloads with Python `==`, use JSON semantics when
  booleans and numbers can collide.
- Re-run your recovery drill if you restore snapshots while a writer is active.
- Update pinned sidecar route tables and regenerate any client metadata that
  lists read-role routes.
- Run the tests that cover your storage formats before replacing a production
  snapshot directory.

## Format policy

Do not rewrite snapshot bytes in place. To move a collection to another lane,
use a succession plan: export, verify recall and bytes on a holdout, fit the
new codec, validate checkpoints, and keep a rollback path. See
[storage succession](/mycelium/succession) and [lanes](/mycelium/lanes).
