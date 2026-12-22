# PRD - live docs frame

**Version:** 0.1 draft
**Status:** active
**Owner:** unassigned
**Updated:** 2026-12-22
**Related:** [PRD.md](PRD.md), [PRD_FEATURES.md](PRD_FEATURES.md),
[PRD_SCALE.md](PRD_SCALE.md), [CODEC_SEARCH.md](CODEC_SEARCH.md),
[LANE_DEFAULT.md](LANE_DEFAULT.md), [PRD_CODEC_STATUS.md](PRD_CODEC_STATUS.md),
[TASKS.md](TASKS.md), [../docs/index.md](../docs/index.md)

## Agent brief

- **Build:** one generated live-stats frame from committed receipts, rendered
  through islands and hooks on the repo docs, docs site, labs, and web pages so
  current numbers are shown instead of typed into prose.
- **Start here:** no unblocked task. F1-F5 and follow-up frames F7-F11 are
  done. F6 moved to [PRD_CODEC_STATUS.md](PRD_CODEC_STATUS.md) (proposed).
- **Do not:** type volatile numbers into new copy, fetch receipts at page load,
  add telemetry, infer or auto-promote lane status, change receipts or
  historical reports, create a second docs generator, or start a separate hooks
  repo before a second adopter exists.
- **Done when:** one generated JSON file holds the lanes, SQL, durability,
  scale, and releases frames; adapters render them on the web, docs site, root
  docs, and labs; the check fails when a source receipt changes and generated
  output does not; the replaced prose values and T305 timings are gone.
- **Blocked by:** no gate. `stable` and `frontier` labels come from existing
  receipts. `frontrunner` and `deprecated` wait for
  [PRD_CODEC_STATUS.md](PRD_CODEC_STATUS.md).
- **Read next:** `PRD_INDEX.md`, `CODEC_SEARCH.md`, `LANE_DEFAULT.md`,
  `TASKS.md`.

## Problem

Public pages and docs carry current stats as prose or constants. Agents update
receipts and code many times per day. The text does not move with them.

Current evidence: T306 updated `labs/data/sql_index_counts_t305.json`, while
`docs/SQL.md` and `AGENTS.md` carried the earlier T305 timings. F7 moved the
SQL cases into the generated `sql` frame and removed those typed timings. The
T303 site pass and the receipt update in `docs/FINDINGS.md` and `labs/LAWS.md`
were correct snapshots, and both need another manual pass when the next
receipts land.

Existing guards are helpful but reactive:

- `scripts/check_docs.py` checks local links and release-version drift.
- `packs/public/mycelium-content/index.mjs` and `tests/test_web_marketing.py`
  stop named stale phrases from returning.
- `scripts/generate_releases.py --check` and `npm run sync:check` protect
  generated surfaces that already have a generator.

None of them derives the latest number for a page. A docs manager cannot keep
up with every agent team by editing prose. The fix is to stop putting current
stats in prose and give every surface one frame to render.

## Goals

- **G1 - One data contract.** A generated JSON file holds named frames. Each
  frame names its source receipts, corpus or scope, task or report, and status.
  Generation is deterministic and fails closed on missing or malformed sources.
- **G2 - One frame, every surface.** The web site, docs site, root docs, and labs
  render the same frame content with the same labels and provenance. Each
  surface uses the adapter that fits it: pre-island, Jekyll include, generated
  Markdown block, or optional static badge.
- **G3 - Prose without volatile numbers.** Current stats are not typed into
  text. Copy explains what the frame means, names the scope, and links the
  frame or receipt. Historical evidence stays pinned to its receipt and task
  report.
- **G4 - Freshness is a check.** A `--check` command recomputes frames from
  receipts and fails CI when the committed frame, docs include data, or
  generated blocks are stale. A receipt edit in a PR forces the frame to move.
- **G5 - Stable and frontier are visible side by side.** The frame separates the
  shipped or released stable lane from measured frontier candidates.
  [PRD_CODEC_STATUS.md](PRD_CODEC_STATUS.md) owns `frontrunner`, promotion, and
  retirement. This lane only displays declared status and never turns a
  candidate into a default.

## Non-goals

- A live backend, registry call, or receipt fetch at page load. The frame reads
  committed static JSON.
- A new site or docs generator. Use coreforge, prestruct, freestruct, Jekyll,
  and the existing build hooks.
- Tracking, analytics, or any network call beyond the same-origin JSON file.
- Automatic lane promotion, receipt edits, or rewriting historical reports.
- Replacing `labs/LAWS.md` or `docs/FINDINGS.md` as pinned evidence. Those
  records keep their task-scoped receipts and dates.
