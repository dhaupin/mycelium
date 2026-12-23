# T329-SITE-QYDRZ - Community roster, ballot, and vote flow

The community web page is now the front door for the complete flow, without a
second store or a writable edge. `/community` is linked from the site nav.

## What shipped

- **Navigation:** `site.config.js` adds `Community` to the main nav. The
  generated `web/src/site.config.js`, header, sidebar, and every built page
  carry the `/community` link. Lanes links to the roster flow and drops the old
  "no community roster" copy.
- **Open roster collection:** `labs/data/lane_vote_packet.json` keeps the
  recorded 2026-12-16 maintainer decision to keep 6+5 and `binding: true` for
  that decision. `eligibility.roster_status` is `collecting`,
  `collection.roster_open` is `true`, and `collection.ballots_open` is `false`.
  The roster stays empty until real people join; no aliases or generated
  voters were added.
- **Collection CLI:** `experiments/lane_vote_collect.py` accepts confirmed
  roster entries while collection is open from the decided packet, opens the
  ballot once all four seats are filled, keeps the old maintainer decision as
  history while `binding` becomes false for the active ballot, and closes
  ballots when the tally is published.
- **Public page flow:** `web/src/pages/Community.jsx` shows snapshot state,
  four flow steps, four seat cards, a nomination form, ballot options, a ballot
  form for confirmed voters, votes, tally, records, and reproduce commands.
  Both forms validate in the browser and open a prefilled public GitHub issue;
  the page has no backend, no automatic upload, and no `fetch` call.
- **Stage-aware hero and binding note:** `web/src/pages/communityFlow.js` derives the snapshot stage from `collection`, `roster_status`, `tally.state`, and `decision`. The hero copy and binding note follow those actual fields instead of fixed text. At the committed collecting stage they show the maintainer decision and open roster; at open ballots or a published tally they show `binding: false` and the advisory status.
- **Validation helpers:** `web/src/pages/communityFlow.js` validates handles,
  roles, conflict-of-interest declarations, confirmations, roster membership,
  confidence, recusal, blocking objections, and builds the exact packet ballot
  object plus the GitHub issue URLs.
- **Snapshot:** `python -m experiments.community_store` regenerated the
  `MYCS3` snapshot, pointer, and receipt in `labs/data/community/` and
  `web/public/data/community/`. Record count stays 26; roster and vote records
  stay absent until real people join.
- **Docs:** `docs/COMMUNITY.md`, `docs/VOTES.md`, `docs/PROMOTION.md`,
  `README.md`, `HUMANS.md`, `AGENTS.md`, `labs/PRD.md`, `labs/PRD_FEATURES.md`,
  `labs/PRD_INDEX.md`, and `labs/README.md` now describe open roster
  collection, the ballot and tally steps, and the unchanged maintainer
  decision.

## Live preview check

The site was served with `npm run dev --prefix web -- --host 0.0.0.0 --port
3000` and checked in the live browser at `/community`:

- Desktop nav contains Home, Install, Developer, Agent, Lanes, Community, Lab,
  Docs; `/community` resolves and loads the snapshot.
- The live `/community` hero reads the committed snapshot stage: the maintainer decision to keep 6+5 on 2026-12-16, roster collection open, and eligibility for a future four-seat community vote. The binding note reads "Binding is true for the recorded maintainer decision; the community vote is false. The roster and ballots below come only from confirmed records." The snapshot cards show 26 records, `decided`, 0/4 seats, ballots closed, roster collection open, and `binding: true`.
- The four seat cards show 0 of 4 confirmed, roster collection open, ballots
  closed, maintainer decision recorded.
- Filled nomination fields and all five confirmations enable the GitHub link
  `issues/new?title=Lane vote nomination%3A octocat %2F hobbyist...` with the
  template body and `labels=question`.
- A temporary open-ballot snapshot (kept in `/tmp`, not committed) rendered
  four filled seats and the ballot form. A complete hobbyist ballot enabled
  `issues/new?title=Lane vote ballot%3A fixture-seat-1 %2F hobbyist...` and the
  preview JSON had `"choice":
  "promote-e8.v1.d64.b8.q7.r5"` and `"role": "hobbyist"`.
- A temporary published-tally snapshot rendered four vote records and a
  published `promote` tally with quorum met.
- The committed snapshot remains honest: 0 of 4 seats, 0 ballots, no invented
  voters.
- After the hardening pass, the live `/community` page at the preview URL
  showed the refreshed snapshot hash `e00ffddfcd746b7b...` and these steps:
  1. Nominate (current, 0 of 4 seats confirmed, nominations open), 2. Fix
  roster (0 of 4 seats filled, the roster freezes when ballots open), 3. Cast
  ballots (0 ballots recorded, ballots are closed), 4. Publish tally (no
  ballot is open, so no tally is pending). The hero and binding note still
  read the maintainer decision and open roster collection.

## Hardening pass

A review of the flow found integrity and edge gaps. All are fixed and pinned by
tests.

- **Roster recusal is enforced.** A roster entry with `coi.recusal: true` must
  cast `abstain` with `coi.recusal: true`. `add_ballot`, `vote_errors`, and
  `quorum_met` enforce the rule, and a recused seat is excluded from the quorum
  denominator.
