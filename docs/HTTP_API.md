# JSON HTTP API (stage 2)

`mycelium/http_api.py` is the stage-2 HTTP surface from the SQL decision record.
It reuses the same `Engine`, `Catalog`, `SearchBudget`, and result objects as
the PostgreSQL wire server. It is a small JSON API, not a second SQL parser.

The server is one collection, standard-library HTTP, JSON only, and optional
bearer-token auth. Bind it to localhost or put it behind a trusted proxy.

## Run it

```bash
mycelium serve-http ./corpus.npz \
  --table documents \
  --key id \
  --vector embedding \
  --host 127.0.0.1 \
  --port 8080 \
  --max-concurrent 8 \
  --request-timeout 30 \
  --token "$MYCELIUM_HTTP_TOKEN"
```

`--read-only` opens the database read-only and rejects writes with `42501`.
`--cors` sets `Access-Control-Allow-Origin`; the default is `*`. `--max-body`
limits request bodies and defaults to 1 MiB. `--max-concurrent` caps in-flight
request handling; excess requests get `503` with code `53300` and
`Retry-After: 1`. `--request-timeout` bounds socket reads, writes, and idle
keep-alive connections; it does not preempt a running native search. See
[SERVICE.md](./SERVICE.md).

For read-only parallel serving, use forked workers:

```bash
mycelium serve-http /path/to/db.npz \
  --read-only --workers 4 --warm-index \
  --host 127.0.0.1 --port 8080 --max-concurrent 16 \
  --request-timeout 30
```