- A generic suite project in this lane. The extraction path is separate and
  gated on a second adopter.

## Scope

First slice: one frame (the lane comparison: stable default versus measured
frontier on the real holdout), one canonical generated JSON file, one
generator with a `--check` mode, and four adapters demonstrated on four pages:

1. coreforge web: a `pre-island` stats frame with static fallback content on
   `/lanes`.
2. docs site: a Jekyll include reading generated `_data` on `/mycelium/lanes`.
3. root docs: generated marker blocks in `README.md` for the current lane
   snapshot.
4. labs: generated marker blocks in `labs/README.md`. `labs/LAWS.md` remains
   historical and pinned.

The first docs-site target is `docs/LANES.md` (`/mycelium/lanes`), chosen in
F3.

SQL, durability, scale, and releases frames landed in F7-F11. The community
codec status and promotion path moved to
[PRD_CODEC_STATUS.md](PRD_CODEC_STATUS.md).

## Design

### Frame data contract

One generator writes one JSON document, for example:

```json
{
  "schema": "mycelium-live-frame@1",
  "generated_from": [
    "labs/data/lane_default.json",
    "labs/data/lane_real_report.json"
  ],
  "frames": {
    "lanes": {
      "title": "Lane frontier",
      "scope": "20 Newsgroups LSA holdout, 64D",
      "columns": ["lane", "status", "bytes", "recall@10"],
      "rows": [
        {
          "cells": ["packed-residual-e8 6+5", "stable", "93 B", "96.8%"],
          "source": "labs/data/lane_real_report.json",
          "task": "T39",
          "status": "stable"
        }
      ],
      "sources": [
        {"label": "receipt", "path": "labs/data/lane_real_report.json"},
        {"label": "default", "path": "labs/data/lane_default.json"}
      ]
    }
  }
}
```

Rules:

- The generator derives every displayed value from a named receipt or code
  constant. It never accepts hand-entered stat strings.
- Every row carries at least `source`, `status`, and `scope`. A cell without a
  receipt path fails the check.
- Output is stable across runs: sort keys and rows, omit run timestamps, and
  compare bytes in `--check`.
- `lanes` rows carry `status` with one of `stable`, `frontier`, `frontrunner`,
  or `deprecated`; unknown statuses fail closed. The generator emits only
  `stable` and `frontier` from receipts today; `frontrunner` and `deprecated`
  wait for [PRD_CODEC_STATUS.md](PRD_CODEC_STATUS.md).
- Non-lane frames describe their receipts and state in columns and `scope`.
  Rows carry `source` and `scope`; `task` is an optional validated task key,
  and `note` is an optional frame line rendered by every adapter.
- The frame is a view. Receipts and tests remain the authority. A frame never
  changes a receipt, a default, or a promotion state.

### Surfaces and adapters

| Surface | Adapter | Static behavior | Upgrade behavior |
| --- | --- | --- | --- |
| coreforge site (`web/src`) | `pre-island` registered in `AppIslands.jsx` | prerendered frame markup in the page fallback | island fetches same-origin `/data/live-frame.json` and re-renders |
| Docs site (`docs/`) | `{% include live-frame.html id="..." %}` reading `docs/_data/live_frame.json` | full frame and provenance at build time | frames on `docs/LANES.md` and `docs/index.md`; docs content is static |
| Root docs (`README.md`, etc.) | generated block between `<!-- live-frame:lanes -->` markers | readable Markdown table with links | generated SVG badge at `/data/live-frame-lanes.svg` for README |
| Labs | same generated Markdown block, or a compact link frame | pinned task report links stay historical | none required |

Shared presentation rules: same title order, status chips, metric cells,
source links, and a short "scope" line. No adapter invents labels or numbers.
CSS uses existing site tokens; the docs include uses docs tokens. A surface
without JavaScript still shows the last generated frame.

GitHub Markdown cannot run islands. For root docs, the generated block is the
truth on commit, and `--check` keeps it fresh. The static SVG badge is
generated from the lanes frame JSON for the README link, never for the full
table.

### Hooks and freshness

- One script, proposed name `scripts/live_frame.py`, with `build` and `check`.
  `build` reads the frame manifest and receipts, then writes:
  - `web/public/data/live-frame.json` (canonical browser data),
  - `docs/_data/live_frame.json` (Jekyll copy),
  - `web/public/data/live-frame-lanes.svg` (static SVG badge from the lanes frame),
  - generated Markdown blocks in files that declare two standalone
    `<!-- live-frame:<id> -->` markers.
