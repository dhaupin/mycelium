# mycelium-sidecar

HTTP-to-Mycelium vector index. Vant's `lib/connectors/mycelium.js` speaks this
wire.

## Contract

`contract: 2`. Additive fields are allowed; bump on breaking changes.

| Endpoint | Body | Response |
| --- | --- | --- |
| `GET /health` | none | `{"ok":true,"service":"mycelium","contract":2,"version":"mycelium-sidecar/<version>","store":"open","count":0,"dim":384,"compact":true,"snapshot_mb":0,"snapshot_sha256":null,"wal_mb":0,"wal_bytes":0,"path":"...","locked":true,"readonly":false}` |
| `POST /call` | `{"function":"l2_topk","args":{"query":[...],"rows":[...],"k":2}}` | `{"ok":true,"function":"l2_topk","result":{"indices":[...],"distances":[...]}}` |
| `POST /index` | `{"items":[{"id":"doc-1","vector":[0.1,...],"text":"...","metadata":{}}]}` | `{"ok":true,"indexed":1,"count":1,"dim":384,"compact":true}` |
| `POST /put` | `{"id":"doc-1","vector":[0.1,...],"text?":"...","metadata?":{}}` | `{"ok":true,"count":1}` |
| `POST /write-batch` | `{"ops":[{"op":"put",...},{"op":"delete","id":"doc-1"}]}` | `{"ok":true,"written":1,"deleted":1,"count":1}` |
| `POST /compare-and-set` | `{"id":"doc-1","vector":[...],"expected":"<absent>" or {text,metadata}}` | `{"ok":true,"applied":true,"current":{"id":"doc-1","text":"...","metadata":{}}}` |
| `POST /update` | `{"id":"doc-1","vector?":[...],"payload?":{},"merge_payload?":{}}` | `{"ok":<bool>,"count":N}` |
| `POST /delete-prefix` | `{"prefix":"doc-"}` | `{"ok":true,"deleted":N}` |
| `POST /search` | `{"vector":[0.1,...],"top_k":5,"where?":{},"prefix?":"doc-","after?":null,"before?":null,"explain?":false}` | `{"ok":true,"top_k":5,"results":[{"id":"doc-1","text":"...","metadata":{},"score":0.99,"distance":0.01}],"candidates":N,"searched":N,"plan?":{"mode":"index","indexed":true,"candidate_count":1}}` |
| `POST /search-batch` | `{"vectors":[[0.1,...],...],"top_k":5,"where?":{},"prefix?":"doc-","after?":null,"before?":null,"explain?":false}` | `{"ok":true,"top_k":5,"results":[[...],...],"candidates":[N,...],"searched":[N,...],"plans?":[...]}` |
| `POST /get` | `{"id":"doc-1"}` | `{"ok":true,"key":"doc-1","vector":[...],"payload":{},"found":true}` |
| `POST /get-many` | `{"ids":["doc-1","missing"]}` | `{"ok":true,"items":[{"key":"doc-1","vector":[...],"payload":{},"found":true},{"key":"missing","vector":null,"payload":null,"found":false}]}` |
| `POST /scan` | `{"prefix?":"doc-","after?":"doc-1","before?":null,"limit?":100,"reverse?":false,"where?":{},"include_vectors?":false}` | `{"ok":true,"items":[{"key":"doc-2","payload":{},"vector":null}],"next_after":"doc-2","has_more":false}` |
| `POST /count` | `{"where?":{},"prefix?":"doc-","after?":null,"before?":null}` | `{"ok":true,"count":2}` |
| `POST /delete` | `{"id":"doc-1"}` | `{"ok":true,"deleted":true}` |
| `POST /delete-many` | `{"ids":["doc-1","doc-2"]}` | `{"ok":true,"deleted":2,"missing":["doc-3"]}` |
| `POST /delete-where` | `{"where?":{},"prefix?":"doc-","after?":null,"before?":null}` | `{"ok":true,"deleted":2}` |
| `POST /delete-range` | `{"start":"doc-1","end":"doc-3"}` | `{"ok":true,"deleted":2}` |
| `POST /flush` | `{}` | `{"ok":true,"count":1,"snapshot_mb":0.001,...}` |
| `POST /verify` | `{}` | `{"ok":true,"count":1,"dim":384,"compact":true,"codes_ok":true,"snapshot":{"sha256":"..."}}` |
| `POST /backup` | `{"path":"/tmp/copy.npz"}` | `{"ok":true,"path":"/tmp/copy.npz","bytes":...,"count":1,"dim":384,"sha256":"..."}` |
| `POST /reset` | `{}` | `{"ok":true,"count":0,...}` |
| `POST /stop` | `{}` | `{"ok":true}` then the server exits |

The health payload also includes `srv_contract`, `auth`, `role`, `functions`,
`collections`, `index`, `nprobe`, and `snapshot_bytes`.

