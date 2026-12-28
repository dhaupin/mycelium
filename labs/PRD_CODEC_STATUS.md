# PRD - community codec status and promotion

**Version:** 0.1 draft
**Status:** proposed
**Owner:** unassigned
**Updated:** 2026-12-22
**Related:** [PRD.md](PRD.md), [PRD_LIVE_DOCS.md](PRD_LIVE_DOCS.md),
[CODEC_SEARCH.md](CODEC_SEARCH.md), [LANE_DEFAULT.md](LANE_DEFAULT.md),
[TASKS.md](TASKS.md), [DECISIONS.md](DECISIONS.md),
[../docs/PROMOTION.md](../docs/PROMOTION.md),
[../docs/VOTES.md](../docs/VOTES.md), [../docs/LANES.md](../docs/LANES.md)

## Agent brief

- **Build:** a declared status system for codec lanes with committed status
  receipts, multiple concurrent frontrunners, public promotion records that do
  not depend on GitHub, and live-frame output that displays only declared
  labels and links.
- **Start here:** review the status tree and status receipt shape with
  dhaupin and tresridge, then write the review result in `DECISIONS.md` before
  code. This PRD is proposed and unblocked only after that review.
- **Do not:** infer status from metrics, auto-promote a lane, change lane
  defaults or receipts, make GitHub issues or pull requests the source of truth,
  or turn the live frame into a promotion engine.
- **Done when:** `scripts/live_frame.py --check` fails when a `frontrunner` or
  `deprecated` row has no declared status receipt, decision record, or promotion
  link; several frontrunners can carry different profiles; every frontrunner
  links to a public promotion record rendered from committed data; and the web,
  docs, and Markdown adapters show the same declared labels.
- **Blocked by:** review of the status tree and receipt shape with dhaupin and
  tresridge; owner assignment.
- **Read next:** `PRD_INDEX.md`, `PRD_LIVE_DOCS.md`, `../docs/PROMOTION.md`,
  `../docs/VOTES.md`, `TASKS.md`.

## Problem

The live `lanes` frame emits `stable` and `frontier`. Those labels come from
committed receipts: `labs/data/lane_default.json` names the default lane and
`labs/data/lane_real_report.json` lists the measured Pareto rows. The frame
schema already allows `frontrunner` and `deprecated`, but nothing declares
those states.

Promotion evidence currently mixes several things: the T41 simulation, the T52
vote packet, the maintainer decision of 2026-12-16, and the `lane_vote_nomination` issue template for
future roster collection. That is enough for one default lane, but not for a
wider codec program. A faster codec and a deeper or more accurate codec can
both be useful at the same time. They need separate declared states, not one
winner-takes-all promotion path. A community record should also work when the
repository moves or GitHub changes its workflow.

## Goals

- **G1 - One status tree.** Define the allowed lane states and transitions in
  one place. `frontier` is measured, not declared. `frontrunner`, `stable`, and
  `deprecated` need a declared record.
- **G2 - One status source.** A committed status receipt holds every declared
  lane state. The live frame reads it and never guesses a label.
- **G3 - Multiple frontrunners.** More than one lane can be a frontrunner at
  the same time, each with a short profile label that explains its tradeoff
  (for example `fast` and `deep`).
- **G4 - Promotion records outside GitHub.** A promotion record is committed
  data with a stable public page. GitHub issues and pull requests can be
  optional discussion links, never the record itself.
- **G5 - Fail-closed freshness.** `scripts/live_frame.py --check` fails when a
  declared status is unbacked or stale, when a decision hash or evidence path
  is missing, or when a promotion link points nowhere.

## Non-goals

- Automatic promotion from recall, latency, or any other metric.
- Replacing the evidence gates in `../docs/PROMOTION.md` or the vote rules in
  `../docs/VOTES.md`.
- Changing a default lane, editing receipts, or rewriting historical reports.
- A hosted registry service, a blockchain, or a new database for votes.
- A full governance rewrite. This PRD covers codec status and its public
  record, not project-wide voting.

## Scope

First slice:

1. Agree and record the status tree in `DECISIONS.md` after review with
   dhaupin and tresridge.
