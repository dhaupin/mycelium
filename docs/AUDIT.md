---
permalink: audit
layout: default
title: "Community audit ladder"
description: "Run a Mycelium soak or scale audit on your own hardware and publish a reproducible receipt."
---

# Community audit ladder

Mycelium results depend on the host. This page gives every level a fixed command,
a durable working directory, and a receipt that another person can inspect.

The runner lives at [`scripts/ops/audit.py`](https://github.com/dhaupin/mycelium/blob/main/scripts/ops/audit.py).
It wraps the existing S5 reliability and S0 scale harnesses; it does not
change the database defaults. The 24-hour soak and the 1M scale profile are
opt-in runs, never the default `mycelium init` behavior.

## Pick a level

The commands below use `python scripts/ops/audit.py`.

| Level | Command | Active target | Best for |
| --- | --- | --- | --- |
| Smoke | `audit.py soak --level smoke` | 60 s | A laptop, a small VM, or a first contribution |
| Short | `audit.py soak --level 1h` | 1 h | A normal workstation or small VM |
| Standard | `audit.py soak --level 6h` | 6 h | A CI segment or a self-hosted runner |
| Full | `audit.py soak --level 24h` | 24 h | A durable host with checkpoint/resume |
| Scale 100k | `audit.py scale --profile sift100k --data-dir FILE` | minutes | The first real-corpus regression |
| Scale 1M | `audit.py scale --profile sift1m --data-dir FILE` | tens of minutes | The full SIFT1M public profile |
| Synthetic | `audit.py scale --profile synthetic100k` | minutes | No dataset required; CI smoke |

The 10M gate is separate. It is memory-bound and uses
[`experiments/stream_scale.py`](https://github.com/dhaupin/mycelium/blob/main/experiments/stream_scale.py);
see [Benchmark contract](/mycelium/benchmark#streaming-10m-runner-s3).

## Quick start

```bash
git clone https://github.com/dhaupin/mycelium.git
cd mycelium
python3 -m venv .venv
. .venv/bin/activate
pip install -e .

python scripts/ops/audit.py doctor
python scripts/ops/audit.py soak --level smoke
```

The default work directory is `~/.local/share/mycelium/audit`. It holds the
soak state, database files, raw receipts, and an `*.audit.json` host envelope.
Use `--work-dir` before the subcommand to put it on a durable volume:

```bash
python scripts/ops/audit.py --work-dir /srv/mycelium/audit soak --level 24h
```

Do not use `/tmp` for a long run. It may be cleared by a reboot, a container
restart, or a CI job boundary. The runner deliberately defaults away from it.

### SIFT 100k and 1M

Fetch the SIFT HDF5 once and keep the hash in the receipt:

```bash
python scripts/ops/audit.py scale \
  --profile sift100k \
  --data-dir /data/sift-128-euclidean.hdf5
python scripts/ops/audit.py scale \
  --profile sift1m \
  --data-dir /data/sift-128-euclidean.hdf5
```

`sift100k` uses the first 100,000 base vectors and recomputes exact truth. It
is a regression profile, not a claim about the full corpus. `sift1m` uses the
whole file and the corpus neighbors. Both write a
`mycelium-scale-run@1` receipt plus a `mycelium-audit@1` envelope.

The checked-in wrappers keep the same commands short:

```bash
MYCELIUM_SIFT_DATA=/data/sift-128-euclidean.hdf5 scripts/ops/scale-sift-100k.sh
MYCELIUM_SIFT_DATA=/data/sift-128-euclidean.hdf5 scripts/ops/scale-sift-1m.sh
MYCELIUM_AUDIT_DIR=/srv/mycelium/audit scripts/ops/soak-24h.sh
```

For a local long runner, `scripts/ops/soak-24h.sh` resumes by default and keeps
state under `MYCELIUM_AUDIT_DIR`. A systemd unit can run the same command; use
`Restart=on-failure` and a durable `WorkingDirectory` rather than a temporary
directory.

### Runner recipes

Laptop or workstation, one terminal:

```bash
mkdir -p ~/mycelium-audit
nohup python scripts/ops/audit.py --work-dir ~/mycelium-audit \
  soak --level 24h --resume > ~/mycelium-audit/soak.log 2>&1 &
```

Self-hosted server, systemd:

```ini
[Unit]
Description=Mycelium 24-hour soak audit
After=network.target

[Service]
Type=simple
User=mycelium
WorkingDirectory=/opt/mycelium
Environment=MYCELIUM_AUDIT_DIR=/var/lib/mycelium/audit
ExecStart=/opt/mycelium/scripts/ops/soak-24h.sh
Restart=on-failure
RestartSec=30

[Install]
WantedBy=multi-user.target
```

CI segment: run the 6-hour segment command from
[Resume and segmented runs](#resume-and-segmented-runs) in a self-hosted job
and publish the raw receipt plus the `.audit.json` envelope as artifacts. A
job that stops after `--segment-seconds` reports `reason=segment`; a later
job with `--resume` continues the same cumulative clock.

## Resume and segmented runs

A 24-hour target is cumulative active time. A reboot or a CI job boundary does
not discard progress:

```bash
python scripts/ops/audit.py --work-dir /srv/mycelium/audit \
  soak --level 24h --resume
```

A six-hour CI job can contribute one segment:

```bash
python scripts/ops/audit.py --work-dir /srv/mycelium/audit \
  soak --level 24h --segment-seconds 19800 --resume
```

The receipt reports `complete=false, reason=segment` for a segment and
`complete=true` only when the cumulative target is reached. See the
[long soak runbook](/mycelium/soak) for the checkpoint and retention details.

## Opt in to lane solves while you test

The soak is a reliability run; the lane worker is the existing data-only
solver. They can share one community audit. Add `--solve-jobs` to run solves
after the soak target, or run solves on their own:

```bash
python scripts/ops/audit.py solve --jobs 20
python scripts/ops/audit.py soak --level smoke --solve-jobs 20
```

Each job runs `experiments/lane_worker` on the fixed 128-sample, 64-D corpus
and writes a `mycelium-lane-submission@1` payload plus a
`mycelium-audit@1` solve envelope. Nothing is uploaded and the worker never
executes a submitted command. The solve envelope records measured
solves/hour and a conservative day estimate; the parallel estimate is an
upper bound from CPU count, not a measured run.

On the reference 4-core sandbox, two sequential solves took 0.57 s, or about
12,600 solves/hour. A 24-hour soak plus 100 solves adds under a minute of work.
The marginal cost is electricity on hardware you already own; there is no
cloud bill and no network traffic.

`--solve-jobs` runs after the soak target so the reliability receipt is not
contaminated by CPU contention. If you want to run solves in another terminal
while your soak is held, that is allowed, but treat the soak latency as a
shared-host measurement rather than a quiet-host one.

A solve adds a measured lane point to the community frontier. It is evidence
toward better recall, throughput, and bytes per code; it is not a promise of
100% recall by itself.

## Reference receipts

The committed reference runs are in
[`labs/data/audit/`](https://github.com/dhaupin/mycelium/tree/main/labs/data/audit).
On the 4-core reference host, SIFT 100k measured 0.998492 recall@10 at p50
1.00 ms / p99 1.30 ms and 976 QPS; SIFT 1M measured 0.998995 recall@10 at p50
5.85 ms / p99 8.15 ms, 170 QPS, and 4,815.8 MB RSS. These are receipts for one
host, not universal performance claims.

## Host notes

- The soak is small: 16-D vectors and a bounded key space. A laptop, a small
  Arm VM, or a free-tier instance is enough. Do not assume phone support for the
  Python soak; the browser lab has separate device caveats.
- The SIFT 100k profile is the friendly real-corpus run.
- The SIFT 1M profile wants roughly 8-16 GB RAM for the Python path. Use a
  16 GB host or the native wheel; set `--max-rss-mb` below the host limit so a
  budget failure writes a receipt instead of an OOM kill.
- A 24-hour process needs a host that stays up. A self-hosted runner, a small
  cloud VM, or a home server is a better fit than an ephemeral sandbox.
- Run the same level on more than one machine when you can. One receipt is
  evidence for one host, not a universal performance claim.

## Publish a receipt

The runner never uploads anything. To contribute:

1. Keep the raw runner receipt, for example
   `~/.local/share/mycelium/audit/receipts/soak-smoke.json`.
2. Keep the matching `soak-smoke.audit.json` envelope.
3. Open an issue or pull request with both files, or attach them to a release
   discussion.
4. Do not include secrets, private vectors, customer payloads, or a full user
   agent. The envelope records host class and Python version, not credentials.

The `/hobbyist`, `/developer`, and `/agent` pages link to this ladder. The same
steps work for a first smoke run and a full community audit; no separate
benchmark setup is required.

## Related

- [Long soak runbook](/mycelium/soak)
- [Benchmark contract](/mycelium/benchmark)
- [Scale and reliability plan](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_SCALE.md)
- [S5 reliability report](https://github.com/dhaupin/mycelium/blob/main/labs/reports/S5_RELIABILITY.md)
