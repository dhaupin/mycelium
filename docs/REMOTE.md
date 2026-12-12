# Remote `MYCS4` reads over HTTP and R2

`MYCS4` is designed for bounded reads. Its header names a directory of
independently checksummed sections, so a reader can fetch one record without
downloading the whole snapshot. `mycelium/remote.py` implements that path for a
local HTTP server or an R2 object.

```python
from mycelium.remote import RemoteSnapshot

snapshot = RemoteSnapshot.open(
    "https://bucket.example.com/corpus.mycs4",
    headers={"Authorization": "Bearer ..."},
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
Node and browsers:

```js
const { RemoteMycs4 } = require('./integrations/vant/lib/mycelium-range');

const snapshot = await RemoteMycs4.open(
  'https://bucket.example.com/corpus.mycs4',
  { headers: { Authorization: 'Bearer ...' } }
);
const record = await snapshot.record(42);
console.log(record.key, record.payload, snapshot.stats());
```

It uses `fetch`, `Uint8Array`, `DataView`, and `TextDecoder`, so it has no Node
`Buffer` dependency in the parse path. Pass `fetchImpl` to inject a different
fetch implementation. `record(index, { verify: true })` re-reads and checks
every section; the default verifies the manifest and the fetched ranges.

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
`Access-Control-Expose-Headers`. The browser path is not implemented yet; the
Python source is the reference for the request rules.

## CLI

```bash
python -m mycelium remote-info https://bucket.example.com/corpus.mycs4 --json
python -m mycelium remote-record https://bucket.example.com/corpus.mycs4 42 --json
```

`remote-info` reports `count`, `dim`, `codec`, `requests`, `bytes_read`, and
`file_bytes`. `remote-record` returns the key, payload, code as hex, and the
same stats. Add `--header NAME=VALUE` for auth; repeat it for multiple headers.

## Tests

`tests/test_remote_snapshot.py` starts a real local HTTP server with `Range`
support, reads one record, asserts the bytes read are below the file size, and
checks that ignored ranges and changed ETags fail closed.

`tests/mycelium_range_node.test.mjs` runs the same checks against the JavaScript
reader with a real Node HTTP server, including CORS headers, `If-Match`, and
optional section verification.

```bash
python -m pytest -q tests/test_remote_snapshot.py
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
routes the query, and reads only the probed shards. `ShardedDB.export_portable(
format="mycs4")` writes the same per-shard format for key-hash shards.
`ShardedDB.load_portable()` rejects MYCS4 on purpose; use `RemoteSnapshot` or
`VectorShardedRemote` for the range path.