- `check` recomputes all outputs in memory and fails if any file differs, a
  source is missing, or a status is unknown. Run it in CI on every push and PR,
  and from the site prebuild so a stale frame cannot ship.
- The docs deploy path commits `docs/_data/live_frame.json` and runs
  `scripts/live_frame.py --check` in the docs deploy `sync-check` job, the root
  `docs` script, the root prebuild, and CI. Never rely on a manual copy. The
  root prebuild runs `scripts/generate_releases.py --offline --quiet` before the
  frame check so the `releases` frame is checked against the refreshed ledger.
- The hook contract is intentionally small: named frame -> source receipts ->
  adapters -> `--check`. A second adopter may justify extracting it as a shared
  suite project (working name: Hooks). Until then it stays a repo script.

### Claims policy

- If a number can change when a receipt or benchmark run changes, it belongs in
  the frame, not in prose.
- Stable definitions and contracts may stay in text: one writer per path, byte
  layout, API signatures, status vocabularies.
- Historical evidence stays in `labs/LAWS.md`, `docs/FINDINGS.md`, task reports,
  and `labs/TASKS.md` rows with its named receipt and date. Do not turn a
  historical result into a live claim.
- When a page replaces hardcoded values with a frame, add the removed phrase to
  the existing stale-copy guards as a backstop, not as the primary check.

## Work breakdown

| ID | Task | Depends on | Evidence |
| --- | --- | --- | --- |
| F1 | Frame schema, generator, and `--check` for the `lanes` frame from `lane_default.json` and `lane_real_report.json` | - | `tests/test_live_frame.py`; stale-file test; malformed-receipt and unknown-status failures |
| F2 | coreforge web adapter: register the stats frame island, render `/lanes` from the frame with static fallback, keep existing receipt links | F1 | `npm run build`; web source test; eyes baseline ledger update if pixels move |
| F3 | Docs adapter: Jekyll include plus generated `docs/_data` data; run or check the generator in the docs path | F1 | `npm run content`; docs build; rendered HTML test |
| F4 | Root docs and labs adapter: generated marker blocks for the current lane snapshot; keep `labs/LAWS.md` pinned | F1 | `scripts/live_frame.py --check`; root docs test; marker failure test |
| F5 | Stale-copy guard and removal pass: delete replaced volatile values from the first pages and add backstops | F2, F3, F4 | `npm run content`; `pytest`; `scripts/check_docs.py`; `git diff --check` |
| F6 | Moved to [PRD_CODEC_STATUS.md](PRD_CODEC_STATUS.md): declared `frontrunner`, multiple profiles, and promotion links | C1-C6 in that PRD | see that PRD |
| F7 | SQL frame from `labs/data/sql_index_counts_t305.json`; remove stale T305 timings from `docs/SQL.md` and `AGENTS.md` | F1 | frame rows match receipt; stale guards; `tests/test_live_frame.py` |
| F8 | Durability frame from committed soak receipts (`t227_soak_smoke.json`, `s5_soak_600.json`, `t228_soak_24h.json`); `.soak-24h/` stays untouched | F1 | frame rows match receipts; task fields; tests |
| F9 | Scale and releases frames from committed SIFT/fanout receipts and `web/src/data/releases.json` | F1 | frame rows match receipts; hashes; tests |
| F10 | Second docs page frames on `docs/index.md` and row-level `task` provenance | F3, F7-F9 | rendered docs include test; frame task validation |
| F11 | Static SVG badge endpoint generated from the lanes frame JSON | F1, F2 | badge check, README badge link, `--check` drift test |

## Acceptance evidence

- `python scripts/live_frame.py --check` passes on a clean tree and fails when
  a referenced receipt changes without regenerated output.
- The frame JSON carries `lanes`, `sql`, `durability`, `scale`, and `releases`
  frames; every row has a source and scope, and rows with receipts that name a
  task carry a validated `task`.
- The generated badge at `web/public/data/live-frame-lanes.svg` matches the
  lanes frame and fails `--check` when missing or stale.
- `docs/index.md` renders the new frames through the Jekyll include.
- `python -m pytest -q tests/test_live_frame.py` passes, including missing
  receipt, unknown status, deterministic output, and marker-block drift.
- `npm run build`, `npm run content`, `npm run doctor`, and
  `python3 scripts/check_docs.py` pass.
- The web page without JavaScript shows the generated frame values in the
  prerendered HTML. The island renders the same values from the same JSON.
