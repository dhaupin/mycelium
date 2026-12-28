---
permalink: remote
layout: default
title: "Remote MYCS4 reads over HTTP and R2"
description: "MYCS4 is designed for bounded reads; the HTTP/R2 source fetches one record's ranges and checks the ETag."
---

# Remote `MYCS4` reads over HTTP and R2

`MYCS4` is designed for bounded reads. Its header names a directory of
independently checksummed sections, so a reader can fetch one record without
downloading the whole snapshot. `mycelium/remote.py` implements that path for a
local HTTP server or an R2 object.

```python
from mycelium.remote import RemoteSnapshot

snapshot = RemoteSnapshot.open(
    "https://bucket.example.com/corpus.mycs4",
    token="...",  # or headers={"Authorization": "Bearer ..."}
)
print(snapshot.count, snapshot.dim, snapshot.manifest["codec"])
key, payload, code = snapshot.record(42)
print(snapshot.stats())
```

`RemoteSnapshot` reads the 64-byte header, the directory, and the manifest once.
Each `record()` then reads two 16-byte record-index entries, the key range, the
payload range, and one code. `stats()` reports the number of requests, total
bytes, and every range. A one-record read should be far smaller than the file.

## Transport rules

- `size()` uses `HEAD` and `Content-Length`. If the server rejects `HEAD`, it
  falls back to `GET` with `Range: bytes=0-0` and reads the total from
  `Content-Range`.
- Every `read()` sends `Range: bytes=start-end`. A `206` response must carry a
  matching `Content-Range`. A `200` response is accepted only when the request
  covers the whole object.
- The first response's `ETag` is sent as `If-Match` on later reads. A changed
  ETag, changed object size, short body, or ignored `Range` raises `ValueError`.
- There is no implicit full download and no silent fallback to a GET.
- `verify=True` on `record()` re-reads and checks the CRC of every required
  section. Use it for audits, not the hot path.

## JavaScript and browser

`integrations/vant/lib/mycelium-range.js` provides the same bounded reader for
Node:

```js
const { RemoteMycs4 } = require('./integrations/vant/lib/mycelium-range');

const snapshot = await RemoteMycs4.open(
  'https://bucket.example.com/corpus.mycs4',
  { headers: { Authorization: 'Bearer ...' } }
);
const record = await snapshot.record(42);
console.log(record.key, record.payload, snapshot.stats());
```

The reader uses `fetch`, `Uint8Array`, `DataView`, and `TextDecoder`; pass
`fetchImpl` to inject a different fetch implementation.
The module is CommonJS and imports Node's `crypto` and `path`, and checksum
verification uses `Buffer`, so a browser needs a bundle with shims for those
modules. `record(index, { verify: true })` re-reads and checks every required
section; the default validates the manifest checksum and each HTTP range, but
does not verify section CRCs.

The server must expose `Content-Range` and `ETag` through CORS:

```http
Access-Control-Allow-Headers: Range, If-Match
Access-Control-Expose-Headers: Content-Range, ETag
```

## R2 and private objects

The source is generic HTTP; it does not import an R2 SDK. Use a pre-signed URL
or pass an `Authorization` header. A Worker can proxy the object and add CORS or
auth. The bucket must answer `Range` requests and expose `Content-Range` and
`ETag`; that is normal R2 behavior.

Browser reads need `Range` in the CORS allow-list and `Content-Range`/`ETag` in
`Access-Control-Expose-Headers`; the server below sets those headers.

## Serving snapshots with scoped tokens

`mycelium/snapshot_server.py` serves named `MYCS4` files directly, without a
database. It answers `HEAD`, `GET`, and `Range` requests and requires a bearer
token whose scope is `read`, `write`, or `admin`. Without a token or key the
server is open and acts as `admin`, matching the JSON API.

```bash
python -m mycelium serve-snapshots \
  --snapshot corpus=build/corpus.mycs4 \
  --api-key reader-token:read \
  --api-key writer-token:write \
  --snapshot-allow reader-token=corpus \
  --host 127.0.0.1 --port 8080
```

- `--snapshot NAME=PATH` is repeatable. `--snapshot-dir DIR` adds every
  `*.mycs4` file in `DIR`, keyed by stem.
- `--api-key TOKEN:read|write|admin` scopes a token. `--token` is a single
  admin token.
- `--snapshot-allow TOKEN=NAME[,NAME]` restricts a non-admin token to named
  snapshots. If any allow rule is present, a non-admin token that is not listed
  is refused with `403`; `admin` tokens bypass the allow list.
