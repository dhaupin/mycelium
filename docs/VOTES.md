---
permalink: votes
layout: default
title: "Lane decision packet"
description: "The T52 lane-default decision: a maintainer decision for 6+5, with the four-seat community vote reserved for a future packet."
---

# Lane decision packet

This packet records the decision on the 7+5 lane proposal: who may vote, what
is being voted on, ballot rules, conflict-of-interest rules, and when a result
binds.

**Status: `decided` by maintainer decision; default unchanged; roster
collection open.** The maintainer decided on 2026-12-16 to keep
`e8.v1.d64.b8.q6.r5` (6+5); `binding` is `true` for that decision. It does
**not** mean a community vote passed: `community_vote` and `quorum_met` are
`false`, the roster is empty, and ballots are closed.

Roster collection reopened on 2026-12-22 at `/community`; the roster is 0 of 4
seats filled. Aliases, same-owner accounts, and generated voters are not used.
The four-seat community vote below opens when four real people fill the seats.
Machine-readable packet: `labs/data/lane_vote_packet.json`.

The T41 role panel was a **simulation** for calibration, not community input or
authority. See [PROMOTION.md](/mycelium/promotion).

## Current decision

| item | value |
| --- | --- |
| authority | `maintainer` |
| decided by | `dhaupin` |
| decided at | `2026-12-16` |
| result | `keep-e8.v1.d64.b8.q6.r5` |
| community vote | `false` |
| quorum met | `false` |
| default changed | `false` |

The 7+5 evidence gates pass, but a default change needs a real community
roster or an explicit maintainer decision. The maintainer kept 6+5 for new
collections and did not authorize a migration.

## What is being decided

| item | value |
| --- | --- |
| from | `e8.v1.d64.b8.q6.r5` (6+5) |
| to | `e8.v1.d64.b8.q7.r5` (7+5) |
| scope | new collections only; existing collections keep their lane |
| size | +8 B/code (+8.6%) |
| recall | first holdout +0.60 pt; second standardized +0.60 pt (raw +0.02) |
| MSE | 5.13e-06 to 1.24e-06 on the first holdout |
| migration | [MIGRATION.md](/mycelium/migration), not authorized |

The decision keeps 6+5. The 7+5 proposal remains evidence, not a default.

## Future community vote

The four-seat vote opens when four distinct real people fill the seats; roster
collection is open now. Role ids are fixed by `ROLE_IDS` in
`experiments/lane_vote_packet.py`; renaming a seat (such as `hobbyist` to
`application-developer`) needs a code change before a ballot opens, not a
data-only packet edit. Each role holds one seat and one ballot, answering that
role's question rather than a general popularity question.

| role | question | mandate |
| --- | --- | --- |
| hobbyist | Is the gain worth 8 more bytes per code and a new default? | Personal and small-archive use on a laptop or single node. |
| edge-maintainer | Does +8.6% code size break a storage, cache, or transfer budget? | Free-tier storage, cache, transfer, and cold-start budgets. |
| release-maintainer | Is the migration and support burden acceptable, and is the release ready? | Default changes, migration, support, and release notes. |
| accuracy-reviewer | Is the recall and MSE gain real and robust across both corpora? | Retrieval quality and evidence review. |

`agent-developer` and `community-reviewer` appear in the T41 simulation but are
**observers** here: no seat, no ballot weight. Public comments are welcome and
are not ballots.

### How to build a real roster

The packet cannot create voters. A real roster needs four distinct people who
each agree to take one seat. The path is public and auditable:

