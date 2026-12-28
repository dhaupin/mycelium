---
permalink: http-api
layout: default
title: "JSON HTTP API (stage 2)"
description: "mycelium_ext/connectors/http_api_server.py is the stage-2 HTTP surface from the SQL decision record."
---

# JSON HTTP API (stage 2)

`mycelium_ext/connectors/http_api_server.py` is the stage-2 HTTP surface from the SQL decision record.
It reuses the same `Engine`, `Catalog`, `SearchBudget`, and result objects as
the PostgreSQL wire server. It is a small JSON API, not a second SQL parser.
The server is part of the optional `mycelium_ext` package; the core `mycelium`
package never imports it.

The server serves one Mycelium database over standard-library HTTP with JSON
endpoints, Prometheus text metrics, and optional bearer-token auth with read,
write, and admin scopes. Bind it to localhost or put it behind a trusted proxy.

## Run it

```bash
mycelium serve-http ./corpus.npz \
  --table documents \
  --key id \
  --vector embedding \
  --host 127.0.0.1 \
  --port 8080 \
  --max-concurrent 8 \
  --request-timeout 5 \
  --native-threads 1 \
  --token "$MYCELIUM_HTTP_TOKEN"
```

For a read-only replica set over one flushed snapshot:

```bash
mycelium serve-http ./corpus.npz --read-only --workers 4 --warm-index --port 8080
```

`--read-only` opens the database read-only and rejects writes with HTTP `403`
and code `42501`. `--portable` serves the positional `PATH` snapshot in place;
the door is read-only by construction, `/health` reports `portable: true`, and
writes answer HTTP `403` with code `42501` (T318-SQL-45K78). `--workers` and
`--warm-index` are refused with
`--portable`, because the replica cluster needs a writable snapshot and a
portable index is rebuilt on open.
`--sql-dialect postgres|mysql|sqlite` selects the `/v1/query` grammar; the
default is `postgres`. See [SQL.md](/mycelium/sql).
`--cors` sets `Access-Control-Allow-Origin`; the default is `*`. `--max-body`
limits request bodies and defaults to 1 MiB. `--max-concurrent` caps in-flight
request handling; excess requests get `503` with code `53300` and
`Retry-After: 1`. `--request-timeout` bounds one request's socket reads; a
timed-out request body gets `408` with code `57014`. See
[SERVICE.md](/mycelium/service).

`--native-threads N` sets the native Rayon scan pool before the first search.
Use `1` when one HTTP request runs per worker thread so concurrent searches do
not oversubscribe the host; `MYCELIUM_NATIVE=off` uses the Python path.
`--nprobe` and `--candidates` override the stored IVF settings at startup.

