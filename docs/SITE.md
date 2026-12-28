---
permalink: site
layout: default
title: "Site and operations runtime"
description: "On-prem, offline-capable site profile over the same Mycelium engine, with host profiles, a runbook, and pilot checks."
---

# Site and operations runtime

Status: runbook, local pre-pilot, and pilot plan. The local pre-pilot is in
`labs/reports/T247_SITE_PREPILOT.md`; the pilot has not run on a durable host
yet. The runtime is a profile over the same engine, snapshot, WAL, and shard
contracts; it is not a second database. The security boundary is in
[SITE_SECURITY.md](/mycelium/site-security).

## What a site needs

A site deployment is on-prem or site-local, long-running, and offline-capable.
It normally has:

- one writer per database or shard;
- local snapshots and WAL on a durable disk;
- optional read-only replicas from an immutable snapshot;
- a local HTTP service for business backends, factory-floor services, or
  automation gateways;
- a fixed release and a rollback path;
- an audit and backup routine.

It does not promise multi-writer consensus, cross-shard transactions, or safety
certification. Store-and-forward fleet sync is R8, after this pilot.

## Host profiles

| Profile | Host | Scope |
| --- | --- | --- |
| Pre-pilot | 4 cores, 15 GB RAM, 50 GB free disk | local runbook smoke; not a pilot claim |
| Small site | 4 vCPU, 8-16 GB RAM, 100 GB SSD | 1M vectors, one writer, 2-4 read replicas |
| 10M site | 8 vCPU, 24-32 GB RAM, 250 GB SSD | 10M vectors, native wheel, bounded shard cache |
| Read replica | 2 vCPU, 4-8 GB RAM | immutable snapshot, no writer |

A standard GitHub-hosted runner (4 cores, 16 GB RAM, 14 GB SSD) is suitable for
a smoke, not a 10M site build. Use a self-hosted or cloud VM with enough disk for
the corpus, build temp, snapshots, and backups.

## Runbook

Install the package and the optional native wheel for the build/search path:

```bash
python -m pip install mycelium-db mycelium-db-native
```

Create a site database. Use the lane and index that match the corpus:

```bash
python -m mycelium init /srv/mycelium/site.db \
  --dim 128 --index e8ivf --nlist 256 --nprobe 40 --compact
```

Load data from the site's own pipeline, or with the CLI:

```bash
python -m mycelium put /srv/mycelium/site.db \
  --key part-001 --vector '[0.1, 0.2, ...]' \
  --payload '{"line":"A","status":"ready"}'
```

`--vector` needs a complete JSON array that matches the database dimension; the
ellipsis above is a placeholder.

Start the read-only replica service over the flushed snapshot. `--workers`
above 1 requires `--read-only`; run writes in one writer process while the
replica service is stopped, or use one writable server without `--workers`. Bind to
localhost behind a trusted proxy; the built-in token is not a full auth
system:

```bash
export MYCELIUM_SITE_TOKEN="$(openssl rand -hex 32)"
python -m mycelium serve-http /srv/mycelium/site.db \
  --host 127.0.0.1 --port 8787 --read-only --workers 4 --warm-index \
  --token "$MYCELIUM_SITE_TOKEN" \
  --max-concurrent 16 --request-timeout 5
```

Check health and search. Replace the example vector with a dimension-matching
array:

```bash
curl -fsS -H "Authorization: Bearer $MYCELIUM_SITE_TOKEN" \
  http://127.0.0.1:8787/health
curl -fsS -H "Authorization: Bearer $MYCELIUM_SITE_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"vector":[0.1,0.2,0.3],"k":5}' \
  http://127.0.0.1:8787/v1/collections/documents/search
```

`serve-http` defaults the collection name to `documents`, so this search route is
`POST /v1/collections/documents/search` with a `vector` array. The full route
shape is in [HTTP_API.md](/mycelium/http-api). Use `/v1/metrics` for Prometheus
gauges.

## Pilot checks

Run these on the pilot host and record the results in one receipt:

1. **Local read, write, and search.** Seed a local corpus, write new records,
   and run at least 100 searches. Record p50, p95, p99, QPS, RSS, and errors.
2. **WAN outage.** Block outbound traffic at the host firewall or run the
   service in a network namespace with loopback only. Keep the local database
   and service running. Repeat reads, writes, and searches for at least 10
   minutes. The site must not depend on a WAN call.
3. **Writer restart.** `SIGKILL` the writer, restart it, and run `verify`.
   Acknowledged writes must survive WAL replay; a torn tail must be reported,
   not hidden.
4. **Read replica.** Start a read-only replica from an immutable snapshot and
   confirm it serves searches while the writer is stopped.
5. **Backup and restore.** Create a named backup, verify its checksum, restore
   into a new path, and compare counts and a sample of records.
6. **Metrics.** Record the process RSS, disk use, p99, QPS, error count, and WAL
   repairs.

Suggested receipt shape:

```json
{
  "format": "mycelium-site-pilot@1",
  "commit": "<sha>",
  "host": {"cores": 4, "ram_gb": 16, "disk_gb": 100},
  "corpus": {"name": "site-local", "vectors": 100000, "dim": 128},
  "index": "e8ivf",
  "offline_seconds": 600,
  "search": {"p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0, "qps": 0.0},
  "rss_mb": 0.0,
  "errors": 0,
  "wal_repairs": 0,
  "verify_ok": true,
  "backup_restore_ok": true
}
```

A pilot is not a safety certification, a 10M SLO, or a competitor claim. If a
check fails, publish the failure and keep the pilot open.

## Local pre-pilot

`python -m experiments.site_pilot` runs the same receipt shape on one host. It
builds a 100k x 128D flat database, runs 100 searches, simulates a `SIGKILL`
writer restart, blocks WAN sockets for the requested interval, starts a
read-only HTTP replica, and verifies backup/restore. The 2026-12-18 run is
`labs/data/site_pilot_pre_t247.json`: 255 QPS at p99 6.73 ms, 8 acknowledged
writes survived the restart, 211 operations ran while WAN sockets were blocked,
and the 18.7 MB backup restored 100,219 records.

This is a sandbox pre-pilot, not the S7 gate. The offline check blocks
`socket.connect` in-process; the real pilot needs a host firewall or network
namespace with loopback only, a 10-minute outage, a durable disk, and a
read-only replica from an immutable snapshot. See
`labs/reports/T247_SITE_PREPILOT.md`.

## Boundaries

- TLS terminates at a trusted proxy; the built-in server is HTTP.
- The token model is one site token or scoped API keys, not multi-tenant auth.
- One writer per database or shard.
- No cross-shard transactions or multi-writer consensus.
- No automatic browser telemetry.
- Fleet sync and conflict policy are R8.
