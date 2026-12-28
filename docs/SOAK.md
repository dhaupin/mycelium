---
permalink: soak
layout: default
title: "Long soak runbook"
description: "The S5 soak is the bounded put/get/search/delete loop in experiments/reliability.py."
---

# Long soak runbook

The S5 soak is the bounded put/get/search/delete loop in
`experiments/reliability.py`; the short slice is a smoke test and the 24-hour
gate needs a persistent directory, checkpoints, and bounded key retention.

For a community ladder, use `scripts/ops/audit.py` and the
[Community audit ladder](/mycelium/audit); it writes to a durable directory and adds a host envelope.

## Why checkpoint and resume

A 24-hour process can be interrupted by a reboot, a preempted VM, a CI job
limit, or a crash. The soak writes `soak-state.json` and `soak-latencies.npy`
every `--checkpoint-interval` seconds; `--resume` reopens the same `soak.npz`,
continues the cumulative cycle count, and keeps latency samples for p50/p99.

`--soak-seconds` is the **cumulative active target**, not one invocation.
`cumulative_seconds` counts time in the soak loop; `wall_seconds` counts from
the first segment start, including gaps. A hard kill loses at most one checkpoint
interval of active time; the gap appears in `wall_seconds`, not the active clock.

## Bounded key space

Each cycle adds 15 net keys; without a bound a 24-hour run grows to millions of
keys and exhausts memory and disk. `--retain-cycles N` deletes keys from cycle
`current - N - 1` after each cycle. `N=100` keeps roughly 1,500 keys and still
exercises write, read, search, delete, backup, and restore.

`--retain-cycles 0` keeps the unbounded behavior for short slices. The CLI warns
when `--soak-seconds` is above one hour and retention is off.

Each checkpoint rewrites `soak-latencies.npy` (float32, four bytes per cycle).
At the 600-second receipt's roughly 46 cycles/s, a 24-hour run holds about
16 MB, so a 60-second checkpoint rewrites roughly 12 GB. Use 120 seconds on a
slow disk; cycle and operation counters checkpoint together, so a crash loses
at most one interval of latency samples.

## Commands

Short slice (unchanged):

```bash
python -m experiments.reliability --soak-seconds 60 --rss-interval 5 \
  --window-seconds 10
```

24-hour run on a durable host:

```bash
python -m experiments.reliability --soak-only \
  --soak-dir /var/lib/mycelium/soak-24h \
  --soak-seconds 86400 \
  --rss-interval 30 --window-seconds 3600 \
  --max-rss-mb 512 \
  --retain-cycles 100 \
  --checkpoint-interval 60 \
  --out labs/data/s5_soak_24h.json
```

Resume after a reboot or a killed job:

```bash
python -m experiments.reliability --resume \
  --soak-dir /var/lib/mycelium/soak-24h \
  --soak-seconds 86400 \
  --rss-interval 30 --window-seconds 3600 \
  --max-rss-mb 512 \
  --retain-cycles 100 \
  --checkpoint-interval 60 \
  --out labs/data/s5_soak_24h.json
```

`--resume` implies `--soak-only` and needs `--soak-dir`; `--soak-dir` and
`--segment-seconds` also imply `--soak-only`. Without `--resume`, a `--soak-dir`
run starts a new state and clock but keeps old `soak.npz`/`soak-latencies.npy`; use a fresh directory.

### Segment mode for CI

`--segment-seconds` stops one invocation cleanly after a fixed active time,
leaving the target unmet: exit code 0, receipt `complete=false, reason=segment`,
and the next invocation resumes. A 6-hour CI job can contribute one segment.

```bash
python -m experiments.reliability --soak-only --soak-dir /tmp/soak \
  --soak-seconds 86400 --segment-seconds 19800 \
  --retain-cycles 100 --checkpoint-interval 60 \
  --out /tmp/soak/receipt-1.json
```

## Receipt

The `mycelium-soak@1` receipt keeps the existing soak block and adds:

| Field | Meaning |
| --- | --- |
| `cumulative_seconds` | Active soak time across all segments. |
| `wall_seconds` | Wall time from the first segment start, including gaps. |
| `target_seconds` | The cumulative target from `--soak-seconds`. |
| `complete` | True only when the target is reached without errors. |
| `reason` | `complete`, `segment`, `rss_budget`, `interrupted`, `error`, or `incomplete`. |
| `resumed` | True when the run loaded a non-empty state. |
| `segments` | One row per invocation, with `reason`; a killed segment is `unclean`. |
| `wal_repairs` | Torn WAL tails repaired on resume; each is acknowledged. |
| `retain_cycles` | The key-retention bound used. |

`verify_ok` is the final `MyceliumDB.verify()` result. A torn WAL tail is recorded
in `wal_repairs` and acknowledged before verify, so a resume is not permanently `degraded`.