- The Jekyll docs build contains the frame table, scope line, and source links.
- `README.md` and `labs/README.md` show generated blocks, and a changed
  receipt fails the check until those blocks are regenerated.
- The first pages carry no typed holdout table, and the stale-copy guards
  reject the removed phrases.
- No live or historical receipt file is modified by the generator.

## Risks

| Risk | Mitigation |
| --- | --- |
| Generated JSON drifts from receipts | `--check` in CI and prebuild; byte comparison; fail on missing source |
| Adapters show slightly different labels or numbers | One schema and shared presentation rules; DOM-level render tests; no adapter-side formatting logic |
| GitHub Markdown cannot refresh a live island | Generated blocks checked on commit; static SVG badge generated from the lanes frame; link to the live page |
| A widget makes a weak result look authoritative | Show corpus, scope, and source links in every frame; stable versus frontier labels; receipts remain authority |
| Visual baselines churn | Refresh through the existing eyes ledger in the same PR that changes the frame markup |
| Scope grows into a generic platform | Keep the hook contract small; extract to a separate project only after a second adopter exists |
| Historical pages get converted into live claims | Keep `LAWS.md`, `FINDINGS.md`, and reports pinned; only current-state pages use frames |

## Open questions

- If a second Creadev site needs the same hook layer, what is the smallest
  shared contract to extract as the Hooks project? The hook script stays in
  this repo until a second adopter exists.

## Handoff

- What changed: F1 landed `scripts/live_frame.py`,
  `tests/test_live_frame.py`, and `web/public/data/live-frame.json`. F2 added the
  `live-frame` pre-island on `/lanes` and wired
  `scripts/live_frame.py --check` into the root `prebuild` and CI. F3 added the
  generated `docs/_data/live_frame.json` copy, the
  `docs/_includes/live-frame.html` include on `/mycelium/lanes`, and the frame
  check in the docs deploy `sync-check` job and the root `docs` script. F4 added
  generated Markdown marker blocks in `README.md` and `labs/README.md` with
  relative source links; malformed, one-sided, and unknown-frame markers fail
  closed, and `labs/LAWS.md` stays pinned. F5 removed the typed holdout table
  and chip from `web/src/pages/Home.jsx` and the legacy home copy in
  `experiments/web_marketing.py`, and both now link the live frame. The removed
  phrases are backstopped in `packs/public/mycelium-content/index.mjs` and
  `tests/test_web_marketing.py`; `docs/LANES.md` is in the root docs stale
  check. The real docs build (`npm run docs`) passes locally and renders all 22
  frame rows on `docs/_site/lanes.html`. Receipts and historical reports are
  untouched.
  Follow-ups F7-F11 added `sql` (10 rows), `durability` (3 rows), `scale`
  (7 rows), and `releases` (4 rows) frames to the same JSON (5 frames, 46 rows)
  with source hashes and row-level `task` provenance where receipts name a
  task. Stale T305 timings were removed from `docs/SQL.md` and `AGENTS.md` and
  added to stale guards. `docs/_includes/live-frame.html` renders any frame
  generically, `docs/index.md` includes the four new frames under Live
  measurements, and `web/public/data/live-frame-lanes.svg` is generated from
  the lanes frame and linked from the README. Row task fields are validated;
  `web/src/components/LiveFrame.jsx` uses the frame note. The root prebuild
  runs `scripts/generate_releases.py --offline --quiet` before the frame check,
  and the docs deploy trigger paths list the new receipt sources, releases
  ledger, and badge. F6 moved to [PRD_CODEC_STATUS.md](PRD_CODEC_STATUS.md).
- Next unblocked task: none. [PRD_CODEC_STATUS.md](PRD_CODEC_STATUS.md) is
  proposed and waits for review of the status tree and receipt shape with
  dhaupin and tresridge.
- Do not touch: `labs/data/` receipts, historical reports, lane defaults, or
  promotion data. Do not start a new hooks repository. The hook script stays in
  this repo until a second adopter exists.
- Docs to update before stopping: `labs/TASKS.md`; update `labs/PRD_INDEX.md`,
  `labs/README.md`, and `README.md` when the PRD status changes.

## Author checklist

- [x] Agent brief is filled in.
- [x] Goals are observable.
- [x] Non-goals include the likely wrong turns.
- [x] Work breakdown has dependencies and evidence.
- [x] Acceptance has a command or artifact.
- [x] Open questions are real decisions, not todos.
- [x] Linked from `PRD_INDEX.md` and `README.md`.
- [x] Added to `TASKS.md` when work starts.
