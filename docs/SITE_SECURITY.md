---
permalink: site-security
layout: default
title: "Site security boundary"
description: "Threat model, authorization matrix, resource limits, and residual risks for the site/operations HTTP service."
---

# Site security boundary

This page is the security review for the S7 site/operations profile. It covers
the local HTTP service, backup and shard paths, and the parser surfaces a site
exposes. It is not a multi-tenant security claim.

## Trust boundary

A site deployment is one writer and zero or more read-only replicas behind a
trusted reverse proxy. The proxy terminates TLS, applies network policy, and
should add request logging. The built-in server speaks HTTP and must bind to
loopback or a private interface.

The site operator is trusted. Site data, payload JSON, snapshots, WALs, shard
manifests, backup names, and lane files are untrusted input and must fail closed.

## Authorization matrix

`serve-http --token` creates one admin token. `--api-key TOKEN:read|write|admin`
adds scoped keys; repeat the flag for multiple keys.

| Surface | read | write | admin |
| --- | --- | --- | --- |
| `GET /health`, `GET /v1/tables`, `GET /v1/metrics` | yes | yes | yes |
| `POST /v1/collections/{name}/search`, `search-batch` | yes | yes | yes |
| `GET /v1/collections/{name}/records`, `records/{key}`, `stats` | yes | yes | yes |
| `POST`/`PUT`/`DELETE` record and transaction routes | no (403/42501) | yes | yes |
| `POST /v1/query` and D1 write SQL | no (403/42501) | yes | yes |
| `POST /v1/query` read-only SQL | yes | yes | yes |

Auth is checked before the body is read and before admission control. Missing
or wrong credentials return `401` with `WWW-Authenticate`; a valid but
insufficient scope returns `403` with `42501`. Token comparison uses
`hmac.compare_digest`. `/health` reports the effective `scope`, never the token.

## Resource limits

- `--max-body` caps a request body in bytes; oversized or malformed
  `Content-Length` and chunked bodies are rejected before dispatch.
- `--max-concurrent` bounds in-flight requests; excess requests get `503`
  with `Retry-After` and SQLSTATE `53300`.
- `--request-timeout` bounds a slow request body; expiry returns `408`/`57014`
  and closes the connection.
- Search limits are capped (`k`, batch size, `LIMIT`/`OFFSET`) and unknown
  boolean query values are rejected.
- `--workers > 1` requires `--read-only`; read-only replicas share an immutable
  snapshot and reject writes.

## Path and artifact safety

- Backup names must match `[A-Za-z0-9][A-Za-z0-9._-]*`; `../escape` is rejected.
  Backup directories, manifests, and snapshot files reject symlinks.
- Shard manifests reject unsafe shard names, duplicate keys, wrong counts,
  wrong codecs, wrong lane hashes, and checksum mismatches. A shard path is
  resolved under the shard root only.
- Portable readers (`MYCS3`, `MYCS4`, `MYCD3`) validate lengths, ranges,
  unique keys, code widths, checksums, and section CRC-32 before allocating.
  Malformed input raises `ValueError`; it does not leak `zlib.error`,
  `EOFError`, or `BadZipFile`.
- `restore` validates the source checksum and refuses a non-empty `<backup>.wal`
  before touching the target. A failed backup or restore leaves the old target.
- The lane catalog rejects symlinked lane directories and verifies stored spec
  hashes before reading a lane.

## What is tested

| Property | Test |
| --- | --- |
| Auth before body/admission | `tests/test_http_api.py` |
| Scoped keys and read-only rejection | `tests/test_http_api.py` |
| Bad `Content-Length`, chunked body, oversized body | `tests/test_http_api.py` |
| Request timeout | `tests/test_http_api.py` |
| Token not echoed by health/metrics | `tests/test_site_security.py` |
| Backup names, symlinks, tampered manifests | `tests/test_backup.py` |
| Shard path and checksum rejection | `tests/test_sharding.py` |
| Portable format hardening and fuzz | `tests/test_format_hardening.py`, `tests/test_portable4.py` |
| WAL truncation and append rollback | `tests/test_wal_integrity.py` |
| Fault injection and soak | `tests/test_reliability.py`, `experiments/reliability.py` |
| Site pre-pilot | `tests/test_site_pilot.py`, `labs/reports/T247_SITE_PREPILOT.md` |

## Residual risks

- The built-in server has no TLS. Use a trusted proxy and never expose it
  directly to an untrusted network.
- One admin token or a small scoped-key set is not multi-tenant authorization.
  There is no per-user identity, quota, or audit trail in the server.
- CORS defaults to `*`. Set a narrow origin in a browser-facing deployment.
- `max_concurrent` and `request_timeout` are process-local. A proxy should also
  apply rate limits and connection caps.
- WAL fuzz still accepts a mutated log when the repair path can resynchronize;
  every such open reports `wal.repaired`, and `verify()` stays false until
  `acknowledge_repair()`. A mutated WAL is not a substitute for a checksummed
  snapshot.
- Disk-full tests inject `ENOSPC` at `fsync`/`replace`, not a physically full
  filesystem. Power-loss testing remains a durable-host exercise.