Worker mode requires POSIX with `SO_REUSEPORT`. The parent warms the index and
forks; workers share the read-only arrays copy-on-write. `--max-concurrent`
applies per worker. See [SERVICE.md](./SERVICE.md#forked-read-only-workers).

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Version, count, dimension, read-only flag, `concurrent_reads`, `max_concurrent`, `request_timeout_s`, and `service` counters. |
| `GET` | `/v1/metrics` | Prometheus text: record/dimension gauges plus HTTP request, response, connection, rejection, and timeout counters. |
| `GET` | `/v1/tables` | Collection and inferred column metadata. |
| `POST` | `/v1/query` | Execute one SQL statement with parameters. |
| `POST` | `/v1/collections/{name}/search` | Vector search with `where`, `budget`, and `source`. |
| `GET` | `/v1/collections/{name}/records` | Key-ordered page with `limit`, `after`, `before`, `prefix`, `vectors`. |
| `GET` | `/v1/collections/{name}/records/{key}` | One record. |
| `PUT` / `POST` | `/v1/collections/{name}/records/{key}` | Upsert one record. |
| `POST` | `/v1/collections/{name}/records` | Upsert `{"records": [...]}`. |
| `POST` | `/v1/collections/{name}/transaction` | Apply puts and deletes as one `write_batch` frame. |
| `DELETE` | `/v1/collections/{name}/records/{key}` | Delete one record. |

### Query

```bash
curl -s http://127.0.0.1:8080/v1/query \
  -H 'Content-Type: application/json' \
  -d '{
    "sql": "SELECT id, title FROM documents WHERE tenant = $1 ORDER BY id",
    "params": ["acme"],
    "max_rows": 100
  }'
```

Response:

```json
{
  "columns": [{"name": "id", "oid": 25, "size": -1}],
  "rows": [["doc-1"]],
  "tag": "SELECT 1"
}
```

`EXPLAIN` and `EXPLAIN ANALYZE` work through the same endpoint. The single
`QUERY PLAN` value is a JSON string, exactly as on the PostgreSQL wire.

### Search

```bash
curl -s http://127.0.0.1:8080/v1/collections/documents/search \
  -H 'Content-Type: application/json' \
  -d '{
    "vector": [0.1, 0.2, 0.3, 0.4],
    "k": 10,
    "where": {"tenant": "acme"},
    "budget": {"max_candidates": 256, "recall_target": 0.95}
  }'
```

The response contains `matches` (`key`, `distance`, `payload`) and the same
`SearchExplain` record used by `search_with_budget()`.

### Records

```bash
curl -s 'http://127.0.0.1:8080/v1/collections/documents/records?limit=50&vectors=1'
curl -s http://127.0.0.1:8080/v1/collections/documents/records/doc-1
curl -s -X PUT http://127.0.0.1:8080/v1/collections/documents/records/doc-2 \
  -H 'Content-Type: application/json' \
  -d '{"vector":[0,1,0,0],"payload":{"title":"new"}}'
```

### Atomic transaction

```bash
curl -s -X POST http://127.0.0.1:8080/v1/collections/documents/transaction \
  -H 'Content-Type: application/json' \
  -d '{
    "operations": [
      {"op": "put", "key": "doc-2", "vector": [0,1,0,0], "payload": {"title": "new"}},
      {"op": "delete", "key": "doc-old"}
    ]
  }'
```

The response is `{"written": 1, "deleted": 1, "count": 3}`. All operations are
validated before `write_batch` is called, and the whole list is one WAL frame.
A read-only database returns `42501`.

`next_after` is an exclusive keyset cursor. It is stable for one page sequence;
it is not a snapshot transaction across writes.

## Errors

Errors use one envelope:

```json
{"error": {"message": "collection not found: nope", "code": "42P01"}}
```

`SQLError` keeps its SQLSTATE code. Input errors use `22023`; auth uses `401`;
read-only writes use `42501`; missing records use `02000`; unexpected errors use
`XX000` and never include a traceback.

## Security and limits

- Authentication is optional bearer tokens with read/write/admin scopes.
  There are no users, sessions, per-row policies, or token expiry.
- There is no TLS. Use a reverse proxy for transport encryption.
- The server has no streaming response or compression. `--request-timeout`
  bounds socket reads/writes and idle keep-alive; it is not a compute deadline
  for a running search.
- One database and one collection are served per process.
- Writes take the normal Mycelium writer lock. A writable database serializes
  reads and writes inside the process. A read-only database allows concurrent
  searches and record reads; `GET /health` reports `concurrent_reads: true`.
- `--max-concurrent` caps in-flight request handling. A full server returns
  `503` with code `53300` and `Retry-After: 1`; it does not queue without bound.
  `/health` and `/v1/metrics` expose active/peak requests, active/peak
  connections, rejections, and timeouts.
- `--workers N` forks `N` read-only servers on one port. It requires
  `--read-only` and POSIX `SO_REUSEPORT`; the per-worker cap is not a cluster
  cap. The default remains one process.
- `--warm-index` builds the index before serving; worker mode always warms the
  parent index.
- `--max-body` defaults to 1 MiB. A negative, non-integer, oversized, or
  truncated `Content-Length` is a `400`. A body that is not a JSON object is a
  `400`; `NaN` and `Infinity` are rejected.
- `k`, page `limit`, `max_rows`, and transaction operation counts cap at
  `1000`. Values above the cap are a `400`.
- Boolean query parameters (`vectors`) accept `1`/`true`/`yes`/`on` or
  `0`/`false`/`no`/`off`; any other value is a `400`.
- The API is not a replacement for the PostgreSQL wire path. Use `pgwire` for
  clients that already speak SQL.

## Tests

```bash
python -m pytest -q tests/test_http_api.py
```

The tests start a real `ThreadingHTTPServer`, exercise health, catalog, SQL,
`EXPLAIN`, search, record CRUD, pagination, auth, read-only rejection, CORS,
malformed JSON, bad `Content-Length`, oversized bodies, transaction caps,
scoped-key write rejection, and the `max_concurrent` `503` path.

## Authentication

The optional bearer token is configured with `--token` (admin scope). For
scoped keys, pass `--api-key TOKEN:read|write|admin` one or more times. `read`
allows GET/query/search; `write` and `admin` also allow puts, deletes, and
transactions. Without any token or keys, the server is open and acts as admin.

Portable `MYCS4` snapshots are served by a separate read-only server,
`python -m mycelium serve-snapshots`, with the same token scopes plus an
optional per-token snapshot allow list. See [REMOTE.md](./REMOTE.md).
