# PRD: the Rust `/srv` runtime, and what the core needs to support it

Status: proposal with a working spike (`srv/rust/`). Task key: `T316-SYN-P0QY8`.

## Why

`/srv` already has a Python reference and a Julia spike. The core
(`crates/mycelium-core`) is Rust, and its `format` surface already reads a
portable `MYCS3` snapshot and decodes every codec (`D4`, `E8`, `E8HP`, `E8E8`).
A Rust runtime therefore does something the other two cannot do without an
FFI hop: it reads the portable bytes and searches them in process.

The spike in `srv/rust/` proves it: `snapshot_stats` and `search` open a
`MYCS3` file, decode each code with `Snapshot::codec()` /
`Snapshot::codec_codes()` / `Codec::decode`, and answer exact squared-L2
top-k. `l2_topk` matches the Python and Julia golden vector exactly
(`[0,0]`, `[[1,0],[0,2]]`, `k=2` -> `indices [0,1]`, `distances [1.0,4.0]`).

## What the spike ships

- `srv/rust/` (standalone Cargo project; `[workspace]` so it stays optional):
  - `src/lib.rs`: `SRV_CONTRACT_VERSION`, `manifest()`, `call_function`,
    `echo`, `l2_topk`, `snapshot_stats`, `search`, and the HTTP router.
  - `src/main.rs`: env-driven server (`MYCELIUM_SRV_HOST/PORT/TOKEN/DATA`).
  - `tests/contract.rs`: 8 tests, including a real `MYCS3` fixture built from
    `labs/data/codec_golden/packed_residual_e8_hp.json`.
  - A decoded-snapshot cache keyed by path, length, and mtime (up to eight),
    so repeated `search` calls skip the decode.
- Functions: `echo`, `l2_topk` (parity), `snapshot_stats`, `search`, and
  `search_batch` (snapshot-backed; the batch decodes the snapshot once). Reserved names (`eval`, `exec`, `system`, `run`,
  `include`, `require`) are rejected; unknown names are rejected.
- Safety: token on every route when configured, 1 MiB request cap, 200k-row
  search cap, `k <= 10_000`, and snapshot names confined to the data root.

## What the core needs to support (the ask)

1. **Treat the `format` surface as public.** `read_snapshot`, `Snapshot`,
   `Snapshot::codec`, `Snapshot::codec_codes`, `Codec::encode`/`decode`, and
   `write_snapshot` are what the sidecar builds on. They are public today;
   mark them as a supported surface (docs + a semver note) so a sidecar is not
   pinned to private internals.
2. **Add a committed `MYCS3` fixture.** The golden codec cases are JSON; a
   two-vector `MYCS3` file under `labs/data/` (or `tests/fixtures/`) would let
   Python, Julia, and Rust assert the SAME `search` result, not just the same
   `l2_topk` arithmetic.
3. **Optional convenience accessors.** `Snapshot::count()` and
   `Snapshot::dim()` would remove the `codes.len() / code_nbytes()` and
   `codec.dim()` dance from every runtime. Nice, not required.
4. **Register the runtime in the docs.** Add a Rust section to
   `srv/CONTRACT.md` and `docs/SRV.md`, beside Python and Julia.
5. **Add the CI gate.** A `srv-rust` job (`cargo fmt --check`,
   `cargo clippy --all-targets -- -D warnings`, `cargo test`) so the third
   runtime cannot drift. It is a separate job because `/srv` is optional and
   must not become a base dependency.
6. **Decide where the extra functions live.** Recommendation: keep
   `snapshot_stats` and `search` runtime-local. `check_extensions.py` validates
   the Python registry; the Rust manifest is validated by its own test against
   the `srv.schema.json` shape. If the project wants one shared manifest, the
   schema already accepts arbitrary `functions` entries.

## First consumer benchmark (synmergia)

Synmergia's `srv/mycelium/` builds a 20k x 64 `MYCS3` snapshot, starts this
sidecar, and compares it to an in-process numpy search over the same decoded
rows. With the cache: `search` p50 3.74 ms (267 q/s), `search_batch` 339 q/s,
numpy 4.16 ms (236 q/s). Rust-vs-Python top-k parity holds on every query.

## Extension scenarios (hypothetical)

- `encode_vector` / `decode_vector`: codec parity from any runtime.
- `merge_snapshots`: concatenate codes and manifests under one checksum.
- `search` with payload filters: the manifest already carries `payloads`.
- A Postgres-dialect door backed by the same snapshot search: the pgwire
  connector stays the socket owner; the sidecar answers typed calls.
- The three-project loop: synmergia (game) <-> mycelium (vector store) <->
  mycelium-engine (Steve's engine), each through the same `/srv` contract, so
  the same typed functions serve all three without a shared language.

## Gate

`cd srv/rust && cargo fmt --check && cargo clippy --all-targets -- -D warnings
&& cargo test` (8/8 today), plus the shared golden `l2_topk` vector that
Python and Julia already pin.