2. Add a committed `labs/data/lane_status.json` receipt and its schema.
3. Add committed decision records for declared status changes.
4. Render a public promotion record page from those files without a GitHub
   dependency.
5. Extend `scripts/live_frame.py` to apply declared statuses and promotion
   links, and update the adapters.

Later: roster tooling, vote collection, and richer promotion pages for the
community layer.

## Design

### Proposed status tree (validate with dhaupin and tresridge)

| Status | Meaning | How it is set | Promotion link |
| --- | --- | --- | --- |
| `frontier` | Measured candidate on the holdout receipt | Computed from `labs/data/lane_real_report.json`; never declared | No |
| `frontrunner` | Declared candidate that cleared an evidence gate and may be adopted for a specific tradeoff | Entry in `labs/data/lane_status.json` with a decision record | Required |
| `stable` | The default lane for new collections | `labs/data/lane_default.json`, backed by a promotion decision and a release | Optional |
| `deprecated` | Retired lane, kept readable for existing data | Entry in `labs/data/lane_status.json` with a retirement decision and migration note | No |

Allowed transitions:

- `frontier` to `frontrunner`: a declaration with evidence and a decision
  record.
- `frontrunner` to `stable`: a promotion decision and a release that updates
  `labs/data/lane_default.json`. Only one active `stable` lane exists for a
  compatibility scope.
- `frontrunner` back to `frontier`, or to `deprecated`: a new decision record.
- `stable` to `deprecated`: only after a replacement decision; old collections
  stay readable.
- No transition is automatic. The frame never changes a lane state.

Multiple `frontrunner` rows are allowed. Each declares a short `profile` label
so two frontrunners with different tradeoffs can coexist. Profile names are a
review question below.

### Proposed status receipt shape

`labs/data/lane_status.json` uses schema `mycelium-lane-status@1`:

```json
{
  "schema": "mycelium-lane-status@1",
  "updated": "YYYY-MM-DD",
  "lanes": [
    {
      "lane_id": "e8.v1.d64.b8.q7.r5",
      "status": "frontrunner",
      "profile": "deep",
      "declared_by": "maintainer",
      "declared_at": "YYYY-MM-DD",
      "decision": {
        "path": "labs/data/lane_decisions/e8-v1-d64-b8-q7-r5.json",
        "sha256": "<digest>"
      },
      "evidence": [
        "labs/data/lane_gate.json",
        "labs/data/lane_real_report.json"
      ],
      "promotion": {
        "label": "Promotion record",
        "href": "/mycelium/promotion#e8-v1-d64-b8-q7-r5"
      }
    }
  ]
}
```

Rules:

- `frontier` is never written to the status receipt; it remains computed from
  the holdout receipt.
- Every `frontrunner` or `deprecated` entry needs `declared_by`, `declared_at`,
  a `decision` path with SHA-256, and at least one existing `evidence` path.
- A `frontrunner` entry also needs a `profile` label and a `promotion` link
  with a non-empty label and URL or docs path. A `task` field is optional and
  must be a valid task key when present.
- A `deprecated` entry needs a decision record that states the replacement or
  migration note.
- `scripts/live_frame.py` applies these declarations only after validating the
  receipt and its referenced files. Missing files, bad hashes, duplicate
  `lane_id` rows, unknown statuses, or a `frontrunner` without a promotion link
  fail `--check`.

### Promotion records and links (not GitHub-dependent)

Recommendation: use committed decision records plus a generated public page,
not issue > pull request.

- A decision record lives at a repo path such as
  `labs/data/lane_decisions/<slug>.json` with schema
  `mycelium-lane-decision@1`. It records the lane, the old and new status, the
  profile, the evidence paths, the authority (maintainer or community), the
  outcome, a short rationale, the date, and optional discussion URLs.
- The public promotion page is rendered from the committed records at a stable
  route under the docs or web site, for example
  `/mycelium/promotion#<slug>`. Each record can have its own anchor and, later,
  its own page.
- A GitHub issue or pull request can be stored as an optional `discussion` URL
  in the decision record. It is not required to render the record or read the
  status.
- The live frame row gets an optional additive `promotion` object with
  `label` and `href`, plus the existing `task` field. The schema stays
  `mycelium-live-frame@1`; no bump is needed for additive optional fields.

## Work breakdown

