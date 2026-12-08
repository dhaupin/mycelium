# mycelium-sidecar

HTTP-to-Mycelium vector index. Vant's `lib/connectors/mycelium.js` speaks this
wire.

## Contract

`contract: 1`. Additive fields are allowed; bump on breaking changes.

| Endpoint | Body | Response |
| --- | --- | --- |
| `GET /health` | none | `{"ok":true,"service":"mycelium","contract":1,"version":"mycelium-sidecar/0.1.0","count":0,"dim":384,"compact":true,"snapshot_mb":0,"wal_mb":0,"path":"..."}` |
| `POST /index` | `{"items":[{"id":"doc-1","vector":[0.1,...],"text":"...","metadata":{}}]}` | `{"ok":true,"indexed":1,"count":1,"dim":384,"compact":true}` |
| `POST /search` | `{"vector":[0.1,...],"top_k":5}` | `{"ok":true,"results":[{"id":"doc-1","text":"...","metadata":{},"score":0.99,"distance":0.001}]}` |
| `POST /delete` | `{"id":"doc-1"}` | `{"ok":true,"deleted":true}` |
| `POST /flush` | `{}` | `{"ok":true,"count":1,"snapshot_mb":0.001,...}` |
| `POST /reset` | `{}` | `{"ok":true,"count":0,...}` |
| `POST /stop` | `{}` | `{"ok":true}` then the server exits |

Every POST requires the token when one is configured. Send it as
`X-Mycelium-Token: <token>` or `Authorization: Bearer <token>`. Wrong or missing
tokens get HTTP 405 `{"ok":false,"error":"bad token"}`. `/health` stays open so
a caller can identify the process by `service:"mycelium"`.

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
MYCELIUM_SIDECAR_COMPACT=1
```

`--dim 0` defers the width to the first indexed vector. Compact snapshots are
used when the width is a multiple of 8; otherwise the store keeps exact
float32 vectors.

## Persistence

`/index` writes through `MyceliumKV`'s binary WAL immediately and `/flush`
writes a compact `.npz`. A restart loads the snapshot and replays any code or
vector WAL records. `data/` is gitignored.

## Test

```bash
python3 test_mycelium_sidecar.py
```

The suite boots the real server on an ephemeral port and covers health, index,
search, flush, delete, reset, restart, and token rejection.

## Threat model

Loopback only. One token, one process, one data directory. This is a local
index, not a multi-tenant service; put an authenticated proxy in front before
exposing it beyond the host.
