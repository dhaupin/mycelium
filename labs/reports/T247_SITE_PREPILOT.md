# T247 - Local site/operations pre-pilot

Date: 2026-12-18
Status: local pre-pilot complete; durable-host S7 gate open
Receipt: `labs/data/site_pilot_pre_t247.json`

## Run

```bash
python -m experiments.site_pilot \
  --root /tmp/mycelium-site-pilot-t247 \
  --count 100000 --dim 128 --queries 100 --k 10 \
  --offline-seconds 10 \
  --out labs/data/site_pilot_pre_t247.json
```

Host: 4 cores, 15.6 GB RAM, 24.4 GB disk (14.8 GB free). Index: flat. The
receipt was generated on a dirty worktree at `548f24f`; the code commit is
recorded after the change is committed.

## Result

| Check | Result |
| --- | --- |
| Build | 100,000 x 128D, 6.39 s, 18.68 MB snapshot, verify true |
| Search | 100 queries, 299.15 QPS, p50 3.27 ms, p95 3.93 ms, p99 4.40 ms, max 4.86 ms |
| Writer restart | `SIGKILL` after 8 fsync'd writes; reopen count 100,008; verify true; no WAL repair |
| WAN-blocked interval | 11.02 s, 226 get/search/put operations, no error |
| Read replica | read-only HTTP `/health` and search returned 10 matches |
| Backup/restore | 18.73 MB backup, 100,234 records, verify true |
| Process | peak RSS 753.1 MB, 0 errors, 27.8 s wall |

The offline interval blocks `socket.socket.connect` for non-loopback addresses
in the pilot process. It is an application-level WAN dependency check, not a
host firewall or network namespace.

## What this does and does not prove

Proves, on one host:

- the site runbook can build, serve, search, restart, back up, and restore the
  same database;
- an acknowledged write survives a hard writer kill through WAL replay;
- the service starts read-only and answers health and search over HTTP;
- the pilot process makes no outbound WAN connection during the offline
  interval.

Does not prove:

- a 10-minute host-firewall or loopback-only outage;
- durable disk, power loss, or a 24-hour site soak;
- 1M/10M site SLOs, multi-writer consensus, or multi-tenant security;
- TLS, proxy policy, or production monitoring.

## Next

Run the same command on the durable host with `--offline-seconds 600` and the
host firewall or network namespace blocking all non-loopback traffic. Keep the
database and HTTP service running through the outage. Record the receipt and
attach it to S7. The security boundary for that run is
`docs/SITE_SECURITY.md`.