Every POST requires the token when one is configured. Send it as
`X-Mycelium-Token: <token>` or `Authorization: Bearer <token>`. The credential
is checked before the body is read; wrong or missing tokens get HTTP 401 with
`WWW-Authenticate: Bearer` and a body of
`{"ok":false,"code":"unauthorized","error":"missing or invalid token"}`.
`/health` stays open so a caller can identify the process by
`service:"mycelium"`.

`MYCELIUM_SIDECAR_TOKENS` (or `--tokens`) accepts JSON token records:

```json
[
  {"token": "...", "role": "read"},
  {"token": "...", "role": "write"},
  {"token": "...", "role": "admin"}
]
```

`read` allows `/search`, `/search-batch`, `/get`, `/get-many`, `/scan`,
`/count`, `/verify`, and `/call`.
`write` adds `/index`, `/put`, `/write-batch`, `/compare-and-set`, `/update`,
and the `/delete*` routes. `admin` adds `/reset`, `/stop`, `/backup`, and `/flush`. A refusal is
HTTP 403 `{"ok":false,"code":"MYCELIUM_FORBIDDEN"}` with `Connection: close`
and is logged once to stderr. The close matters: the role is checked before the
body is read, so keeping the socket would leave unread JSON in the next
request. `/health` reports `auth:"token"` and the caller's `role`; it never
echoes the token. With no token configured, the sidecar stays loopback-open and
`/health` reports `auth:"none"`. A single `MYCELIUM_SIDECAR_TOKEN` still means
one admin token.

POST bodies are capped at 1 MiB by default. Set
`MYCELIUM_SIDECAR_MAX_BODY_BYTES` to change the limit. A request over the cap
gets HTTP 413 `body_too_large` and the connection closes without indexing. A
missing `Content-Length` gets 411 `length_required`; a negative or non-integer
value gets 400 `length_invalid`; a short read gets 400 `body_incomplete`.

## Store verdicts

`/health` reports `store` as `open`, `empty`, `closed`, or `damaged`. A
snapshot that disappears or shrinks to zero bytes under a live sidecar turns
`store` to `damaged` and `/health` to HTTP 503. `/search`, `/index`, and `/delete` then
answer HTTP 503 with `MYCELIUM_STORE_DAMAGED` instead of an empty result.
`/verify` returns the same report shape as `MyceliumDB.verify()`; a corrupt or
mismatched snapshot answers HTTP 200 with `ok:false` and a
`MYCELIUM_SNAPSHOT_*` code. `/backup` flushes first and copies atomically.

`/write-batch` applies puts and deletes in one `batch` WAL frame, so replay
leaves either the whole batch or none of it. `/compare-and-set` answers
`applied:false` with the current value instead of an error; `"<absent>"` means
create only when the id is missing. The sidecar serializes the compare and the
write, so two racing calls apply at most once. `/delete-prefix` needs a
non-empty prefix; use `/reset` for everything.

Batch deletes write one WAL frame per request. `/delete-many` reports absent
ids in `missing` without failing, and `/delete-where` refuses an empty filter
with `filter_required`; use `/reset` to remove everything. `/delete-range`
uses `[start, end)` and needs at least one bound.

The connector accepts contract 1 or 2, refuses any other value with
`MYCELIUM_CONTRACT_MISMATCH`, and refuses a health payload whose `store` is not
`open` with `MYCELIUM_STORE_NOT_OPEN`. It exposes `getAsync`, `getManyAsync`,
`scanAsync`, and `countAsync` for the read routes, plus `deleteManyAsync`,
`deleteWhereAsync`, and `deleteRangeAsync`. Maintenance calls are
`healthAsync`, `verifyAsync`, `backupAsync(destination)`, `flushAsync`, and
`close` (which flushes). `mycelium-db doctor --collection NAME` reports that
collection's dim and count, or exits 3 with the available names.

## Search validation

`/search` answers a client error, never a 500, for a malformed request. Client
errors share one shape:

```json
{"ok": false, "code": "vector_required", "error": "search requires a vector array"}
```

| Condition | HTTP | `code` |
| --- | --- | --- |
| missing `vector`, `null`, or a non-array | 400 | `vector_required` |
| empty array, non-numeric entry, or more than one dimension | 400 | `vector_invalid` |
| width does not match the index | 400 | `vector_dim_mismatch` |
| `top_k` is not an integer >= 1 | 400 | `top_k_invalid` |

`top_k` defaults to 5 and must be an integer >= 1; `top_k: 0` and negative
values are rejected instead of silently returning one result. Values above
1000 are clamped to 1000. The response always echoes the effective value in
`top_k`.

