# T474-OPS-46KJS: 0.5.1 readiness

Task: `T474-OPS-46KJS`. Landing: PR #324, squash `8940e7a2` on `staging` and
`main`. No tag and no publish; `check_published.py` still reports 0.5.0 on all
four registries by design.

## Issue #246

`scripts/pr_contract.py` treated a task-key span in the title
(`post-PR #243 follow-ups (T375-T382)`) as one malformed key, so the gate named
the wrong problem. A span is now stripped before the loose match: the gate
reports `no task key declared` and its remedy, which is what #246 asked for.
Legacy spans (`T1-T254`) take the same path. Covered by three cases in
`tests/test_pr_contract.py`.

## Issue #119

Closed as set up, with no nominees found. The packet, the `roster-add` and
ballot CLI, the exported snapshot, `/community`, and
`.github/ISSUE_TEMPLATE/lane_vote_nomination.md` all exist and validate
(`lane_vote_packet --validate`, `binding: true`, `community_vote: false`,
`quorum_met: false`). Nomination links moved off the closed thread to the
template in `docs/VOTES.md`, `docs/PROMOTION.md`, `docs/COMMUNITY.md`,
`README.md`, the lab PRDs, `labs/README.md`, `labs/DECISIONS.md`,
`web/src/pages/Community.jsx`, `labs/data/lane_vote_packet.json`, and the
simulated receipt generator. Roster stays 0 of 4; ballots stay closed.

## Gates at `8940e7a2`

| Gate | Result |
| --- | --- |
| Python suite | 4895 passed, 82 skipped, 2 failures before the live-frame refresh, 0 after |
| Node suite | 391 passed, 1 skipped (WASM needs `MYCELIUM_WASM_DIR`) |
| Sidecar suite | 36 passed |
| Corpora | PostgreSQL 121/121, MySQL 107/107, SQLite 69/69; shared 15/15 |
| `coreforge doctor` | 52 gates, 2 skipped, 0 fails |
| `npm run build` | 31 baked pages, sitemap 30 locs, HEAD and SHIPPED pass |
| `eyes:check` | 24 slots after the `/community` baseline adopt |
| `releases:check`, `check_docs`, `check_release`, `task_ids check` | pass (491 markdown files, 0 missing links; max key T474) |
| `npm run check:package` | `mycelium-db@0.5.1 ok` |
| Smoke soak (`audit.py soak --level smoke`) | 1,215 cycles, 92,947 ops, 60.27 s, 0 errors, complete |

## Two environment notes

- The Node suite shells out to `python3`; the system interpreter has no NumPy.
  Run it with the project venv first on `PATH` or 33 tests fail on fixtures
  alone. CI is unaffected.
- `eyes:check` needs the pinned Chrome (`159.0.8154.59`). The sandbox had no
  `unzip`, so the browser was fetched from chrome-for-testing and extracted with
  Python's `zipfile`, then the exec bits were set by hand. `npm run eyes:update`
  then adopted the four `/community` slots, which differ only in the verified
  snapshot hash and byte counter.

## What a 0.5.1 cut still needs

1. `npx coreforge release cut 0.5.1 --date 2026-12-28` again to fold the nine
   fragments opened by T466-T473 and this task.
2. `python scripts/generate_releases.py` and `python scripts/live_frame.py`
   after the fold, then `npm run build`.
3. `python scripts/check_release.py` and `python scripts/check_published.py`
   (the second is expected to report 0.5.0 until publish completes).
4. The tag. `publish.yml` is the version-gated lane; `package.json` pins
   coreforge 1.8.1 without `tagTrigger` support, so the tag is pushed by hand.

## Open PRs left alone

#325, #326, #327 are Dependabot bumps that target `main`. All three fail
`contract` because a Dependabot title carries no task key, and #326 also fails
`tests/test_content_gates.py::test_pack_and_poststruct_are_pinned_and_wired`
because packstruct moves to 1.2.0 while the tree pins 1.1.5. Merging any of
them, in particular the freestruct docs-lane bump, changes build input right
before a tag; they belong to a post-tag task with their own key and pin updates.