- **Seat integrity.** `vote_errors` requires each ballot's `role` to match the
  voter's roster seat, so a hand-edited ballot cannot satisfy another role's
  quorum.
- **Tally consistency.** `structure_errors` recomputes counts, `by_role`,
  `quorum_met`, and `result` from the recorded votes via `tally_from_votes` and
  rejects a mismatch. `closed` requires a published tally; `open` requires a
  full, fixed roster and no published tally; `ballots_open` and `roster_open`
  cannot both be true. `real_votes_ready` refuses a blocked tally.
- **Maintainer decision guards.** `record_maintainer_decision` refuses recorded
  ballots, an open ballot, or a full roster, and `maintainer_decision_ready`
  and `structure_errors` reject a hand-edited maintainer decision over
  recorded ballots.
- **Transactional writes.** Every `lane_vote_collect` write validates a deep
  copy first and commits only after validation passes, so a refused call
  leaves the packet unchanged. `add_ballot` requires
  `collection.ballots_open=true`.
- **Community sign-off path.** The flow no longer dead-ends at the tally.
  `lane_vote_collect signoff --role maintainer|release-maintainer` records a
  sign-off on a keep or promote tally with quorum met.
  `lane_vote_collect community-decide` requires both sign-offs and records
  `decision.authority: community`, `decision.community_vote: true`,
  `binding: true`, and `default_changed: false`. Opening a new ballot clears
  the earlier sign-offs; the old maintainer decision stays as history.
  `lane_promotion_gate` now checks the sign-off for the active decision path.
- **Generator validation.** `experiments.community_store.build_records` runs
  `structure_errors` and `vote_errors` on the packet before it builds records,
  so an inconsistent packet fails closed there too. The regenerated snapshot
  refreshes the stored evidence hash after the `docs/PROMOTION.md` edit; record
  count stays 26.
- **Page edge cases.** `snapshotStage` returns a new `inconsistent` stage for
  contradictory fields (for example a published tally while ballots are open)
  and the hero, binding note, roster status, and steps all treat it as not
  current. `flowSteps` in `communityFlow.js` now owns the step copy, fixing
  the old step 4 text ("Waiting for the ballot window to close") at the
  committed closed-ballot stage; step 3 and 4 copy now match the real stage.
  The binding card shows `unknown` when the field is absent. `cleanHandle`
  strips all leading `@`; confidence accepts only decimal strings; text fields
  have length limits and the issue link is refused above 8,000 characters; a
  roster-recused seat auto-selects abstain and recusal and the ballot must
  match.
- **Docs:** `docs/VOTES.md` and `docs/COMMUNITY.md` document the sign-off and
  community-decision commands, roster recusal rules, transaction validation,
  and the inconsistent-stage page behavior.

## Visual baselines

`npm run eyes:update` refreshed the 14 changed slots under `chrome@159.0.8154.59`: the 10 desktop slots whose nav now shows `Community`, and the 4 `/community` slots (desktop and mobile, dark and light). The 10 mobile slots for unchanged routes stayed byte-identical. `npm run eyes:check` then passed all 24 slots. The hardening pass changed the step copy, so `npm run eyes:update` refreshed the 4 `/community` slots again; the other 20 slots stayed byte-identical. `npm run eyes:gate` reports 24 artifacts explained by 12 ledger rows, and `npm run eyes:check` passes all 24 slots.

## Checks

- `python3 scripts/task_ids.py check`
- `python3 scripts/check_docs.py`
- `python3 scripts/live_frame.py --check`
- `npm run sync:check`
- `npm run content`
- `npm run build`
- focused Python tests (55 passed): `test_lane_vote_packet.py`,
  `test_lane_vote_collect.py`, `test_lane_promotion_gate.py`,
  `test_community_store.py`, `test_community_web.py`; plus
  `test_web_marketing.py` and `test_web_contract.py`
- Node tests: `tests/community_flow.test.mjs`,
  `tests/community_reader.test.mjs` (22 passed)
- CLI smoke on a temp packet copy: four `roster-add`, `open`, four `ballot-add`,
  `tally`, two `signoff`, `community-decide`, then `--validate` reports
  `status=decided`, 4 roster, 4 votes, quorum met, `signoff_ready=true`,
  `decision.authority=community`, `binding=true`, `default_changed=false`
- `npm run eyes:gate`
- `npm run eyes:check` (24 slots, `chrome@159.0.8154.59`)
- `git diff --check`

## Pin test and merge

A follow-up commit `cce75d06` added a test in `tests/community_flow.test.mjs`
that pins `ROLE_ORDER` and the `KEEP`, `PROMOTE`, `ABSTAIN` option IDs to
`roles[].id` and `ballot.options[].id` in `labs/data/lane_vote_packet.json`.
With the pin test the Node run is 23 passed (`tests/community_flow.test.mjs`
and `tests/community_reader.test.mjs`), and the focused Python run is 75
passed. The check counts above are the hardening-pass checkpoint before that
commit.

PR #225 merged into `staging` at `45cf6fc3` (`staging`/`main` tree `7b82d776`).
The public snapshot did not change: 26 records, roster 0 of 4, ballots closed,
and `binding: true` only for the recorded 2026-12-16 maintainer decision.
