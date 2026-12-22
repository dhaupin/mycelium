# T318-SQL-45K78: serve SQL and HTTP from a portable snapshot

## The gap

A sidecar consumer holds a portable `MYCS3`/`MYCS4` artifact, not a writable
store. `MyceliumDB.open_portable()` reads one in place and the engine already
answers from it — `scanned: "codes"`, payloads decoded, the payload index built
from the manifest. But neither serving door could open a portable path:

- `mycelium serve-http` called `MyceliumDB.open()`, which rejects a portable
  file (`is a portable snapshot; use 'mycelium verify' or 'mycelium import'`);
- `python -m mycelium_ext.connectors.sql` did the same.

The only way to serve SQL from a snapshot was `import` it into a writable copy,
which a read-only consumer should not need.

## The change

- `serve-http --portable PATH` opens with `open_portable`, so the door is
  read-only by construction (`db.readonly` is true, writes answer `42501`), and
  `/health` gains `"portable": true` beside `"readonly"`.
- `--workers` and `--warm-index` are refused with `--portable` and a reason: the
  replica cluster needs a writable snapshot, and a portable index is rebuilt on
  open so there is nothing to save. Both exit 2 before a socket opens.
- `python -m mycelium_ext.connectors.sql --portable` opens the same way and
  implies `--read-only`, so the pgwire and MySQL doors reject writes with
  `25006`.
- The startup line and the `--json` result report the portable source.

No storage or format code changed. This is a door, not a second engine.

## What it proves

`tests/test_sql_portable.py` (11):

- a portable handle reads codes (`scanned == "codes"`, `readonly`, `portable`);
- the four index-backed SQL paths and a filtered count answer from the snapshot
  exactly as the row path does with the shortcuts disabled;
- a write is refused (`25006`) through the engine;
- `build_engine(..., portable=True)` serves a portable path;
- `HttpApiServer` over a portable handle reports `portable`/`readonly` in
  `/health`, answers `/v1/query`, and refuses a write with `42501`;
- the CLI refuses `--workers` and `--warm-index` with `--portable`, and a real
  `serve-http --portable` process answers `/health` and `/v1/query` on a
  temporary port.

Full suite: 3,191 passed, 55 skipped.

## Why it matters for the first consumer

`T316-SYN-P0QY8` added the Rust `/srv` runtime, which reads a `MYCS3` snapshot
and searches it in process. The PRD's open scenario is a Postgres-dialect door
backed by the same snapshot. This task makes the Python and HTTP side of that
door real today: point `serve-http --portable` (or the pgwire runner) at the
same artifact the Rust runtime reads, and both serve the same rows. A Rust
runtime can adopt the same flag name and semantics without a new contract.
