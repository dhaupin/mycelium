# T122 - Token-scoped remote MYCS4 access

## Goal

Serve portable `MYCS4` snapshots over HTTP with bounded range reads and
bearer-token scopes, so a deployment can expose a read-only artifact without
opening a database or shipping the whole file to every client.

## What landed

- `mycelium/snapshot_server.py` adds `SnapshotServer`, a read-only
  `ThreadingHTTPServer` for named `MYCS4` files. It answers `HEAD`, `GET`, and a
  single `Range`, and emits `Accept-Ranges`, `ETag`, and `Content-Range`.
- Tokens use the JSON API model: `--token` is one admin token, and
  `--api-key TOKEN:read|write|admin` scopes keys. Every scope may read.
- `snapshot_acl` (`--snapshot-allow TOKEN=NAME[,NAME]`) restricts a non-admin
  token to named snapshots. With any allow rule present, an unlisted non-admin
  token gets `403`; admin bypasses. An open server (no token or key) acts as
  admin, matching `HttpApiServer`.
- `If-Match` returns `412` on a stale ETag. An unsatisfiable range returns
  `416` with `Content-Range: bytes */SIZE`. Unknown or traversal paths return
  `404`.
- `HttpRangeSource` and `RemoteSnapshot.open` accept `token=`. The `remote-info`
  and `remote-record` CLI commands add `--token-file` and `--token-env`
  (default `MYCELIUM_REMOTE_TOKEN`).
- Node `HttpRangeSource`, `RemoteMycs4`, and `VectorShardedRemote` accept
  `token`; an explicit `Authorization` header wins. The shard manifest request
  uses the same token as the shard reads.
- CLI: `python -m mycelium serve-snapshots --snapshot NAME=PATH
  [--snapshot-dir DIR] [--snapshot-allow TOKEN=NAME,...] [--api-key
  TOKEN:scope] [--token ADMIN]`.

## Security model

- Auth is checked before any path lookup or file read; a missing or wrong token
  is `401` with no body work.
- Snapshot names must match `[A-Za-z0-9][A-Za-z0-9._-]*`; the server serves only
  the configured name-to-path map, so a request cannot reach an arbitrary file.
- Responses are read-only. There is no write route.
- CORS exposes `Content-Range`, `ETag`, `Accept-Ranges`, and `Content-Length`,
  and allows `Range` and `If-Match` so a browser range reader works.
- The server is intended for a trusted network or behind a proxy; it is not a
  CDN replacement and does not terminate TLS.

## Tests

- `tests/test_snapshot_server.py` (8 tests): scoped token read, ACL allow/deny,
  admin bypass, `HEAD`, `Range`, `Content-Range`, `416`, `412`, unknown and
  traversal paths, list filtering, configuration validation, and the
  `remote-record` CLI with `--token-env`/`--token-file`.
- `tests/mycelium_range_node.test.mjs` adds a bearer-token test for the Node
  reader and confirms an explicit header wins over `token`.
- Existing `tests/test_remote_snapshot.py` still covers ignored ranges and ETag
  changes against a plain HTTP server.

## Receipt

`python -m experiments.remote_token_receipt --count 2000` builds a 2,000-record
MYCS4 snapshot, serves it through `SnapshotServer` with one admin token, two
read tokens, and an allow list for one of them, then reads one record with the
allowed token. Result in `labs/data/remote_token_receipt.json`:

- 2,022 bytes read of 128,856 (1.57%) in 8 range requests.
- Key, payload, and code match the local record.
- Auth: no token `401`, unlisted read token `403`, admin `200`, scoped reader
  `200`.

The byte count matches the plain `range_read_receipt`, so authentication adds
no extra section reads.

## Reproduce

```bash
python -m pytest -q tests/test_snapshot_server.py tests/test_remote_snapshot.py
node --test tests/mycelium_range_node.test.mjs
python -m experiments.remote_token_receipt --count 2000
```

Manual loop:

```bash
python -m mycelium serve-snapshots --snapshot corpus=build/corpus.mycs4 \
  --api-key reader:read --snapshot-allow reader=corpus --port 8080 &
MYCELIUM_REMOTE_TOKEN=reader \
  python -m mycelium remote-record http://127.0.0.1:8080/v1/snapshots/corpus 0 --json
```

## Limits

- One byte range per request; multi-range responses are refused with `416`.
- No TLS, no token expiry, no per-record ACLs, no write path.
- The ETag is a size/mtime strong tag, not a content digest. A replace that
  preserves both would not be detected; exporters write a new file.