## The soak is not the 10M gate

The 24-hour soak is 16-D and bounded by `--retain-cycles` (tens of MB); the 10M
gate is 128-D, memory-bound, and needs the native wheel. They share receipt
discipline, not a host profile.

T228 completed the 24-hour gate on the chained GitHub-hosted workflow (run
`49800274737`): 86,400.048 s cumulative, 4,182,770 cycles, 403,635,305 operations,
0 errors, `verify_ok` true, p50 8.721 ms, p99 71.989 ms, 242.6 MB peak RSS
(receipt `labs/data/t228_soak_24h.json`; report `labs/reports/T228_SOAK_24H.md`).

The local T461-DOCS-WE5NG run completed on 2026-12-28 after 11 resumed segments:
86,400.045 s cumulative, 3,470,356 cycles, 334,887,355 operations, 0 errors,
0 WAL repairs, `verify_ok` true, p50 10.664 ms, p99 154.642 ms, 222.1 MB peak
RSS (receipt `.soak-24h/receipt.json`;
[report](https://github.com/dhaupin/mycelium/blob/main/labs/reports/T461_SOAK_24H.md)).

10M benchmark results and the host budget live in
[Benchmark contract](/mycelium/benchmark#streaming-10m-runner-s3); the runner
supports `--isolate-shards` and `--resume`. Use the native wheel (Linux x86_64,
Linux aarch64, macOS arm64, Windows x86_64), or build from source
(`docs/NATIVE.md`) only for older releases or an unsupported platform.

## Hosts

The 24-hour soak is small; it needs a host that stays up, not a large one. The
10M gate is memory-heavy: non-streaming 1M SIFT peaked at 10.4 GB, and the 10M
synthetic streaming build at 4.6 GB with 1.4 GB per shard worker. Use a 16-24 GB
host for 10M SIFT with `--max-rss-mb` below the limit for a receipt on budget failure.

GitHub Actions:

- Standard GitHub-hosted runners are free for public repositories, but **each
  job is capped at 6 hours**. A single 24-hour job is terminated at 6 hours.
- Self-hosted runners have a **5-day** job cap and consume no Actions minutes.
- The practical free patterns are:
  1. Five chained 5.5-hour GitHub-hosted jobs with `--segment-seconds 19800`,
     `--resume`, and an artifact carrying `/tmp/soak` between jobs. Public-repo
     minutes are free; the bounded soak directory is far below the 500 MB Free limit.
  2. A free Oracle Cloud **Ampere A1** VM (Arm Ampere Altra, up to 4 OCPU and
     24 GB RAM, subject to regional capacity). One 24-hour job fits the 5-day
     cap. For the 10M gate, install the published Linux aarch64
     `mycelium-db-native` wheel on the VM.
  3. Run the soak directly on that VM with systemd or `nohup`. This avoids
     ephemeral runners and artifact handoff, and is the most reliable option.

The 10M gate is one long build/search job, not 5.5-hour soak segments. The
synthetic 10M build took 832.7 s of shard time on 4 cores; the true SIFT 10M
probe took 852.7 s build plus 370.9 s warm on a 4-core, 15.6 GB host (T211).
Use the self-hosted A1 or another durable host, with 16-24 GB RAM.

The chained workflow is `.github/workflows/soak.yml`; each segment calls
`.github/workflows/soak-segment.yml`. Five explicit jobs use `needs`, upload
`soak-state-N`, and the next downloads `soak-state-(N-1)` and resumes. The final
job uploads `soak-24h-receipt` and fails unless `complete` is true with no errors.

Start the real gate from `main`:

```bash
gh workflow run soak.yml --ref main \
  -f soak_seconds=86400 \
  -f segment_seconds=19800 \
  -f retain_cycles=100 \
  -f max_rss_mb=512
```

Validate the chaining and artifact handoff with a short run first:

```bash
gh workflow run soak.yml --ref main \
  -f soak_seconds=60 \
  -f segment_seconds=30 \
  -f retain_cycles=100 \
  -f max_rss_mb=512
```

The short run completes in the second segment; the remaining segments resume a
completed state and exit. Smoke run `49799017784` passed all five jobs at
60.098 s cumulative with zero errors (`labs/data/t227_soak_smoke.json`). Watch
with `gh run list --workflow soak.yml`; download with `gh run download <run-id> -n soak-24h-receipt`.

The 16-D soak's working set is tens of MB; 512 MB is a generous guard, and a
larger `--max-rss-mb` is only an abort threshold, not reserved memory. Do not run
the 24-hour gate in the development sandbox; see `labs/PRD_SCALE.md` and `labs/reports/T121_MEMORY.md`.
