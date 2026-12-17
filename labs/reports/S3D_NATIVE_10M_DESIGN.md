# S3d: native-wheel 10M design

Date: 2026-12-12. Status: design record. Option A is implemented by
`S3E_AARCH64_WHEEL.md`, and S3F implements the explicit `sift10m` corpus label
and HDF5 preflight. True SIFT 10M was later measured on a 4-core sandbox
(T211/T226/T229); a durable-host execution remains pending. Do not run the 10M
gate in the agent sandbox.

Scope: the SIFT 10M gate on a durable host with `mycelium-db-native`, and the
Linux aarch64 wheel gap that blocks the cheapest host option. S3c already
proved a synthetic 10M build; this document covers the missing corpus, host,
and platform work.

## What S3c proved

`labs/reports/S3_10M_NATIVE.md` built 10M synthetic 128D vectors on a 4-core
runtime with the published `mycelium-db-native==0.2.0` wheel:

| Metric | Value |
| --- | ---: |
| Shards | 8 key-hash |
| Index | `flat` |
| Recall@10 | 0.9940 |
| p50 / p99 | 1005 / 1133 ms |
| QPS | 0.93 |
| Peak RSS | 4.6 GB |
| Snapshot | 1.85 GB (185 B/vector) |
| Shard build | 832.7 s (13.9 min) |
| Worker peak | about 1.4 GB per 1.25M shard |

A matched 20k run was 22.7 s pure versus 1.39 s native (16.4x build). The native
wheel is the difference between a practical build and an extrapolated 3.2-hour
pure-Python build.

## The gap: Linux aarch64

At this design point the published wheel matrix was Linux x86_64, macOS
arm64, and Windows x86_64; there was no Linux aarch64 wheel. That was a product
gap, not just a benchmark inconvenience: Oracle Cloud A1 (Ampere Altra), AWS
Graviton, and Ampere-based bare metal are the cheapest durable hosts, and they
are all aarch64. The 0.3.0 release adds the Linux aarch64 wheel.

Pure Python still works on aarch64. It is the wrong path for the 10M gate:
S3c's 20k matched run puts it 16.4x behind native on the build, and the 10M
build is already the long pole.

### Option A: publish Linux aarch64 from CI

Status: implemented by `S3E_AARCH64_WHEEL.md`.

Add the Arm runner to both the test matrix and the release matrix:

```yaml
# .github/workflows/test.yml
native-wheel-matrix:
  strategy:
    matrix:
      os: [ubuntu-latest, ubuntu-24.04-arm, macos-latest, windows-latest]

native-python-arm:
  runs-on: ubuntu-24.04-arm
  # same steps as native-python: rustup, maturin build, pip install,
  # MYCELIUM_NATIVE=on tests/test_native_bridge.py, MYCELIUM_NATIVE=auto pytest
```

```yaml
# .github/workflows/release.yml
native-wheels:
  strategy:
    matrix:
      os: [ubuntu-latest, ubuntu-24.04-arm, macos-latest, windows-latest]
```

`maturin-action` with `manylinux: auto` builds the runner architecture, so the
Arm entry produces an aarch64 manylinux wheel without a cross toolchain. The
artifact name becomes `native-wheels-ubuntu-24.04-arm`; the upload step in
`docs/PUBLISHING.md` already globs `native-wheels-*/*.whl`, but its download
list must add the new artifact.

Checks before merging:

- The wheel tag is an aarch64 manylinux tag, for example
  `mycelium_db_native-0.2.0-cp311-abi3-manylinux_2_28_aarch64.whl`.
- `MYCELIUM_NATIVE=on` and `shadow` pass `tests/test_native_bridge.py` on the
  Arm runner.
- The release dry run uploads four native wheel artifacts and still skips
  publish jobs.
- Public-repo Arm runner availability and minute policy are confirmed; if the
  hosted label is unavailable, use a self-hosted A1 runner instead.

This is the preferred option because it closes the gap for every user, not only
this benchmark.

### Option B: build on the host

If CI cannot run aarch64 yet, build the wheel natively on the durable host:

```bash
python -m pip install maturin
python -m maturin build --release \
  --manifest-path crates/mycelium-core/Cargo.toml --out dist
pip install dist/*.whl
```

Verify parity before the 10M run:

```bash
MYCELIUM_NATIVE=shadow python -m pytest -q tests/test_native_bridge.py
```

This unblocks the gate but leaves the published-package gap open. Treat it as a
temporary path, not the end state.

## Corpus and receipt correctness

The SIFT 10M corpus data is not in the repository. `experiments/corpora.json`
records the `sift10m` source, license, SHA-256, and split. The runner expects a
10M-row HDF5 with a `train` dataset of shape `(10000000, 128)`, a `test`
dataset, and optionally `neighbors` for the exact ground truth.

There was a labeling bug before the gate: `experiments/stream_scale.py`
hardcoded the corpus name to `sift1m` whenever `count == len(train)`. A 10M
HDF5 would therefore produce a receipt that says `sift1m`, which is false and
would poison the scale contract. Status: fixed by `S3F_CORPUS_LABEL.md`.