| ID | Task | Depends on | Evidence |
| --- | --- | --- | --- |
| C1 | Review the status tree, receipt shape, profiles, and promotion page route with dhaupin and tresridge; record the result in `DECISIONS.md` | - | decision row with reviewer names and date |
| C2 | Add `labs/data/lane_status.json`, status receipt schema, decision record shape, and validation tests | C1 | schema tests; missing decision, bad hash, missing evidence, and unknown status failures |
| C3 | Add the public promotion records page rendered from committed decision records without GitHub | C1, C2 | rendered HTML test; page shows multiple frontrunners and profiles |
| C4 | Extend `scripts/live_frame.py` to apply declared statuses, optional `promotion` links, and fail-closed `--check` | C2 | `tests/test_live_frame.py`; no inferred labels; drift tests |
| C5 | Update the web, docs, and Markdown adapters to show multiple frontrunners, profiles, and promotion links | C3, C4 | adapter HTML/Markdown tests; refresh eyes ledger only if pixels move |
| C6 | Update `docs/PROMOTION.md`, `docs/VOTES.md`, `docs/LANES.md`, and docs links for the declared status path | C3, C4, C5 | `scripts/check_docs.py`; docs build |

## Acceptance evidence

- C1 decision is recorded before implementation starts.
- `python scripts/live_frame.py --check` passes on a clean tree and fails when
  a `frontrunner` or `deprecated` row lacks a status entry, decision record,
  evidence path, or valid promotion link.
- A test fixture with at least two `frontrunner` rows with different profiles
  renders both on the docs page, the web lane frame, and Markdown output.
- The public promotion page renders from committed JSON with no GitHub API or
  issue fetch.
- The stable default lane and all existing receipts are unchanged.
- Existing `lanes` frame status validation still rejects unknown statuses.

## Risks

| Risk | Mitigation |
| --- | --- |
| Status becomes a popularity badge | Require declared decision records and profiles; state that frontrunner is not default |
| GitHub becomes the hidden authority | Commit decision records and render a public page; GitHub links are optional discussion |
| Multiple frontrunners confuse readers | Each carries a short profile label; show profile and promotion link in every adapter |
| Frame invents or drifts status | Generator reads only `lane_status.json`; `--check` fails closed on missing or stale records |
| Review delays the slice | This PRD stays proposed; F6 stays blocked until dhaupin/tresridge review |

## Open questions

- What names and transitions belong in the status tree? Validate with
  dhaupin and tresridge.
- Who can declare a `frontrunner` or `deprecated` lane: maintainer only, or a
  reviewed community record? What evidence threshold applies?
- What profile vocabulary fits best (for example `fast`, `balanced`, `deep`),
  and can one lane carry more than one profile?
- Should the public promotion page live on the docs site under
  `/mycelium/promotion#<slug>`, on the web site, or both?
- Should `labs/data/lane_vote_packet.json` and
  `labs/data/lane_promotion_vote.json` feed the first decision records, or
  stay historical/simulation inputs until a real roster exists?
- How should `deprecated` rows appear in the lanes frame: a filtered section,
  a chip, or a separate table?

## Handoff

- What changed: this proposed PRD splits the former F6 from
  `PRD_LIVE_DOCS.md` into its own lane. No code, receipts, defaults, or
  historical reports changed.
- Next unblocked task: C1 review with dhaupin and tresridge. Do not implement
  C2-C6 before the status tree and receipt shape are accepted.
- Do not touch: `labs/data/` receipts, `labs/data/lane_default.json`, historical
  reports, or promotion data while the PRD is proposed.
- Docs to update before stopping: `labs/TASKS.md`, `labs/PRD_INDEX.md`,
  `labs/PRD_LIVE_DOCS.md`, and `labs/README.md`; add the public promotion docs
  page when C3 lands.

## Author checklist

- [x] Agent brief is filled in.
- [x] Goals are observable.
- [x] Non-goals include the likely wrong turns.
- [x] Work breakdown has dependencies and evidence.
- [x] Acceptance has a command or artifact.
- [x] Open questions are real decisions, not todos.
- [x] Linked from `PRD_INDEX.md` and `README.md`.
- [ ] Added to `TASKS.md` when work starts (C1-C6 are not started).
