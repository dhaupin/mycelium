---
permalink: soak
layout: default
title: "Long soak runbook"
description: "The S5 soak is the bounded put/get/search/delete loop in experiments/reliability.py."
---

# Long soak runbook

The S5 soak is the bounded put/get/search/delete loop in
`experiments/reliability.py`. The short slice is a smoke test. The 24-hour gate
needs a persistent directory, checkpoints, and bounded key retention.

For a community-facing ladder, use `scripts/ops/audit.py`; see
[Community audit ladder](/mycelium/audit). It writes to a durable directory by
default and adds a host envelope to the raw soak receipt.

## Why checkpoint and resume

A 24-hour process can be interrupted by a reboot, a preempted VM, a CI job
limit, or a crash. The soak writes `soak-state.json` and `soak-latencies.npy`
every `--checkpoint-interval` seconds. A later invocation with `--resume`
reopens the same `soak.npz`, continues the cumulative cycle count, and keeps the
latency samples for the final p50/p99.

`--soak-seconds` is the **cumulative active target**, not the length of one
invocation. `cumulative_seconds` counts time inside the soak loop. `wall_seconds`
counts from the first segment start, so it includes gaps between segments. A
hard kill loses at most one checkpoint interval of active time; the gap shows up
in `wall_seconds`, not in `cumulative_seconds`.

## Bounded key space

Each cycle adds 15 net keys. Without a bound, a 24-hour run grows to millions of
keys and will exhaust memory and disk. `--retain-cycles N` deletes the keys from
cycle `current - N - 1` after each cycle. `N=100` keeps roughly 1,500 keys and
still exercises the same write, read, search, delete, backup, and restore paths.

`--retain-cycles 0` keeps the old unbounded behavior for short slices. The CLI
prints a warning when `--soak-seconds` is above one hour and retention is off.

Each checkpoint rewrites the latency samples as `soak-latencies.npy` (float32,
four bytes per cycle). At the 600-second receipt's roughly 46 cycles/s, a
24-hour run holds about 16 MB of samples, so a 60-second checkpoint rewrites
roughly 23 GB over the run. Use 120 seconds on a slow disk; the cycle and
operation counters are checkpointed at the same interval, so a crash loses at
most one interval of latency samples.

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

`--resume` implies `--soak-only` and requires `--soak-dir`. `--soak-dir` and
`--segment-seconds` also imply `--soak-only`. Without `--resume`, a
`--soak-dir` run starts a new state file and cumulative clock, but it does not
clear an existing `soak.npz` or `soak-latencies.npy` in that directory; use a
fresh directory for a clean run.

### Segment mode for CI

`--segment-seconds` stops one invocation cleanly after a fixed active time,
leaving the target unmet. The exit code is 0 and the receipt says
`complete=false, reason=segment`. The next invocation resumes. This is how a
6-hour CI job can contribute to a 24-hour cumulative soak.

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

`verify_ok` is the final `MyceliumDB.verify()` result. A torn WAL tail from a
kill is recorded in `wal_repairs` and acknowledged before the final verify, so a
successful resume does not report a permanent `degraded` state.

## The soak is not the 10M gate

The 24-hour soak is 16-D and bounded by `--retain-cycles`; its working set is
tens of MB. The 10M gate is 128-D, memory-bound, and needs the native wheel.
They share the receipt discipline but not a host profile.

S3c already built 10M synthetic vectors with the then-published native wheel:
8 isolated key-hash shards, `flat`, compact, 0.994 recall@10, p50 1005 ms,
4.6 GB peak RSS, 1.85 GB snapshot, 832.7 s of shard build time. T211 recorded
the first true SIFT 10M probe, and T226 added the graph lane and larger IVF
lists; T228 completed the 24-hour soak gate on the chained GitHub-hosted
workflow (run `49800274737`): 86,400.048 s cumulative, 4,182,770 cycles,
403,635,305 operations, 0 errors, `verify_ok` true, p50 8.721 ms, p99
71.989 ms, and 242.6 MB peak RSS. Receipt `labs/data/t228_soak_24h.json`;
report `labs/reports/T228_SOAK_24H.md`. The runner supports
`--isolate-shards` (one subprocess per shard) and `--resume` (skip completed
shards and rebuild a partial one); see `docs/BENCHMARK.md` and
`labs/reports/S3_10M_NATIVE.md`. T165 repeated the 10M synthetic build on the
current release: recall 0.9940, p50 1005.65 ms, p99 1098.04 ms, 3.97 GB peak
RSS, and 845.7 s of shard build time (`labs/reports/T165_STREAM_030.md`).

