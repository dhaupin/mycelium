# Rust `/srv` runtime

The Rust peer of `srv/julia/` and the Python sidecar. It serves the
`/health`, `/call`, and `/stop` routes from [`srv/CONTRACT.md`](../CONTRACT.md)
with a closed registry of typed functions.

The reason it is Rust: the core is `mycelium-core`, so this sidecar reads a
`MYCS3` snapshot and decodes its E8/D4 codes **in process** -- no Python, no
Node, no FFI. `search` is exact squared-L2 over the decoded vectors.

## Run

    cd srv/rust
    MYCELIUM_SRV_TOKEN=secret MYCELIUM_SRV_DATA=/data cargo run --release

Environment:

- `MYCELIUM_SRV_HOST` (default `127.0.0.1`)
- `MYCELIUM_SRV_PORT` (default `8767`; Julia uses `8766`)
- `MYCELIUM_SRV_TOKEN` (when set, required on every route, `X-Mycelium-Token`
  or `Authorization: Bearer`)
- `MYCELIUM_SRV_DATA` (snapshot root; default `.`)

## Routes

| Route | Method | Answer |
|---|---|---|
| `/health` | GET | `{ok, service, srv_contract, functions}` |
| `/call` | POST | `{function, args}` -> `{ok, function, result}`; `400 {ok:false, code:"EFI_BAD_ARGUMENT"}` |
| `/stop` | POST | `{ok:true}` then exits |

## Functions

| Name | Purpose |
|---|---|
| `echo` | Return the arguments unchanged. |
| `l2_topk` | Stable top-k squared L2 matches for `{query, rows, k}`. |
| `snapshot_stats` | `{codec, count, dim, codes_bytes, checksum}` for a `MYCS3` file under the data root. |
| `search` | Exact squared-L2 top-k over the decoded vectors of a `MYCS3` file under the data root; optional `where` payload equality filter. |
| `search_batch` | The same top-k for `{name, queries, k}`, decoding the snapshot once; optional `where`. |

`l2_topk` matches the Python and Julia golden vector:

    {"function":"l2_topk","args":{"query":[0,0],"rows":[[1,0],[0,2]],"k":2}}
    -> {"indices":[0,1],"distances":[1.0,4.0]}

`search` reads a portable snapshot and decodes it with `mycelium-core`:

    {"function":"search","args":{"name":"corpus.mycs3","query":[0,0,0,0,0,0,0,0],"k":5}}
    -> {"indices":[...],"distances":[...]}

A name is relative to `MYCELIUM_SRV_DATA`; absolute paths, `.`, and `..` are
refused, and the resolved path must stay under the root.

The sidecar caches each decoded snapshot by path, length, and mtime (up to
eight), so a second `search` on the same file pays the HTTP + top-k cost, not
the decode. `search_batch` decodes once for the whole batch.

## Shared fixture

`srv/rust/tests/fixtures/corpus.mycs3` and `expected.json` are the `/srv`
contract every runtime reads: the same file, the same queries, the same
top-k. `make_fixture.py` regenerates them deterministically (seed 20261221).
`tests/test_srv_fixture.py` asserts the Python reader agrees, and
`committed_fixture_matches_expected` asserts the Rust sidecar does.

## Test

    cd srv/rust && cargo test

11 tests: the golden `l2_topk`, `echo`, reserved/unknown names, the manifest,
`snapshot_stats` + `search` + `search_batch` + the `where` payload filter over
real `MYCS3` fixtures, the committed `tests/fixtures/corpus.mycs3` matching
`expected.json`, path-traversal refusals, and one HTTP round-trip with token
auth.
