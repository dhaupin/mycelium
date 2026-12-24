# T349 / T358-T365 - codec discovery buildout 1-9

**Status:** built on branch `freebuff/codec-followups`; committed for review in
PR #234 against `staging`. Branch base `origin/staging` at `b41725f2`; the
branch also merges the remote SQL/visual-baseline commits (follow-ups 1-8
content at `82d55603`/`7065ef85`).

**PRD:** [../PRD_CODEC_DISCOVERY.md](../PRD_CODEC_DISCOVERY.md).
**Related evidence:** [T341_CODEC_DISCOVERY_FOLLOWUPS.md](T341_CODEC_DISCOVERY_FOLLOWUPS.md),
`labs/data/codec_candidates.json`, `labs/data/T361_arena_transforms.json`.

Follow-up 9 from the earlier round (community seats and ballots) stays blocked.
No seats, aliases, ballots, votes, or promotion decisions were invented or
changed.

## Task table

| Task | Work | Evidence |
| --- | --- | --- |
| T349-CORE-1VJDB | Base-install public holdout pack with pinned hashes and frozen splits | `mycelium/data/holdout/`, `mycelium/lane_lab.py`, `pyproject.toml`, `tests/test_lane_holdout.py` |
| T358-CORE-P4F1F | Multi-split measurement rigor with standard deviation, 95% CI, work counters | `mycelium/lane_lab.py`, `tests/test_lane_holdout.py` |
| T359-CORE-24W72 | Store-backed `lane bench --backend store` for flat, exact, IVF, graph | `mycelium/lane_store.py`, `mycelium/cli.py`, `tests/test_lane_store_backend.py` |
| T360-SITE-Q6WNN | Verified candidate ledger and generated Pareto board | `scripts/codec_ledger.py`, `labs/data/codec_candidates.json`, `web/public/data/codec_candidates.json`, `web/src/pages/Lanes.jsx`, `tests/test_codec_ledger.py`, `tests/test_lanes_ledger.py` |
| T361-SITE-7NNCD | Reviewed transform and fit allowlist measured on real holdouts | `mycelium/store/transforms.py`, `mycelium/store/algo_registry.py`, `experiments/algo_arena.py`, `schemas/algo_submission.schema.json`, `labs/data/T361_arena_transforms.json`, `tests/test_arena_transforms.py` |
| T362-CLI-EVGPG | One-command codec pilot gate with working scaffold | `scripts/codec_scaffold.py`, `scripts/check_codec_pilot.py`, `scripts/codec_pilot_node.mjs`, `tests/test_codec_scaffold.py`, `tests/test_codec_pilot.py` |
| T363-WEB-JDQ7F | Local-data mode in `/lab` with limits, hashes, and local-only evidence | `web/public/js/lane-local-data.mjs`, `web/public/js/lane-corpus.mjs`, `web/src/pages/Lab.jsx`, `tests/lane_local_data.test.mjs` |
| T364-CORE-AGMFK | Adaptive verified-candidate bridge and opt-in first-compact manifest record | `mycelium/lane_select.py`, `mycelium/db.py`, `mycelium/store/kv.py`, `mycelium/cli.py`, `tests/test_lane_select_bridge.py` |
| T365-DOCS-T006K | Community intake hardening and negative-result intake | `scripts/validate_issue.py`, `scripts/check_issue_actions.py`, `.github/workflows/validate-issue*.yml`, `.github/ISSUE_TEMPLATE/negative_result.md`, `schemas/negative_result.schema.json`, `tests/test_issue_validation.py`, `tests/test_issue_workflow.py` |

## 1. Base-install public holdouts

Three small public UCI datasets are committed as package data under
`mycelium/data/holdout/`, with raw numeric features, zero-padding to lane
dimensions, no class labels, three deterministic frozen train/query splits each,
and CC BY 4.0 attribution in `ATTRIBUTION.md` and `manifest.json`:

| Profile | Dim | Rows | Train / query per split | Splits | Pinned dataset hash |
| --- | --- | --- | --- | --- | --- |
| `uci-iris-8` | 8 | 150 (4 features + 4 padding) | 100 / 50 | 3 (seeds 3601-3603) | `ea7b7e7c1bb651031526d0b17915887c2846f6aef1d91568e4a86a03783c460f` |
| `uci-wine-16` | 16 | 178 (13 + 3 padding) | 128 / 50 | 3 (seeds 3611-3613) | `46e0cb0ed236f484636c5040c68a715592554e7659d82f762743a63f59350917` |
| `uci-cancer-32` | 32 | 569 (30 + 2 padding) | 448 / 121 | 3 (seeds 3621-3623) | `2e887b6382ee2771654385dde8c082410550afddecf2108d88144c4e7f617334` |

