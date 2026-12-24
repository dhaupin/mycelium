# T379-PERF-4FKEJ: stale-baseline guard with provenance

## Scope

The search-perf scale gate now records and checks how a baseline receipt was
produced, so an old baseline cannot silently compare against changed code,
corpus, or planner config.

## What changed

- `experiments/search_perf.py` adds a `provenance` block with schema
  `mycelium-search-perf-provenance@1`:
  - recorded git commit and dirty flag;
  - harness version and corpus hash;
  - normalized result-affecting config (corpus fields, benchmark fields,
    runtime native mode);
  - explicit source fingerprint over sorted repo-relative paths and sha256
    digests: `experiments/scale_run.py`, `experiments/search_perf.py`,
    `mycelium/db.py`, `mycelium/store/codecs.py`,
    `mycelium/store/e8_index.py`, `mycelium/store/ivf.py`,
    `mycelium/store/kv.py`, `mycelium/store/l2.py`,
    `mycelium/store/lane_spec.py`, `mycelium/store/native.py`, and
    `mycelium/store/packed.py`.
  - `source_fingerprint(root)` recomputes the same fingerprint for any tree.
- `experiments/search_gate.py` validates both receipts and fails closed with
  exit 2 (`GateError`) for:
  - missing or invalid provenance;
  - invalid or non-ancestor baseline/candidate commit in a git repo;
  - corpus hash mismatch;
  - result-affecting config mismatch;
  - chosen plan mismatch under `--require-same-plan`;
  - source fingerprint drift from the current tree, naming the changed source
    files and printing the baseline regeneration command.
  Git ancestry uses `git merge-base --is-ancestor`; the check is skipped only
  when the checked tree has no `.git`, while commit format, config, corpus
  hash, and fingerprints are still enforced.
- `.github/workflows/scale-gate.yml` checks out with `fetch-depth: 0` so the
  baseline commit is present for the ancestry check, and passes
  `--require-same-plan` to the search gate. All actions remain pinned and
  permissions stay read-only.
- `labs/data/search_perf_baseline_20k.json` was regenerated with the new
  provenance using the scale-gate synthetic 20k corpus/config and the pinned
  baseline plan (`MYCELIUM_NATIVE=off`). Chosen plan stays
  `{kind: fixed, nprobe: 2, candidates: 50}`; recall@10 0.982,
  bytes/query 12,800, source fingerprint
  `0560bd99e611b6fee60b4a9e0f5d03cfc95f36f390f405b6c17ae98f78fd6fa2`.
  The baseline was regenerated after the T382 store changes, with p99 0.791 ms
  and 1,691.6 QPS on the sandbox runner (a noisy shared host; the gate allows
  the shared-runner timing bands). The receipt records base commit `99a07ce2`
  and `git_dirty: true`, because it was generated in the shared working tree
  before integration. The tree fingerprint, corpus hash, config, and plan are
  the enforced checks.

## Regeneration command

If a fingerprinted source file changes after this baseline, rerun:

```bash
MYCELIUM_NATIVE=off python -m experiments.search_perf \
  --corpus synthetic --count 20000 --dim 64 --queries 50 \
  --matrix quick --path /tmp/search-perf.npz \
  --pin-baseline-plan labs/data/search_perf_baseline_20k.json \
  --out /tmp/search-perf-baseline.json && \
cp /tmp/search-perf-baseline.json labs/data/search_perf_baseline_20k.json
```

## Checks run

- `python3 -m pytest -q tests/test_search_perf.py tests/test_search_gate.py
  tests/test_scale_gate.py` -> **31 passed in 0.92s**.
- Fresh 20k search candidate generated with the scale-gate command, then
  `experiments.search_gate --require-same-plan` against the regenerated
  baseline -> exit 0, `ok: true`, `plan_changed: false`, all four metric
  checks passed.
- Workflow YAML parses; `git diff --check` clean; baseline schema and source
  fingerprint matched the current tree at check time.

## Limits

- The GitHub Actions workflow itself was not run live; local checks cover the
  script and workflow text.
- The baseline was generated before the final integration commit (dirty/base
  commit noted above). If concurrent work changes any listed source file
  after this report, the gate will fail closed and the command above must be
  rerun before pushing the integrated tree.
