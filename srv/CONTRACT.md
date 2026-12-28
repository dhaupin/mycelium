# `/srv` contract

`/srv` is the optional out-of-process sidecar layer from
`labs/PRD_CONNECTORS.md`. It is a process boundary, not a second database.

The extension guide is [docs/SRV.md](../docs/SRV.md). The function manifest is
validated by [schemas/srv.schema.json](../schemas/srv.schema.json) and
`python scripts/check_extensions.py`.

## Rules

- Bind to loopback by default.
- Require a token before reading a request body when a token is configured.
- Cap request bodies and result sizes.
- Expose a closed set of typed functions. Never evaluate source text.
- Keep `/health` readable without a token unless the implementation requires
  one; when a token is configured, the Julia spike requires it on every route.
- Report `srv_contract` and the function manifest in `/health`.
- Use stable error codes and JSON bodies.
- A sidecar failure must not corrupt the store or the caller.

## Routes

| Route | Method | Purpose |
| --- | --- | --- |
| `/health` | GET | liveness, contract version, function manifest |
| `/call` | POST | `{ "function": "name", "args": {...} }` |
| `/stop` | POST | graceful shutdown; admin token |

## Python

The existing Vant sidecar in `integrations/vant/srv/mycelium-sidecar/` is the
reference implementation. It now exposes `/call`, `srv_contract`, and the EFI
manifest alongside its store routes. The Vant connector adds
`callAsync(functionName, args)`.

## Julia

`srv/julia/` is the optional second runtime spike. It implements `/health`,
`/call`, and `/stop` with the same `echo` and `l2_topk` typed functions and the
same golden vector as Python. Julia is not a base dependency and is not in CI.

## Rust

`srv/rust/` is the Rust runtime. It implements `/health`, `/call`, and `/stop`
with `echo`, `l2_topk`, `snapshot_stats`, `search`, and `search_batch`.
`search` reads a `MYCS3` snapshot under `MYCELIUM_SRV_DATA` and decodes its
codes with `mycelium-core`, so the portable format is searchable without Python
or Node. Rust is not a base dependency; the optional `rust-srv` CI job runs its
format, clippy, and tests.

## Filter language

A `where` argument is the shared payload filter language from
`mycelium/filters.py`: field equality, `$eq`, `$ne`, `$in`, `$nin`, `$gt`,
`$gte`, `$lt`, `$lte`, `$exists`, and top-level `$and`/`$or`. A missing field
never matches a field operator, a boolean is never a number, and an unknown or
malformed operator matches nothing, so a bad request narrows instead of
widening. Runtimes must agree. The committed `tests/fixtures/corpus.mycs3`
plus the nine predicates in `tests/test_srv_fixture_sql.py` are the oracle, and
`srv/rust/tests/filter.rs` pins the same nine on the Rust side
(T325-SRV-TDDJ0).

## EFI

EFI means typed external functions served by a sidecar. The registry is closed:
a name is either registered or rejected. `eval`, `exec`, `system`, `run`,
`include`, and `require` are reserved and never callable. `SrvRegistry.call()`
validates arguments against `input_schema` before the handler and the result
against `output_schema` after it. See `srv/efi/README.md`.