These load without scikit-learn or network access. `manifest.json` is the single
metadata source for `HOLDOUT_SPECS` (including `dataset` and `source_url`). The
existing `digits-64` profile stays optional and unchanged, and `synthetic-64`
keeps its historical hash and metrics shape.

## 2. Measurement rigor

Real holdout submissions evaluate all three frozen splits and report mean,
sample standard deviation (`ddof=1`), and a 95% confidence interval for `mse`,
`self_hit`, and `recall_at_10` (`*_std`, `*_ci95_low`, `*_ci95_high`), plus
`split_count` and deterministic `candidates_scanned` / `bytes_read` counters.
`query_count` is the total across splits. Timing fields remain non-verifying.
The verifier reproduces and compares deterministic counters and spread fields;
tampering yields `measured` with a mismatch instead of `reproduced`.

## 3. Store-backed search profile

`mycelium/lane_store.py` writes transformed fit vectors to a temporary compact
store and searches through the real store path:

- `flat`: decoded store codes (`source="codes"`);
- `exact`: flat raw-vector exact search;
- `ivf`: store `e8ivf` for E8 kernels or `ivf` for D4 with exact rerank;
- `graph`: real graph index with exact rerank, fail-closed with faiss guidance
  when the optional graph dependency is absent.

`mycelium lane bench ... --backend store` records `bench_backend: "store"` and
verifies through the same path. The compute backend keeps its flat/exact-only
fail-closed behavior. Local environment has no faiss, so the graph pass path
was conditional/skipped while the fail-closed behavior was tested.

## 4. Verified candidate ledger and Pareto board

`python scripts/codec_ledger.py build <files-or-dir>` reads submission JSON as
data only (size and strict-JSON limits, never executes `command`), re-verifies
with `lane_lab.verify_submission`, keeps only `reproduced` rows, deduplicates
by spec/profile/hash/backend/search, sorts deterministically, and writes:

- `labs/data/codec_candidates.json` (and byte-identical
  `web/public/data/codec_candidates.json`), schema
  `mycelium-codec-candidates@1`;
- `rows` with `verified_status: "reproduced"` and
  `promotion_status: "not-promoted"`;
- a Pareto frontier per corpus profile and backend;
- a summary count block.

The committed ledger has 13 accepted rows, 0 rejected, 0 duplicates: 6 compute
and 7 store rows across `uci-iris-8` (4), `uci-wine-16` (4), and
`uci-cancer-32` (5). Ledger rows omit wall-clock timing fields (`fit_ms`,
`encode_ms`, `decode_ms`, `search_ms`) and are written with mode 0644. The
`/lanes` page renders the compact "Verified candidate ledger" row list and
"Pareto frontier" line with a clear not-promoted / no-upload note. A 13-row
ledger generated from real submissions produces 13 non-dominated rows under
the three objectives (bytes, MSE, recall) per profile/backend group.

Commands used:

```bash
mycelium lane bench <lane> --profile <uci-profile> --backend store \
  --submitter community-ledger --output /tmp/ledger-inputs/<file>.json
python scripts/codec_ledger.py build /tmp/ledger-inputs \
  --out labs/data/codec_candidates.json \
  --web-out web/public/data/codec_candidates.json --strict
python scripts/codec_ledger.py check --ledger labs/data/codec_candidates.json
```

## 5. Reviewed transforms and fits

Arena-only allowlist (portable `LaneSpec` keeps `identity`/`hadamard` only):

- transforms: `identity`, `hadamard`, seeded `orthogonal`, seeded `permutation`,
  lazy-SciPy `dct` (`identity` and `dct` require seed 0);
- fits: `per-block-center-scale`, `coordinate-standardize`,
  `global-standardize`, `per-block-standardize`, all learned from the fit split
  only.

Real-corpus evidence in `labs/data/T361_arena_transforms.json` (packed D4 bits=6;
UCI rows use all three frozen splits, 64D digits uses the quick arena corpus):