1. **Recruit in public.** Share the
   [nomination template](https://github.com/dhaupin/mycelium/issues/new?template=lane_vote_nomination.md)
   and `/community` with the role's users: local-first database users
   (`hobbyist`), edge/serverless maintainers (`edge-maintainer`), release and
   support maintainers (`release-maintainer`), and retrieval/benchmark reviewers
   (`accuracy-reviewer`). A nomination is not a ballot.
2. **Nominate.** The nominee submits the `/community` form (confirmations are
   first-person statements). To suggest someone, open a nomination issue from
   `.github/ISSUE_TEMPLATE/lane_vote_nomination.md` instead of checking their
   boxes; state the public handle, one role, experience, and any conflict of
   interest. No aliases, shared accounts, or second accounts.
3. **Confirm.** A maintainer checks that the handle is a real person, the role
   is declared, the seat is free, and the nominee did not author the candidate
   lane or the evidence being voted on.
4. **Add the roster entry.** Record it with
   `python -m experiments.lane_vote_collect roster-add --voter-id HANDLE
   --role ROLE --coi-detail "none or the specific relationship"` (add
   `--relationship TEXT` per relationship and `--recusal` for a recused seat).
   Or open a PR to `staging` adding `{voter_id, role, coi}` to
   `eligibility.roster` and keeping `eligibility.roster_status` correct
   (`filled` once all four seats fill). Hand edits must pass
   `python -m experiments.lane_vote_packet --validate`. Entries land **before**
   `status` becomes `open`.
5. **Freeze the roster.** With four seats filled, run
   `python -m experiments.lane_vote_collect open` (`status: open`); late
   additions do not count. Rebuild the snapshot so `/community` shows it.
6. **Collect ballots.** The `/community` ballot form opens a prefilled GitHub
   issue with the exact ballot object. Record a reviewed ballot with
   `python -m experiments.lane_vote_collect ballot-add --voter-id HANDLE
   --choice CHOICE --confidence 0.8 --reason "answer to the role question"
   --coi-detail "none or the specific relationship"`, adding `--relationship
   TEXT`, `--recusal`, or `--blocking-objection --objection TEXT` as needed. A
   PR appending the same object to `votes` and updating `vote_count` is valid
   if `python -m experiments.lane_vote_packet --validate` passes. An issue,
   comment, or unmerged PR is not a ballot. Use a fixed window (for example
   seven days) and record its close time.
7. **Tally and sign off.** `python -m experiments.lane_vote_collect tally`
   closes the ballot and publishes counts, quorum, and result. Quorum is 75% of
   the fixed roster casting non-abstaining ballots, rounded up, with at least
   one per role; simple majority decides, a tie keeps the status quo, and a
   blocking objection stops promotion until resolved. With quorum met, record
   both sign-offs with
   `python -m experiments.lane_vote_collect signoff --role maintainer --name HANDLE --basis TEXT`
   and `--role release-maintainer`, then run
   `python -m experiments.lane_vote_collect community-decide --decided-by HANDLE --basis TEXT`.
   The tally is advisory until that step; rebuild the snapshot afterward.
8. **Release only if the result changes the default.** A promote result needs
   the recorded community decision, then a release that updates the default
   artifacts.

If fewer than four real people join, keep the current maintainer decision or
leave the packet `awaiting-votes`. Do not lower quorum, reuse one person across
seats, or generate voters to make the packet look complete.

### Roster and eligibility

Roster collection is open with 0 of 4 seats confirmed; nominate through
`/community` or the
[nomination template](https://github.com/dhaupin/mycelium/issues/new?template=lane_vote_nomination.md)
and add a confirmed entry with `roster-add` or a PR adding `{voter_id, role, coi}`
to `eligibility.roster` before `status` becomes `open`.

- One real person per role by default, at most one seat per person; aliases,
  shared accounts, and same-owner accounts are not a roster.
- A maintainer checks that the handle is real, the role is declared, and the
  seat is not double-filled.
- The roster is fixed at `open`; late additions do not count.
- The roster minus seats with pre-declared `coi.recusal: true` is the quorum
  denominator; a recused seat must cast `abstain` with `coi.recusal: true`, and
  an empty or fully recused roster cannot meet quorum.

### Ballot

| choice | effect |
| --- | --- |
| `keep-e8.v1.d64.b8.q6.r5` | Keep 6+5 as the default. |
| `promote-e8.v1.d64.b8.q7.r5` | Promote 7+5 for new collections in a future release. |
| `abstain` | Recorded, but not counted toward quorum or the majority. |

Every ballot carries `voter_id`, `role`, `choice`, `confidence` (0 to 1),
`reason`, and a conflict-of-interest declaration. Submit it through the
`/community` form or a pull request that appends one object to `votes` and
updates `vote_count`; a maintainer verifies the handle, role, declaration, and
ownership before recording it with `ballot-add`.

```json
{"voter_id": "<public handle>",
 "role": "<hobbyist|edge-maintainer|release-maintainer|accuracy-reviewer>",
 "choice": "<keep-e8.v1.d64.b8.q6.r5|promote-e8.v1.d64.b8.q7.r5|abstain>",
 "confidence": 0.0,
 "reason": "<answer the role question in one or two sentences>",
 "coi": {"declared": true, "relationships": [], "recusal": false,
         "detail": "<none or the specific relationship>"},
 "blocking_objection": false,
 "objection": "<required when blocking_objection is true>"}
```

A `reason` that only restates a metric is not an answer to the role question.
The point of the split is to surface the byte, migration, and accuracy
tradeoffs separately.

### Conflict of interest

The declaration is mandatory and is made before the vote.

Material interests include:

- employment, contract, or grant funding from an organization that ships or
  depends on this lane;
- authorship of the candidate lane, sweep, second-corpus run, or this packet;
- financial interest in the outcome;
- a close personal or reporting relationship with another voter or the
  proposal author;
- any other interest a reasonable reviewer would want disclosed.

Rules:

1. `coi.declared` must be `true`; a missing or false declaration invalidates
   the ballot.
2. Anyone who authored the candidate lane or the evidence being voted on is
   ineligible to vote on it. If they hold a seat, they must recuse.
3. A recusal sets `choice` to `abstain` and `coi.recusal` to `true`, is
   recorded, and is excluded from the quorum denominator. A roster entry can
   declare `coi.recusal: true` before the ballot opens; that seat's ballot must
   then use `abstain` with `coi.recusal: true`.
4. A material interest discovered after close voids that ballot and forces a
   re-tally.
5. A false declaration voids the ballot and is recorded in the packet notes.

### Quorum and tally

Quorum is met when at least 75% of the fixed roster casts a **non-abstaining**
ballot (rounded up) and each of the four roles has at least one non-abstaining
ballot. With one seat per role, a four-person roster needs three non-abstaining
ballots; abstentions do not count toward quorum or majority, and recusals are
excluded from the denominator.

The tally follows these rules:

- A simple majority of non-abstaining ballots decides; a tie means **keep** the
  status quo; no non-abstaining ballots means no decision and the status quo
  stands.
- Any voter may file a blocking objection; it stops promotion even if the count
  passes, until resolved or withdrawn in a new packet.
- Invalid ballots are excluded and listed in the notes.
- Recorded votes are the record; a changed vote is a new entry marking the first
  superseded, not a silent edit.

## Authority boundary

There are two valid decision paths:

**Community vote**

1. `status: closed` with a published `keep` or `promote` tally and quorum met;
2. no invalid ballots and no unresolved blocking objection;
3. release-maintainer and maintainer sign-off recorded in `signoff` for this
   tally;
4. `python -m experiments.lane_vote_collect community-decide` records
   `status: decided`, `decision.authority: community`,
   `decision.community_vote: true`, `decision.quorum_met: true`, and
   `binding: true`;
5. every evidence gate true in `labs/data/lane_gate.json`;
6. a release that updates `CHANGELOG.md`, `labs/LANE_DEFAULT.md`,
   `labs/data/lane_default.json`, and the default codec constant.

**Maintainer decision**

1. `status: decided` with `decision.authority: maintainer`;
2. `decision.community_vote: false` and `decision.quorum_met: false`;
3. maintainer sign-off recorded in `signoff`;
4. every evidence gate true in `labs/data/lane_gate.json`;
5. a release that updates the default artifacts if the result changes the
   default.

A maintainer decision is not a community vote and must not be described as one.
It cannot use aliases or same-owner accounts as a roster, claim quorum, or skip
a release. `default_changed` stays `false` until a release changes the default.
`maintainer-decide` refuses a packet with recorded ballots, an open ballot, or a
full roster. Opening a ballot starts a new community round and clears earlier
sign-offs; the old maintainer decision stays as history.

## Evidence

| gate | artifact |
| --- | --- |
| gate summary | `labs/data/lane_gate.json` |
| first real corpus | `labs/data/lane_real_report.json` (20 Newsgroups LSA, 2,000 fit / 300 holdout, 56/56 pass) |
| second real corpus | `labs/data/lane_second_corpus.json` (digits 64D, 1,197 fit / 600 holdout, seeds 7/11/23, 168/168 pass) |
| Node conformance | `labs/data/lane_node_conformance.json` (101 B/code, top-1 match) |
| fixed-corpus sweep | `labs/data/lane_sweep_report.json` |
| migration note | [MIGRATION.md](/mycelium/migration) |
| policy | [PROMOTION.md](/mycelium/promotion) |
| T41 simulation (not votes) | `labs/data/lane_promotion_vote.json` |

The digits result is image-pixel modality, not text. A raw-pixel sensitivity
run measured only +0.02 recall points, so the +0.60 result is
preprocessing-sensitive. The evidence is recorded, not promoted.

## Validate and reproduce

```bash
python -m experiments.lane_vote_packet --validate
python -m experiments.lane_vote_collect status
python -m experiments.lane_promotion_gate
python -m pytest -q tests/test_lane_vote_packet.py tests/test_lane_vote_collect.py tests/test_lane_promotion_gate.py
```

The validator checks packet structure, ballot fields, roster/recusal rules,
tally counts, sign-off shape, and evidence paths. Every collection write
validates a copy first, so a refused call leaves the packet unchanged; it never
casts, generates, or infers votes.

To record a future maintainer decision:

```bash
python -m experiments.lane_vote_collect maintainer-decide \
  --decided-by dhaupin \
  --result keep-e8.v1.d64.b8.q6.r5 \
  --basis "what was reviewed and why"
```

To record and sign off a future community tally:

```bash
python -m experiments.lane_vote_collect tally
python -m experiments.lane_vote_collect signoff --role maintainer \
  --name HANDLE --basis "what was reviewed"
python -m experiments.lane_vote_collect signoff --role release-maintainer \
  --name HANDLE --basis "what was reviewed"
python -m experiments.lane_vote_collect community-decide \
  --decided-by HANDLE --basis "what was reviewed"
```

## Publish the snapshot

`lane_vote_collect` writes only `labs/data/lane_vote_packet.json`. The public
page reads the generated snapshot, so after any change run:

```bash
python -m experiments.lane_vote_collect status
python -m experiments.community_store
python -m experiments.lane_vote_packet --validate
```

Commit the packet with regenerated `labs/data/community/` files and their
`web/public/data/community/` copies. `tests/test_community_store.py` rejects a
stale snapshot, and `npm run build` renders it. Only the packet is a record;
an issue or unmerged PR is not.

## What is missing

- A real four-person roster with conflict-of-interest declarations. Collection
  is open; 0 of 4 seats are confirmed at `/community`.
- Real ballots from those voters. Ballots stay closed until the roster is fixed.
- A published community tally.

None of those are required for the recorded maintainer decision. They are
required before anyone may claim community consent. The default remains 6+5.