The current native wheel covers Linux x86_64, Linux aarch64, macOS arm64, and
Windows x86_64. Build from source on the host (`docs/NATIVE.md`) only for older
releases or an unsupported platform. Pure Python is 13-16x slower on the 10M
build.

## Hosts

The 24-hour soak is small; it needs a host that stays up, not a large one. The
10M gate is the memory-heavy run: the non-streaming 1M SIFT peak was 10.4 GB,
and the 10M synthetic streaming build peaked at 4.6 GB with 1.4 GB per shard
worker. Use a 16-24 GB host for the 10M SIFT gate and set `--max-rss-mb` below
the host limit; a budget failure writes a receipt instead of an OOM kill.

GitHub Actions:

- Standard GitHub-hosted runners are free for public repositories, but **each
  job is capped at 6 hours**. A single 24-hour job is terminated at 6 hours.
- Self-hosted runners have a **5-day** job cap and consume no Actions minutes.
- The practical free patterns are:
  1. Five chained 5.5-hour GitHub-hosted jobs with `--segment-seconds 19800`,
     `--resume`, and an artifact carrying `/tmp/soak` between jobs. Public-repo
     minutes are free. Artifact storage on the Free plan is 500 MB; the bounded
     soak directory is far smaller.
  2. A self-hosted runner on a free Oracle Cloud **Ampere A1** VM. A1 is the
     Arm-based Ampere Altra shape: up to 4 OCPU and 24 GB RAM in the Always Free
     tier, subject to regional capacity. One 24-hour job fits the 5-day cap.
     For the 10M gate, install the published Linux aarch64
     `mycelium-db-native` wheel on the VM.
  3. Run the soak directly on that VM with systemd or `nohup`. This avoids
     ephemeral runners and artifact handoff, and is the most reliable option.

The 10M gate is a different shape: one long build/search job, not 5.5-hour
soak segments. The synthetic 10M build took 832.7 s of shard time on 4 cores;
the true SIFT 10M probe took 852.7 s of shard build time plus 370.9 s warm on
a 4-core, 15.6 GB host (T211). Use the self-hosted A1 or another durable host,
and budget 16-24 GB RAM.

The chained workflow is committed as `.github/workflows/soak.yml`; each
segment calls `.github/workflows/soak-segment.yml`. Five explicit jobs use
`needs` for hard ordering, upload `soak-state-N`, and the next job downloads
`soak-state-(N-1)` and resumes. The final job uploads `soak-24h-receipt` and
fails unless `complete` is true with no soak errors.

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
60.098 s cumulative with zero errors; receipt
`labs/data/t227_soak_smoke.json`. Run `49800274737` completed the real 24-hour
gate with `complete=true`, 4,182,770 cycles, 403,635,305 operations, 0 errors,
and `verify_ok` true; receipt `labs/data/t228_soak_24h.json`. Watch it with
`gh run list --workflow soak.yml` and `gh run watch <run-id>`. Download the
final receipt with `gh run download <run-id> -n soak-24h-receipt`.

The 16-D soak's working set is tens of MB; 512 MB is a generous guard. The
16-24 GB figure in the host section is for the 10M SIFT build, not this soak.
A larger `--max-rss-mb` does not reserve memory; it is only an abort threshold.

Do not run the 24-hour gate in the development sandbox. It is also not the right
host for the 10M build; see `labs/PRD_SCALE.md` and `labs/reports/T121_MEMORY.md`.