- Routes are `GET /health`, `GET /v1/snapshots` (`name`, `size`, `etag`), and
  `GET`/`HEAD /v1/snapshots/{name}`.

A snapshot response sets `Accept-Ranges: bytes` and `ETag`; a `206` range
response also sets `Content-Range`. They are exposed through CORS so a browser
range reader works. `If-Match` returns
`412` on a stale ETag; an unsatisfiable range returns `416` with
`Content-Range: bytes */SIZE`. Only a single byte range is accepted. A missing
or forbidden snapshot returns `404` or `403`.

Point the client at it with a token:

```python
snapshot = RemoteSnapshot.open(
    "http://127.0.0.1:8080/v1/snapshots/corpus", token="reader-token"
)
```

Node passes the same option: `RemoteMycs4.open(url, { token: 'reader-token' })`.
An explicit `Authorization` header wins over `token`. Node's
`VectorShardedRemote.open(base, options)` uses the same token or headers for the
shard manifest and every shard read. Python's
`VectorShardedRemote.open(directory, base_url)` reads the manifest from the
local `directory` and currently has no token option for remote shard reads.

## CLI

```bash
python -m mycelium remote-info https://bucket.example.com/corpus.mycs4 --json
python -m mycelium remote-record https://bucket.example.com/corpus.mycs4 42 --json
```

`remote-info` reports `count`, `dim`, `codec`, `requests`, `bytes_read`, and
`file_bytes`. `remote-record` returns the key, payload, code as hex, and the
same stats. Add `--header NAME=VALUE` for auth; repeat it for multiple headers.
`--token-file PATH` reads a bearer token from a file, and `--token-env NAME`
reads it from an environment variable (default `MYCELIUM_REMOTE_TOKEN`).

## Tests

`tests/test_remote_snapshot.py` starts a real local HTTP server with `Range`
support, reads one record, asserts the bytes read are below the file size, and
checks that ignored ranges and changed ETags fail closed.

`tests/mycelium_range_node.test.mjs` runs the same checks against the JavaScript
reader with a real Node HTTP server, including CORS headers, `If-Match`,
bearer-token forwarding, and optional section verification.

`tests/test_snapshot_server.py` starts `SnapshotServer` in-process and checks
scoped tokens, per-token snapshot ACLs, `HEAD`, `Range`, `416`, `412`, unknown
and traversal paths, the list endpoint, configuration validation, and the
`remote-record` CLI with `--token-env` and `--token-file`.

```bash
python -m pytest -q tests/test_remote_snapshot.py tests/test_snapshot_server.py
node --test tests/mycelium_range_node.test.mjs
```

## Receipt

`python -m experiments.range_read_receipt --count 2000` builds a 2,000-record
MYCS4 snapshot, serves it over a local HTTP server with real `Range` support,
and reads one record through `RemoteSnapshot`. The measured receipt is
`labs/data/range_read_receipt.json`: 2,022 bytes read out of 128,856 (1.57%) in
8 range requests, with the key, payload, and code matching the local record.
The read fetches the header, manifest, one record-index pair, one key, one
payload, and one code. `verify=True` re-reads whole sections and is the
integrity path, not the normal record read.

`python -m experiments.remote_token_receipt --count 2000` runs the same read
through `SnapshotServer` with scoped tokens. It records the same 1.57% and
8 requests, plus `401` without a token, `403` for an unlisted read token, and
`200` for the admin and the allowed reader. Receipt:
`labs/data/remote_token_receipt.json`.

## Vector-routed shard fanout

`VectorShardedDB.export_portable(format="mycs4")` writes one MYCS4 per shard
plus a centroid manifest. `VectorShardedRemote` opens only the headers and
manifests, routes a query to `nprobe` shards, reads each probed shard's code
section once, and fetches keys and payloads only for the local top-k. The
receipt is `labs/data/vector_fanout_receipt.json`: on 2,000 x 64D with four
shards, `nprobe` 1/2/4 reads 18.1/36.1/71.9% of snapshot bytes at recall
0.396/0.672/0.996. The 18.1% case is one routed shard, not the whole object.

Node has the same reader: `VectorShardedRemote` and `routeVectorShards()` in
`integrations/vant/lib/mycelium-range.js`. It validates the portable manifest,
routes the query, and reads only the probed shards.
`ShardedDB.export_portable(format="mycs4")` writes the same per-shard format
for key-hash shards. `ShardedDB.load_portable()` rejects MYCS4 on purpose; use
`RemoteSnapshot` or `VectorShardedRemote` for the range path.