| Corpus | Base recall@10 | orthogonal | permutation | dct | coordinate-standardize |
| --- | --- | --- | --- | --- | --- |
| UCI Iris (6 B) | 0.9380 | 0.9620 | 0.9433 | 0.9600 | 0.9520 |
| UCI Wine (12 B) | 0.7993 | 0.9373 | 0.8393 | 0.9560 | 0.9613 |
| UCI Cancer (24 B) | 0.4694 | 0.7515 | 0.4309 | 0.6840 | 0.9058 |

`global-standardize` and `per-block-standardize` were near base for this codec
because its own per-block affine fit absorbs uniform/block affine scaling; the
result was recorded without flattering edits. On the 64D digits quick arena,
base recall@10 was 0.9400, DCT 0.9675, orthogonal 0.9575, permutation 0.9575,
coordinate-standardize 0.9525, per-block-standardize 0.9550.

## 6. One-command codec pilot gate

`python scripts/codec_scaffold.py --codec-id demo-lattice --dim-multiple 8 --out /tmp/pilot-demo`
now writes a working deterministic scalar-int8 package (`python_codec.py`,
`node_adapter.mjs`, starter tests, real `golden.json`, README) with no TODO
placeholders. `python scripts/check_codec_pilot.py --package /tmp/pilot-demo --json`
checks package containment/files, Python `validate_codec()` contract, starter
tests without skips, golden fixture integrity, Python/Node parity, adversarial
fail-closed cases, registry compatibility without mutation, README/docs, and
optional committed parity. It fails closed on tampered goldens, bad dimensions,
non-finite inputs, wrong widths, broken adapters, and registry mismatches.
`scripts/check_codec_parity.py --all --json` still passes all 27 committed
cases (216 checks).

## 7. Local-data mode in `/lab`

`web/public/js/lane-local-data.mjs` parses JSON arrays, `{vectors: ...}`, JSONL
rows, and numeric CSV with strict finite/rectangular validation and limits:
8 MiB file, 5,000 rows, 768 dimensions, 128 MiB estimated working memory.
`splitLocalCorpus` is deterministic and disjoint; hashes are SHA-256 over
little-endian float32 bytes. Results use schema
`mycelium-local-lane-result@1` with `evidence: "local"`,
`verification: "local-only"`, data/corpus hashes, split metadata, and metrics.
The result contains no input rows and is never uploaded or persisted.

`Lab.jsx` exposes the local file picker, consent checkbox, local run,
status/result line, local-only warning, and JSON download. It runs the fixed
default E8 6+5 lane with a deterministic seed 41 / 25% query split; optional
lane, transform, seed, search, and pre-run preview controls were removed to keep
the UI small. Existing fixed/custom lab flows and pinned hashes are unchanged.

## 8. Adaptive lane selection bridge

`LaneSelector.from_verified_candidates(...)`, `recommend_verified(...)`, and
`select_verified(...)` read verified real/public-holdout ledger rows only
(synthetic-fixed, unverified, low-recall, bad-hash, and mismatched-dimension
rows are ignored), ranking by lowest bytes, then highest recall, lowest MSE,
and deterministic spec/lane tie-breakers. `mycelium lane-recommend --verified`
uses this path.

`MyceliumDB.compact(select_lane=True, ...)` / `mycelium init --select-lane` opt
in on a new collection; the standalone `mycelium compact --select-lane` flags and
handler were removed, while programmatic `db.compact(select_lane=True)` remains.
Selection filters to lanes the compact store can apply
(`compact_compatible=True`), records `candidate_unsupported` if only an
incompatible candidate exists, and applies settings through
`store.apply_compact_lane(...)` after `make_codec` validation. It records one
`mycelium-lane-selection@1` manifest entry under
`meta["compact"]["lane_selection"]` with `applied`, `selected_lane`, `reason`,
candidate profile/hash/evidence, `dim`, `min_recall`, `candidate_count`, and
`source`. Existing collections with records are never rewritten and return
`existing_collection_unchanged`; old snapshots load with no selection record.
A mixed ledger test confirms the first compact skips an incompatible cheapest
lane and selects the best compatible one.

## 9. Intake hardening and negative results

`scripts/validate_issue.py` now also validates schema
`mycelium-codec-negative-result@1` from `schemas/negative_result.schema.json`
and the new data-only `.github/ISSUE_TEMPLATE/negative_result.md` template. It
enforces strict field/path/verdict/date/tag rules, 32 KiB block and 256 KiB body
limits, rejects non-finite/duplicate JSON keys, never executes issue text or
fetches URLs, and supports event replay (`--event-file`) for local fixtures.
Valid negative results receive the `negative-result` label; existing lane/codec
labels remain unchanged. The archive was not modified and no negative result
was invented.

