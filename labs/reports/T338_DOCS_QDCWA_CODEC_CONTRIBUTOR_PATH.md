# T338-DOCS-QDCWA: codec and lane contributor path

**Status:** done
**Updated:** 2026-12-23
**Depends on:** T337-DOCS-69K9G (submission intake)
**Scope:** docs, entry points, issue templates, web link wiring, tests

## Why

T337 made the intake tools and templates exist, but the path was hard to find.
A person or an agent who wanted to help had to piece together the question, the
commands, the issue form, and the review rule from several pages. `AGENTS.md`
and `HUMANS.md` did not name the path, `CONTRIBUTING.md` had no codec section,
and some root docs still pinned coreforge 1.9.0 or showed an old release run as
the current status.

## What changed

- **One canonical guide:** `docs/CODEC_PROPOSALS.md` (permalink
  `codec-proposals`, nav entry "Find and submit a codec").
  - "Pick your track" asks one question: does the idea need new bytes or a new
    decoder?
  - Track A: registered-codec lane result. Shows the measured-lane starting
    point, `lane_worker --lane ... --output /tmp/lane-result.json`,
    `lane_submit --result /tmp/lane-result.json`, what `reproduced` and
    `measured` mean, and the lane result issue.
  - Track B: new codec, kernel, transform, or fit. Copy
    `labs/data/algo_submission_example.json`,
    `algo_arena --check-submission /tmp/proposal.json`, a quick synthetic arena
    run, the codec proposal issue, and the pull request checklist.
  - "What makes a good submission", "For agents" (own branch from `staging`,
    no invented task key), and "Where things live".
- **Lane result issue template:** `.github/ISSUE_TEMPLATE/lane_result.md`.
  `.github/ISSUE_TEMPLATE/codec_proposal.md` now points to the guide and to the
  lane result template.
- **Entry points now link the guide:**
  - `AGENTS.md`: read-first list, rule 5 wording (both validators never execute
    submitted data), new "Contributing a codec or lane" section, commands use
    `/tmp` outputs, coreforge pin fixed to 1.10.4.
  - `HUMANS.md`: read-first item 3, new "Find or submit a codec" section, lane
    scout "Good first tasks", "Contributing" bullet, coreforge pin fixed to
    1.10.4, old release-run "Current status" block replaced with concise current
    status (release ledger, default lane and 0/4 roster, tests, next work).
  - `CONTRIBUTING.md`: codec section with both tracks and the no-invented-key
    rule.
  - `README.md`: "Help find a codec" section, docs table row, coreforge pin
    fixed to 1.10.4.
  - `labs/PRD_INDEX.md`, `labs/CODEC_SEARCH.md`, `labs/USER_FLOWS.md`,
    `labs/LANE_DEFAULT.md`.
  - `docs/CODECS.md`, `docs/ALGORITHMS.md`, `docs/LANES.md`,
    `docs/PROMOTION.md`, `docs/COMMUNITY.md`, `docs/index.md`,
    `docs/_data/nav.yml`.
  - `docs/SUBAGENTS.md` and `.agents/agents/mycelium-lane-scout.md`: two-track
    procedure, `/tmp` commands, note that `lane_sweep` and `lane_real` rewrite
    tracked receipts, and the external-contributor task-key rule.
- **Web:** `/lanes` cards use `/tmp` worker commands and link the lane result
  template and the guide. `/community` links the guide and both issue templates.
  `/developer` points "Propose a codec" at the guide and adds the
  `--check-submission` command. The legacy leaderboard section in
  `experiments/build_web.py` links the guide and both templates; its docs link
  uses the docs base URL (`https://docs.creadev.org/mycelium/codec-proposals`).
  The codec proposal template links the lane result template by its full repo
  path (`https://github.com/dhaupin/mycelium/blob/main/.github/ISSUE_TEMPLATE/lane_result.md`).
- **Community snapshot:** `docs/PROMOTION.md` is hashed as a community evidence
  record, so `python -m experiments.community_store` was rerun. It rebuilt 26
  records with the same roster (0 of 4 seats) and no ballots; only the
  `promotion_policy` evidence hash changed.

## Rules kept

- No invented voters, aliases, ballots, codec proposals, or results.
- Submissions stay data only. Neither validator executes submitted data.
- A proposal is not a lane. A new codec enters as an opt-in pilot only after
  review, golden fixtures, Node parity, and fail-closed tests.
- The default remains `packed-residual-e8` 6+5. Roster stays 0/4.
- No release-version literals added to docs. `.soak-24h/` stays untracked.

## Tests and checks

- New `tests/test_codec_contribution_docs.py`: canonical guide content, lane
  result template, guide pointer in every entry point, nav entry, codec
  template pointers, full repo path for the lane result link, and the docs base
  URL in the legacy leaderboard section.
- `tests/test_web_marketing.py`: checks the guide, both issue templates, and
  the `/developer` guide link. `tests/test_algo_arena.py`: codec proposal
  template names the guide.
- Focused pytest (8 files): 86 passed.
- Node community tests: 23 passed.
- `npm run build`: 27/27 pages, HEAD PASS, SHIPPED PASS, 0 poststruct
  failures.
- `npm run doctor`: 0 failures. `npm run content`: 0 failures.
- `python3 scripts/check_docs.py`: 0 missing local links, 0 release-version
  drift.
- `python3 scripts/task_ids.py check`: 237 rows, max T338.
- `git diff --check`: clean.
- CLI commands in the guide were run on this checkout:
  - `lane_worker --lane e8.v1.d64.b8.q7.r5 --output /tmp/lane-result.json`:
    reproduced, 101 B, MSE 0.00002096; `lane_submit` reported `valid: true`.
  - `lane_worker --lane e8-hp.v1.d64.b8.q6.r10 --output /tmp/lane-hp.json`:
    measured, 133 B (not in the cache; valid new-lane case).
  - `algo_arena --profile quick --corpora synthetic` on
    `labs/data/algo_submission_example.json`: 42 ok, 0 error.

## Verification notes

- **GitHub issue-template chooser.** The issue chooser URL
  (`https://github.com/dhaupin/mycelium/issues/new/choose`) sends an anonymous
  request to the GitHub sign-in page. The chooser reads templates from the
  default branch `main`, which has only `bug_report.md`, `feature_request.md`,
  and `lane_vote_nomination.md` today. The new templates were checked by
  parsing their YAML frontmatter with `js-yaml` (`name`, `about`, `title`, and
  `labels: enhancement`; the `enhancement` label exists in the repo) and by
  rendering their bodies with GitHub's Markdown API (HTTP 200; the codec
  template's lane result link renders as
  `https://github.com/dhaupin/mycelium/blob/main/.github/ISSUE_TEMPLATE/lane_result.md`).
  The new entries cannot appear in the live chooser until this work reaches
  `main`.
- **Local Jekyll render.** Built `docs/` with Ruby 3.2.3 and Jekyll 4.4.1
  (`jekyll build` to `/tmp/docs-site`): exit 0, 2.3 s. The guide renders at
  `/tmp/docs-site/codec-proposals.html` with the H1 "Find and submit a codec
  or lane", both tracks, the commands, the nav link
  `/mycelium/codec-proposals`, and both template links. All 89 local
  `/mycelium/...` links on the page resolve. CI's docs lane uses Ruby 3.4, so
  this local run is a check, not the CI lane itself.
- **Not verified:** no real external codec or lane submission was made, so the
  issue flow has not run end to end with a live issue. The signed-in chooser UI
  with the new entries was not viewed before merge.
