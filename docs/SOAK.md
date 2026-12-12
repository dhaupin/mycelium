# Long soak runbook

The S5 soak is the bounded put/get/search/delete loop in
`experiments/reliability.py`. The short slice is a smoke test. The 24-hour gate
needs a persistent directory, checkpoints, and bounded key retention.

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

Each checkpoint rewrites the latency samples as `soak-latencies.npy`. At the
measured ~80 cycles/s a 24-hour run holds about 55 MB of samples, so a
60-second checkpoint writes roughly 79 GB over the run. Use 120 seconds on a
slow disk; the cycle and operation counters are checkpointed at the same
interval, so a crash loses at most one interval of latency samples.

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
  --max-rss-mb 12000 \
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
  --max-rss-mb 12000 \
  --retain-cycles 100 \
  --checkpoint-interval 60 \
  --out labs/data/s5_soak_24h.json
```

`--resume` implies `--soak-only` and requires `--soak-dir`. `--soak-dir` and
`--segment-seconds` also imply `--soak-only`. Without `--resume`, a
`--soak-dir` run starts a fresh soak and overwrites the prior state.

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

## Hosts

The 1M SIFT run peaked at 10.4 GB RSS. Use a host with 24 GB or more for the
24-hour soak; `--max-rss-mb 12000` stops cleanly with a failure receipt instead
of an OOM kill.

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
  3. Run the soak directly on that VM with systemd or `nohup`. This avoids
     ephemeral runners and artifact handoff, and is the most reliable option.

A GitHub-hosted matrix sketch:

```yaml
name: soak-24h
on: workflow_dispatch
jobs:
  soak:
    runs-on: ubuntu-latest
    timeout-minutes: 350
    strategy:
      max-parallel: 1
      matrix:
        segment: [1, 2, 3, 4, 5]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"
      - run: pip install -e .
      - uses: actions/download-artifact@v4
        continue-on-error: true
        with:
          name: soak-state-${{ matrix.segment - 1 }}
          path: /tmp/soak
      - run: |
          python -m experiments.reliability --soak-only --soak-dir /tmp/soak \
            --soak-seconds 86400 --segment-seconds 19800 \
            --retain-cycles 100 --checkpoint-interval 60 \
            --max-rss-mb 12000 --out /tmp/soak/receipt.json
      - uses: actions/upload-artifact@v4
        with:
          name: soak-state-${{ matrix.segment }}
          path: /tmp/soak
```

Matrix order with `max-parallel: 1` is the practical pattern. If you need a hard
ordering guarantee, use five explicit jobs with `needs` and the same artifact
handoff.

Do not run the 24-hour gate in the development sandbox. It is also not the right
host for the 10M build; see `labs/PRD_SCALE.md` and `labs/reports/T121_MEMORY.md`.