`.github/workflows/validate-issue.yml` uses top-level `permissions: {}`, job
`contents: read` + `issues: write`, pinned action SHAs, `persist-credentials:
false`, an event file instead of shell interpolation of issue fields, numeric
and label allowlist guards, and no `pull_request_target`. New
`validate-issue-selftest.yml` installs `.[dev]` and runs
`scripts/check_issue_actions.py`, event fixtures, and intake tests with read-only
permissions. `scripts/check_issue_actions.py` uses PyYAML (declared in the `dev`
extra); the previous ~185-line fallback YAML parser and its test were removed.
It passes both workflows; tests cover synthetic bad workflows.

## Packaging and clean wheel install

`/tmp/build-venv/bin/python -m build --outdir /tmp/mycelium-dist` (build 1.6.1)
produced `mycelium_db-0.4.0-py3-none-any.whl` and
`mycelium_db-0.4.0.tar.gz`. Both archives contain
`mycelium/data/holdout/{ATTRIBUTION.md,manifest.json,uci-iris-8.json,uci-wine-16.json,uci-cancer-32.json}`.
`pyproject.toml` already declared `data/holdout/*.json` and `*.md` as package
data, so no packaging fix was needed.

Installed the wheel into a fresh `/tmp/wheel-venv` (`pip install ...whl`,
`mycelium-db 0.4.0` with numpy 2.5.5 and scipy 1.18.1). Running from `/tmp` so
the checkout was not on `sys.path`, `mycelium` and `mycelium/data/holdout`
resolved inside the venv's `site-packages`. All three profiles loaded, fixture
SHA-256 matched the manifest, profile hashes matched, three splits built with
the expected train/query shapes, and a D4 lane submission verified as
`reproduced` with no mismatched metrics:

| Profile | Train / query per split | Dataset hash prefix | recall@10 | Verify |
| --- | --- | --- | --- | --- |
| `uci-iris-8` | 100 / 50 | `ea7b7e7c1bb65103` | 0.7653 | `reproduced` |
| `uci-wine-16` | 128 / 50 | `46e0cb0ed236f484` | 0.4020 | `reproduced` |
| `uci-cancer-32` | 448 / 121 | `2e887b6382ee2771` | 0.1625 | `reproduced` |

`mycelium --json lane bench ... --profile ...` also exited 0 with
`receipt.valid: true` and `split_count: 3` for all three from the clean install.

## Checks run

Run from the repository root with `/tmp/soak-venv/bin/python` and Node 24
(Node 22 gives the same gzip total):

- `pytest -q tests/test_lane_lab_core.py tests/test_lane_holdout.py tests/test_lane_store_backend.py tests/test_codec_ledger.py tests/test_lanes_ledger.py tests/test_algo_proposals.py tests/test_arena_transforms.py tests/test_algo_arena.py tests/test_lane_select.py tests/test_lane_select_bridge.py tests/test_ideas_archive.py tests/test_codec_contribution_docs.py tests/test_issue_validation.py tests/test_issue_workflow.py` -> **181 passed** (1 expected fit-saturation warning).
- `pytest -q tests/test_codec_scaffold.py tests/test_codec_pilot.py tests/test_compact_command.py tests/test_lane_worker.py tests/test_lane_submit.py` -> **26 passed**.
- `pytest -q tests/test_cli.py` -> **21 passed**.
- `pytest -q tests/test_web_marketing.py tests/test_web_contract.py tests/test_community_web.py` -> **27 passed**.
- `node --test tests/lane_builder.test.mjs tests/lane_local_data.test.mjs tests/lane_lab.test.mjs` -> **29 passed**.
- `python scripts/check_codec_parity.py --all --json` -> exit 0, 27 cases, 216 passed, 0 failed.
- `python scripts/check_issue_actions.py --json` -> `ok: true` for both validate-issue workflows.
- `python scripts/task_ids.py check` -> `task keys ok (258 rows, max T365)`.
- `python scripts/codec_ledger.py check --ledger labs/data/codec_candidates.json` -> valid, 13 rows, 13 Pareto rows, web copy current.
- `python scripts/check_docs.py` -> 410 markdown files checked, 0 missing local links, 0 version drift.
- `python scripts/codec_scaffold.py ...` + `python scripts/check_codec_pilot.py --package /tmp/pilot-demo --json` -> 9/9 checks.
- Merged tree SQL tests (`tests/test_sql_count_window.py`, `tests/test_sql_insert_floor.py`, `tests/test_sql_select_shape_memo.py`, `tests/test_wal_append_state.py`) -> **133 passed**; merged codec subset -> **101 passed** (1 expected warning).
- Site build in `web/`: `npm run build` -> 28/28 pages rendered, SEO audit clean.
- Root `npm run check` -> 40 gates ran, 12 skipped (tier 3), `PERF: PASS (JS gzip 148KB / 200KB, CSS gzip 7KB / 30KB)`. Measured JS gzip total was 151,315 bytes (147.769 KB), down from 205,009 bytes (200.204 KB) before the bundle trim: the full release ledger (`releases.json`, 170 KB raw / 60.7 KB gzip) left the page bundle for the generated page slice (`releases_ui.json`, 15.7 KB raw / 6.5 KB gzip). The `index` chunk gzip went from 123,946 to 70,252 bytes. `pytest` for `test_releases.py`, `test_web_marketing.py`, `test_web_contract.py`, `test_public_site_contract.py`, `test_site_pilot.py`, and `test_community_web.py` -> **39 passed**; `check_docs.py` -> 410 files, 0 missing; `live_frame.py --check` and `generate_releases.py --check` pass.
- `python -m build` + clean wheel install verification are recorded in the packaging section above.