`/search` applies `where`, `prefix`, `after`, and `before` before ranking, so a
filtered answer still has `top_k` matching rows even when matches rank below
the unfiltered top hits. The filter uses the same predicates as the Python
API. `score` is cosine similarity and `distance` is `1 - score`, computed from
the same read. Every answer reports `candidates` (ranked candidates) and
`searched` (rows read); `explain: true` adds the planner verdict (`mode`,
`indexed`, `candidate_count`). `/search-batch` accepts 1-64 vectors with the
same filters and top-k rules. It returns one hit list per input vector plus
per-query `candidates`/`searched` lists, and `explain: true` adds a `plans`
list. Its `results` are ranked with the same distance and tie order as single
search.

## Collections

Every store request accepts an optional `collection` (default `"default"`).
`/call` and `/stop` do not use a collection. Each collection has its own
dimension, codec, index, and file:

```text
index.npz                 # default
index.<collection>.npz    # named collection
```

The first write fixes a collection's width; a later write with a different
width answers 400 `vector_invalid`, naming the collection's width. Search,
scan, count, and delete stay inside the requested collection. `/health` lists
each collection with `name`, `count`, `dim`, `compact`, `index`, `nprobe`,
`store`, and `path`.
`/flush` and `/reset` cover every collection unless the body names one.
`/backup` and `/verify` cover every collection unless the body names one; a
multi-collection backup is one zip of the collection snapshots. The connector
sets `collection` globally from
`new MyceliumConnector({ collection })` or `MYCELIUM_COLLECTION`.

A collection is a namespace, not a shard: it is not key-hashed across files,
and a query never fans out across collections. See
[docs/SHARDING.md](../../../../docs/SHARDING.md).

## Index choice

`--index flat|ivf|e8-ivf` selects the store index; `--nprobe N` sets IVF probes.
The flags also read `MYCELIUM_SIDECAR_INDEX` and `MYCELIUM_SIDECAR_NPROBE`.
`/health` reports the active `index` and `nprobe`. Flat is the default because
IVF loses recall at low probe counts; see
[T68_SIDECAR_INDEX.md](../../../../labs/reports/T68_SIDECAR_INDEX.md).

An unexpected fault answers HTTP 500 with
`{"ok":false,"code":"internal_error","error":"internal server error","request_id":"..."}`.
The exception text and traceback go to stderr with that request id, not into
the response body.

## One writer per path

The sidecar takes the same exclusive `<path>.lock` as `MyceliumDB`. Starting a
second sidecar (or any `MyceliumDB.open`) on the same path raises
`DatabaseLockedError`; `main.py` prints the refusal and exits with code 3.
`/health` reports `"locked": true` while this process owns the writer lock.

If the lock is lost at runtime, the backend refuses writes and `/flush` does not
write a snapshot. `/health` then answers HTTP 503 with
`{"ok":false,"code":"database_locked","locked":false,"error":"..."}` instead of
serving stale or empty results. Closing the backend releases the lock.

## Run

```bash
python3 main.py \
  --path data/index.npz \
  --dim 384 \
  --host 127.0.0.1 \
  --port 8765
```

Environment equivalents:

```
MYCELIUM_SIDECAR_HOST=127.0.0.1
MYCELIUM_SIDECAR_PORT=8765
MYCELIUM_SIDECAR_PATH=data/index.npz
MYCELIUM_SIDECAR_DIM=384
MYCELIUM_SIDECAR_TOKEN=...
MYCELIUM_SIDECAR_TOKENS=...
MYCELIUM_SIDECAR_COMPACT=1
MYCELIUM_SIDECAR_INDEX=flat
MYCELIUM_SIDECAR_NPROBE=...
MYCELIUM_SIDECAR_MAX_BODY_BYTES=1048576
```

`--dim 0` defers the width to the first indexed vector. Compact snapshots are
used when the width is a multiple of 8; otherwise the store keeps exact
float32 vectors.

## Persistence

`/index` writes through `MyceliumKV`'s binary WAL immediately and `/flush`
writes a compact `.npz`. A restart loads the snapshot and replays any code or
vector WAL records. `data/` is gitignored.

The writer lock is a separate `<path>.lock` sidecar; the OS lock is
authoritative, so a stale lock file is harmless and remains on disk. The
sidecar never writes a snapshot unless it still holds that lock.

## Test

```bash
python3 test_mycelium_sidecar.py
```

The suite boots the real server on an ephemeral port and covers health,
collections, write and compare-and-set, search filters and validation, delete
routes, flush, reset, restart, token roles, writer-lock refusal, lock-loss
health/flush, and EFI calls.

## Threat model

Loopback only. One process, one data directory. Token roles keep a read-only
guest from mutating or stopping the index, but they are not a full multi-tenant
boundary: every role shares the same store. The exclusive writer lock is a
safety rail against a second sidecar or `MyceliumDB` on the same path. This is
a local index; put an authenticated proxy in front before exposing it beyond
the host.
