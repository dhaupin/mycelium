# T222 PostgREST-style read slice

Date: 2026-12-16

## Result

`HttpApiServer` now serves:

```http
GET /rest/v1/{table}
```

The route builds a `SELECT` over the configured SQL `Engine` and `Catalog`; it
does not parse SQL from the request. It supports:

- `select` column lists and `*`;
- `eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `like`, `ilike`;
- `in.(...)`;
- `is.null`, `is.true`, `is.false`;
- a `not.` prefix;
- repeated filters combined with `AND`;
- `order=column.asc|desc`;
- `limit` from 0 to 1000 and `offset`.

Responses are JSON arrays of objects. Errors use
`{"code","details","hint","message"}`. A missing table returns 404 with SQLSTATE
`42P01`; bad parameters and query errors return 400.

## Evidence

```bash
python -m pytest -q tests/test_postgrest.py
```

Six tests cover select/order/limit/offset, equality and comparison filters,
`IN`, `LIKE`, repeated filters, `not.`, `IS NULL`, boolean filters, default
column selection, error shape, limit rejection, order rejection, and the MySQL
dialect path (backtick identifiers and `?` parameters).

## Limits

- Read-only. Writes, upserts, `Prefer` handling, embedded resources, column
  aliases, `or=` groups, full-text operators, row counts, and `Content-Range`
  are not in this slice.
- `ilike` follows the adapter: PostgreSQL and SQLite accept it; MySQL rejects
  it.
- Auth and scopes are the existing HTTP API bearer tokens. Supabase Auth, RLS,
  Realtime, Storage, and client-library parity remain deferred.