`--workers N` starts N read-only processes on one `SO_REUSEPORT` port; it needs
`--read-only` and a flushed snapshot. On POSIX the parent opens the snapshot
(and warms the index with `--warm-index`) before forking so workers share arrays
copy-on-write; `--no-preload` opens a separate database per worker. Forked
workers disable the native Rayon pool by default; `--native-in-workers` opts
back in when verified safe. Each worker has its own metrics and `worker_id`.
This is POSIX-only.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Version, count, dimension, `readonly` and `portable` flags, `concurrent_reads`, `max_concurrent`, `request_timeout`, `worker_id`, the caller `scope`, `d1` health, `calibration`, and the loaded index (`name`, `nlist`, `nprobe`, `candidates`) or null. `GET /` is an alias. |
| `GET` | `/v1/metrics` | Per-process Prometheus text counters and gauges for connections, requests, admission, errors, durations, response statuses, and database gauges. |
| `GET` | `/v1/tables` | Collection and column metadata; each column includes `name`, `type`, `declared_type`, and `nullable`. |
| `GET` | `/rest/v1/{table}` | Read-only PostgREST-style table slice with `select`, column filters (`eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `like`, `ilike`, `is`, `in`, and `not.`), `order`, `limit`, and `offset`. See [POSTGREST.md](/mycelium/postgrest). |
| `POST` | `/v1/query` | Execute one SQL statement with `sql`, optional `params`, and `max_rows` (default 1000, maximum 1000). |
| `POST` | `/query` | D1-style SQLite query: one statement or a batch, D1 result objects, and metadata. |
| `POST` | `/execute` | D1-style SQLite write or query endpoint with the same response shape. |
| `POST` | `/v1/collections/{name}/search` | Vector search with `vector`, `k`, `where`, `budget`, and `source`; returns `matches` and `explain`. |
| `POST` | `/v1/collections/{name}/search-batch` | Up to 64 vectors in `vectors`, with optional `k` and `where`; returns `results`, one list per vector. |
| `GET` | `/v1/collections/{name}/stats` | Database stats (`db.stats()`) with `count` scoped to the collection. |
| `GET` | `/v1/collections/{name}/records` | Key-ordered page with `limit`, `after`, `before`, `prefix`, and `vectors`; returns `records`, `next_after`, and `has_more`. |
| `GET` | `/v1/collections/{name}/records/{key}` | One record as `key`, `vector`, and `payload`. |
| `PUT` / `POST` | `/v1/collections/{name}/records/{key}` | Upsert one record from `vector` and optional `payload`. |
| `POST` | `/v1/collections/{name}/records` | Upsert up to 1000 `records` (`key`, `vector`, optional `payload`). |
| `POST` | `/v1/collections/{name}/transaction` | Apply up to 1000 put/delete `operations` as one `write_batch` frame. |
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

With `--sql-dialect mysql`, the same endpoint accepts backticks, `?`
parameters, and `LIMIT offset, count`:

```bash
curl -s http://127.0.0.1:8080/v1/query \
  -H 'Content-Type: application/json' \
  -d '{"sql": "SELECT `id` FROM `documents` LIMIT 1, 2"}'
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

### D1-style SQLite endpoints

`POST /query` and `POST /execute` are the D1-shaped door. They always use the
`sqlite` grammar, even when `--sql-dialect postgres` or `--sql-dialect mysql`
is set for `/v1/query`. `/d1/query`, `/d1/execute`, `/v1/d1/query`, and
`/v1/d1/execute` are aliases.

```bash
curl -s http://127.0.0.1:8080/query \
  -H 'Content-Type: application/json' \
  -d '{
    "sql": "SELECT id, title FROM documents WHERE tenant = ? ORDER BY id",
    "params": ["acme"]
  }'
```

```json
{
  "success": true,
  "errors": [],
  "messages": [],
  "result": [
    {
      "success": true,
      "results": [{"id": "doc-1", "title": "Example"}],
      "meta": {
        "changed_db": false,
        "changes": 0,
        "duration": 0.0004,
        "last_row_id": 0,
        "rows_read": 1,
        "rows_written": 0,
        "size_after": 4096,
        "timings": {"sql_duration_ms": 0.4}
      }
    }
  ]
}
```

`/execute` uses the same body and response. A write returns its affected-row
count in `changes` and `rows_written`, and sets `changed_db` to true when a
write changes rows or runs DDL or a pragma write; an insert returns the
last written primary key in `last_row_id`. Mycelium keys are text, so
`last_row_id` is a string for an insert and `0` when no row was inserted. The
`rows_read` value is the number of returned rows, not an index-read counter.
`size_after` is the snapshot plus WAL bytes currently on disk. `duration` is in
seconds and `timings.sql_duration_ms` repeats it in milliseconds.

The body may be one object or a JSON array of up to 100 objects. An array is a
D1 batch: each entry accepts `sql`, `params`, and `max_rows`, and `result`
contains one page per entry. SQ7 executes the whole batch in one transaction:
every statement commits together or rolls back on the first failure, and later
statements see earlier writes. DDL is accepted only as a single statement; a
batch containing DDL fails with HTTP `400` and code `22023`. `CREATE VIEW` and
`DROP VIEW` are DDL: they work as a single statement and are rejected in a
batch. `CREATE TRIGGER` and `DROP TRIGGER` follow the same rule. A transaction
statement (`BEGIN`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`), `ATTACH`, `DETACH`,
`SHOW`, `SET`, `DISCARD`, or `EXPLAIN` is rejected with the D1 error shape.
Writes need `write` or `admin` scope and a writable database; a read-only
server answers `403` with `success: false`.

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

Start the service with a measured receipt to make `budget.recall_target` choose
a fixed plan from that corpus:

```bash
python -m mycelium serve-http ./vectors.npz \
  --calibration labs/data/search_perf_1m.json
```

The server validates the receipt against the open index and dimension at
startup and fails closed on a mismatch. `/health` reports the loaded receipt as
`calibration: {index, dim, lane, rows}` or `null`.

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
A read-only database answers HTTP `403` with code `42501`.

Record pages return `next_after` and `has_more`. `next_after` is an exclusive
keyset cursor. It is stable for one page sequence; it is not a snapshot
transaction across writes.

## Errors

Most endpoints use one envelope:

```json
{"error": {"message": "collection not found: nope", "code": "42P01"}}
```

`/rest/v1/{table}` uses the PostgREST-style shape
`{"code": ..., "details": ..., "hint": ..., "message": ...}` instead. D1
`/query` and `/execute` use the D1 error shape (`success: false`, `errors`
entries with `code` and `message`, `messages: []`, `result: null`). `SQLError`
keeps its SQLSTATE code. Validation errors use `22023`; numeric overflow uses
`22003`; auth failures use `401`; read-only writes answer `403` with code
`42501`; missing records answer `404` with code `02000`; a timed-out request
uses `408`/`57014`; unexpected errors use `XX000` and never include a traceback.

## Security and limits

The site threat model, authorization matrix, and residual risks are in
[SITE_SECURITY.md](/mycelium/site-security).

- Authentication is optional bearer tokens with read/write/admin scopes.
  There are no users, sessions, per-row policies, or token expiry.
- There is no TLS. Use a reverse proxy for transport encryption.
- There is no streaming response or compression. `--request-timeout` bounds
  socket reads for one request; an idle keep-alive or header timeout closes the
  connection, while a timed-out body returns `408`/`57014`.
- One database is served per process. The `/v1/collections/{name}` routes check
  that `name` exists in the SQL catalog, then operate on the served database;
  SQLite schemas can hold multiple tables for `/v1/query`, `/v1/tables`, and
  `/rest/v1/{table}`. `--workers N` runs
  N read-only processes over one snapshot; each has its own counters. The
  default preload path shares the warmed arrays copy-on-write; `--no-preload`
  trades memory for per-worker isolation.
- Writes take the normal Mycelium writer lock. A writable database serializes
  reads and writes inside the process. A read-only database allows concurrent
  searches and record reads; `GET /health` reports `concurrent_reads: true`.
- `--max-concurrent` caps in-flight request handling. A full server returns
  `503` with code `53300` and `Retry-After: 1`; it does not queue without bound.
- `/v1/metrics` exposes per-process connection, in-flight, admission,
  error, duration, and response-status counters. `admission_queue_depth` is
  always zero because admission is fail-fast; `admission_rejections_total`
  counts the `503` path.
- A rejection that arrives before the body is read (`401`, `403` for a missing
  write scope, `405` for an unknown method, `503` from a full admission
  queue) still drains the body. The declared length is validated, capped at
  `--max-body`, and read under `drain_timeout` (1 s by default) before the
  connection closes. Closing with unread received bytes sends an RST, which
  destroys the response the caller is reading; Windows reports
  `WinError 10053` instead of the `403`. The connection is closed either way,
  so an undrained body can never desynchronize a keep-alive request.
- `--max-body` defaults to 1 MiB. A negative, non-integer, oversized, or
  truncated `Content-Length` is a `400`. For endpoints other than the D1
  `/query` and `/execute` routes, a body that is not a JSON object is a `400`;
  the D1 routes also accept a JSON array batch. `NaN` and `Infinity` are
  rejected.
- `k`, page `limit`, `max_rows`, and transaction operation counts cap at
  `1000`, and a search batch accepts up to 64 vectors. Values above a cap are a
  `400`.
- Boolean query parameters (`vectors`) accept `1`/`true`/`yes`/`on` or
  `0`/`false`/`no`/`off`; any other value is a `400`.
- The API is not a replacement for the PostgreSQL wire path. Use `pgwire` for
  clients that already speak SQL.

## Tests

```bash
python -m pytest -q tests/test_http_api.py tests/test_http_replicas.py \
  tests/test_sqlite_http.py
python -m experiments.sqlite_http_receipt
```

The tests start a real `ThreadingHTTPServer`, exercise health, catalog, SQL,
`EXPLAIN`, search, record CRUD, pagination, auth, read-only rejection, CORS,
malformed JSON, bad `Content-Length`, oversized bodies, transaction caps,
scoped-key write rejection, the `max_concurrent` `503` path, request timeouts,
metrics, a two-worker read-only replica set, and the D1 `/query` and `/execute`
surface. The receipt is `labs/data/sqlite_http_receipt.json`.

## Authentication

The optional bearer token is configured with `--token` (admin scope). For
scoped keys, pass `--api-key TOKEN:read|write|admin` one or more times. `read`
allows GET/query/search; `write` and `admin` also allow puts, deletes,
transactions, and D1 writes. When any token or API key is configured, every
route, including `/health`, requires a matching `Authorization: Bearer ...`
header. Without any token or keys, the server is open and acts as admin.

Portable `MYCS4` snapshots are served by a separate read-only server,
`python -m mycelium serve-snapshots`, with the same token scopes plus an
optional per-token snapshot allow list. See [REMOTE.md](/mycelium/remote).