The runner now accepts:

```text
--corpus {synthetic,sift1m,sift10m}
```

and sets `corpus.name` from it. Keep `subset: true` when `count < full`. The
preflight checks the HDF5 `train`/`test` dimensions, query count, and
`neighbors` shape before any shard is built. The receipt carries the file
SHA-256, row count, dimension, and shard/index configuration.

## Host sizing

| Resource | Estimate |
| --- | --- |
| Raw corpus | 10M x 128 x 4 B = 5.12 GB, plus HDF5 overhead |
| Build root | corpus copy plus 8 shard files; budget 15-25 GB free |
| Snapshot | about 1.85 GB synthetic; SIFT should be in the same range |
| Search RSS | 4.6 GB synthetic; budget 6-8 GB |
| Build RSS | about 1.4 GB per 1.25M shard with `--isolate-shards` |
| Host RAM | 16-24 GB; 24 GB gives headroom for the corpus, workers, and search |
| Build time | 832.7 s synthetic on 4 cores; SIFT 10M similar, longer if the corpus is cold |
| Query time | flat p50 about 1 s; this is a baseline, not a service SLO |

Use `--isolate-shards` so RSS is released between shards. Use `--resume` so a
restart skips completed shards and rebuilds only a partial one. Set
`--max-rss-mb` below the host limit so a budget failure writes a receipt
instead of an OOM kill.

## Proposed command

```bash
MYCELIUM_NATIVE=on python -m experiments.stream_scale \
  --corpus sift10m --data-dir /data/sift-10m.hdf5 --count 10000000 --dim 128 \
  --queries 100 --k 10 --shards 8 --index flat --batch 5000 --compact \
  --max-rss-mb 16000 --isolate-shards --resume \
  --root /data/stream-10m-sift --out labs/data/stream_10m_sift.json
```

`--corpus sift10m` ships from S3F. Do not run a 10M HDF5 through
`--corpus sift1m` and accept the mislabeled receipt.

Start with `flat` for an exact-recall baseline. The query path is the next
bottleneck: once the build is measured, compare `e8ivf` with a recorded
`nprobe` and the same host and corpus. Do not mix index changes into the first
10M receipt.

## Verification

1. Validate the receipt with
   `python experiments/scale_contract.py validate labs/data/stream_10m_sift.json`.
2. Confirm the receipt records corpus name, SHA-256, count, dimension, shards,
   index, nprobe, recall@10, p50/p95/p99, QPS, peak RSS, snapshot bytes,
   bytes/vector, `build_s`, `build_wall_s`, `resumed`, and `isolate_shards`.
3. Re-run with `--resume` and confirm completed shards are skipped and
   `build_s` is preserved; a resumed search pass may report a near-zero
   `build_wall_s`, which is expected.
4. Run `MYCELIUM_NATIVE=shadow` on a 20k subset and compare bytes and float
   bits before trusting the full run.
5. Run a low `--max-rss-mb` negative case and confirm a failure receipt rather
   than an OOM kill.

## Work plan

1. Done (S3E): add Linux aarch64 to `test.yml` and `release.yml`; publish the
   wheel.
2. Done (S3F): add the explicit 10M corpus name to `stream_scale.py` and its
   test.
3. Record the 10M SIFT source, license, and SHA-256 in `experiments/corpora.json`
   (done; T211 used the sandbox corpus).
4. Run the 10M SIFT build/search on a 16-24 GB durable host with the native
   wheel and validate the receipt. T211/T226/T229 ran on a 4-core sandbox; the
   durable-host repeat remains open.
5. Compare `flat` with one `e8ivf` configuration on the same host and corpus.
   Sandbox profiles exist (T211/T226/T229); the durable-host comparison remains
   open.
6. Keep the 24-hour soak separate; it is S5 and it is low-memory. T227 adds the
   chained workflow and T228 is the in-progress run.

## Risks and open questions

- A 10M SIFT HDF5 is large and may have a different license or schema; confirm
  both before committing a receipt.
- GitHub-hosted aarch64 runners may not be available on every plan or region;
  a self-hosted A1 runner is the fallback.
- `manylinux` compatibility differs between Oracle Linux, Ubuntu, and Debian;
  build on the oldest supported image and verify on the target.
- Flat search at about 1 s p50 is a build/memory baseline, not a production
  SLO. The query path is S4/S6 work.
- Do not run the 10M gate in the agent sandbox. It is a durable-host job.

## Definition of done

- A Linux aarch64 `mycelium-db-native` wheel is published, or the host builds
  and installs it reproducibly.
- A 10M SIFT receipt validates against `mycelium-scale-run@1` and records
  recall, latency, RSS, snapshot bytes, and bytes/vector.
- The receipt says `sift10m`, not `sift1m`, and carries the corpus SHA-256.
- The docs in `docs/NATIVE.md`, `docs/BENCHMARK.md`, `docs/SOAK.md`, and
  `labs/PRD_SCALE.md` match the measured platform and host facts.
- The 24-hour soak remains a separate gate with its own host.