## Preview check

The rebuilt site was re-checked in a real browser through the preview host (tab
viewport 500x659, plus same-origin 390px and 1280px iframe probes):

- `/lanes/`: the "Verified candidate ledger" rendered all 13 rows, the "Pareto
  frontier" rendered all 13 entries, the summary read `13 verified candidates ·
  13 Pareto rows · promotion status not-promoted`, both historical tables and
  the live lane frame rendered, and `/data/codec_candidates.json` fetched 200.
  Document scroll width equaled client width at 500px, 390px, and 1280px. No
  app console errors; the only error was the preview host's `site.webmanifest`
  403, a preview-host static-file quirk (the local static server returns 200).
- `/lab/`: the simplified local-file card renders without horizontal overflow
  (document scroll width equaled client width at 500px, 390px, and 1280px). A
  24x8 JSON file was selected in the file input and read locally (data hash
  `1ef193d2d7337444`). "Run on local file" ran the fixed default lane
  `e8.v1.d8.b8.q6.r5` with a deterministic seed 41 / 25% split (18 fit / 6
  queries), bytes 16, MSE `1.235e-5`, self-hit 1.000, recall@10 100.00%, and
  work counters `scanned 108` and `bytes read 1728` (ranking queries only:
  6 x 18 candidates x 16 bytes). The download button enabled and produced
  `mycelium-local-lane-e8.v1.d8.b8.q6.r5.json` (1598 bytes, MIME
  `application/json`, schema `mycelium-local-lane-result@1`, no vectors field,
  no raw rows). No upload request was made; the network log showed only the
  local test file fetch and the existing codec modules.
- `/releases/`: hydrated with the slim page data; all five releases show 6 of
  76, 104, 50, 108, and 36 changelog entries, and the four registry cards render.

After the simplification pass, `/lanes` uses a compact row list and Pareto line,
and `/lab` local mode uses the fixed default E8 6+5 lane with seed 41 / 25%
split and no optional controls or pre-run preview. Earlier pre-simplification
checks are not used as evidence for those final layouts.

## Not verified and limits

- The GitHub issue workflow was not triggered on a real GitHub issue: this
  branch is unmerged and no PR/issue write was made. Local event replay, fixture
  tests, YAML parsing, and action-policy checks are the evidence. Live proof
  remains pending merge.
- Graph store-backed execution needs optional faiss, which is not installed
  here; the path fails closed with guidance and its pass path is conditional.
- The final `/lanes` and `/lab` layouts were re-viewed in the cloud browser at
  500px and probed at 390px and 1280px; a native desktop browser window was not
  used. The preview-host `site.webmanifest` 403 did not reproduce on the local
  static server (200).
- `labs/data/T361_arena_transforms.json` is produced by real arena runs on UCI
  public holdouts and real sklearn digits, not a new default-lane claim.
- `.soak-24h/` remains untracked and untouched; no force-push was made.
