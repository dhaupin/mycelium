---
permalink: votes
layout: default
title: "Lane decision packet"
description: "The T52 lane-default decision: a maintainer decision for 6+5, with the four-seat community vote reserved for a future packet."
---

# Lane decision packet

This packet records the decision on the 7+5 lane proposal. It defines who may
vote, what they are voting on, how a ballot is cast, how conflicts of interest
are declared, and when a result could bind.

**Status: `decided` by maintainer decision; default unchanged; roster
collection open.** The maintainer recorded a single-authority decision to keep
`e8.v1.d64.b8.q6.r5` (6+5) on 2026-12-16. `binding` is `true` for that
decision. It does **not** mean a community vote passed: `community_vote` is
`false`, `quorum_met` is `false`, the roster is empty, and ballots are closed.

Roster collection reopened on 2026-12-22 at `/community`. The project still
has no four distinct real voters, so the roster is 0 of 4 seats filled.
Aliases, same-owner accounts, and generated voters are not used. The four-seat
community vote remains defined below and opens when four real people fill the
four seats. Machine readable packet: `labs/data/lane_vote_packet.json`.

The T41 role panel was a **simulation**. It is calibration for this packet, not
community input, and it carries no authority. See
[PROMOTION.md](/mycelium/promotion).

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

The basis is recorded in the packet. In short: the 7+5 evidence gates pass, but
a default change still needs a real community roster or an explicit maintainer
decision. The maintainer kept 6+5 for new collections and did not authorize a
migration.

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

The four-seat vote in this packet opens when four distinct real people fill
the four seats. Roster collection is open now. The roles, ballot,
conflict-of-interest rules, and quorum below stay in the packet for that vote. Role ids are fixed by `ROLE_IDS` in
`experiments/lane_vote_packet.py`; renaming a seat, such as `hobbyist` to
`application-developer`, requires a code change before a future ballot opens,
not a data-only packet edit.

Each role holds one seat and one ballot. A ballot answers that role's question,
not a general popularity question.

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

1. **Recruit in public.** Link [issue #119](https://github.com/dhaupin/mycelium/issues/119)
   and `/community` where the role's users actually are: local-first database
   users for `hobbyist`, edge/serverless maintainers for `edge-maintainer`,
   release and support maintainers for `release-maintainer`, and retrieval or
   benchmark reviewers for `accuracy-reviewer`. A nomination is not a ballot.
2. **Nominate.** The nominee submits the form on `/community`; its
   confirmations are first-person statements. A supporter who wants to suggest
   someone should comment on #119 instead of checking the nominee's boxes. A
   nomination can also use `.github/ISSUE_TEMPLATE/lane_vote_nomination.md` or
   a comment on #119 with the public handle, one role, relevant experience,
   and any conflict of interest. Do not nominate an alias, a shared account, or
   a second account for the same person.
3. **Confirm.** A maintainer checks that the handle is a real person, the role
   is declared, the seat is free, and the nominee did not author the candidate
   lane or the evidence being voted on.
4. **Add the roster entry.** A maintainer records the confirmed entry with
   `python -m experiments.lane_vote_collect roster-add --voter-id HANDLE
   --role ROLE --coi-detail "none or the specific relationship"`; add
   `--relationship TEXT` for each relationship and `--recusal` when the seat is
   recused. The nominee can instead open a pull request to `staging` that adds
   `{voter_id, role, coi}` to `eligibility.roster` and keeps
   `eligibility.roster_status` correct (`filled` once all four seats are
   filled). A hand edit must pass
   `python -m experiments.lane_vote_packet --validate`. The entry must land
   **before** `status` becomes `open`.
5. **Freeze the roster.** When four seats are filled, run
   `python -m experiments.lane_vote_collect open` to set `status: open` and
   freeze the roster. Late additions do not count for this ballot. Rebuild the
   snapshot so `/community` shows the frozen roster.
6. **Collect ballots.** The voter submits the ballot form on `/community`,
   which opens a prefilled GitHub issue with the exact ballot object. A
   maintainer records the reviewed ballot with
   `python -m experiments.lane_vote_collect ballot-add --voter-id HANDLE
   --choice CHOICE --confidence 0.8 --reason "answer to the role question"
   --coi-detail "none or the specific relationship"`; add `--relationship
   TEXT` for each relationship, `--recusal` for a recusal, and
   `--blocking-objection --objection TEXT` for a blocking objection. A pull
   request that appends the same object to `votes` and updates `vote_count` is
   also valid if it passes
   `python -m experiments.lane_vote_packet --validate`. An issue, comment, or
   unmerged pull request is not a recorded ballot. Use a fixed window (for
   example seven days) and record the close time in the packet.
7. **Tally and sign off.** `python -m experiments.lane_vote_collect tally`
   closes the ballot and publishes the counts, quorum, and result. Quorum is
   75% of the fixed roster casting a non-abstaining ballot, rounded up, with
   at least one non-abstaining ballot per role. A simple majority decides; a
   tie keeps the status quo; a blocking objection stops promotion until
   resolved. A keep or promote tally with quorum met can then record both
   sign-offs with
   `python -m experiments.lane_vote_collect signoff --role maintainer --name HANDLE --basis TEXT`
   and `--role release-maintainer`. Run
   `python -m experiments.lane_vote_collect community-decide --decided-by HANDLE --basis TEXT`
   to record the signed tally as the packet decision. The tally stays advisory
   until that step. Rebuild the snapshot after the decision so `/community`
   shows the published result.
8. **Release only if the result changes the default.** A promote result needs
   the recorded community decision, then a release that updates the default
   artifacts.

If fewer than four real people join, keep the current maintainer decision or
leave the packet `awaiting-votes`. Do not lower quorum, reuse one person across
seats, or generate voters to make the packet look complete.

### Roster and eligibility

Roster collection is open with 0 of 4 seats confirmed. Nominate through the
form on `/community` or at
[issue #119](https://github.com/dhaupin/mycelium/issues/119), and add a
confirmed entry with `python -m experiments.lane_vote_collect roster-add`.

- One real person per role by default; one person holds at most one seat.
- A voter joins when a maintainer records them with `roster-add`, or by a pull
  request to `staging` that adds `{voter_id, role, coi}` to
  `eligibility.roster` and keeps `roster_status` correct, **before** `status`
  becomes `open`.
- A maintainer checks that the handle is a real person, the role is declared,
  and the seat is not double-filled.
- The roster is fixed at `open`. Late additions do not count for this ballot.
- The roster (minus seats with a pre-declared `coi.recusal: true`) is the
  quorum denominator. A recused seat must cast `abstain` with `coi.recusal:
  true`. An empty or fully recused roster cannot meet quorum.
- Aliases, shared accounts, and accounts controlled by the same person are not
  a roster.

### Ballot

| choice | effect |
| --- | --- |
| `keep-e8.v1.d64.b8.q6.r5` | Keep 6+5 as the default. |
| `promote-e8.v1.d64.b8.q7.r5` | Promote 7+5 for new collections in a future release. |
| `abstain` | Recorded, but not counted toward quorum or the majority. |

Every ballot carries `voter_id`, `role`, `choice`, `confidence` (0 to 1),
`reason`, and a conflict-of-interest declaration. Submit a ballot through the
`/community` form, which opens a prefilled GitHub issue, or open a pull request
to `staging` that appends one object to `votes` and updates `vote_count`. A
maintainer checks the public handle, the role, the declaration, and that the
ballot is the voter's own, then records it with
`python -m experiments.lane_vote_collect ballot-add`.

```json
{
  "voter_id": "<public handle>",
  "role": "<hobbyist|edge-maintainer|release-maintainer|accuracy-reviewer>",
  "choice": "<keep-e8.v1.d64.b8.q6.r5|promote-e8.v1.d64.b8.q7.r5|abstain>",
  "confidence": 0.0,
  "reason": "<answer the role question in one or two sentences>",
  "coi": {
    "declared": true,
    "relationships": [],
    "recusal": false,
    "detail": "<none or the specific relationship>"
  },
  "blocking_objection": false,
  "objection": "<required when blocking_objection is true>"
}
```

A `reason` that only restates a metric is not an answer to the role question.
The point of the split is to surface the byte, migration, and accuracy
tradeoffs separately.

### Conflict of interest

The declaration is mandatory and is made before the vote.

Material interests include:

- employment, contract, or grant funding from an organization that ships or
  depends on this lane;
- authorship of the candidate lane, the sweep, the second-corpus run, or this
  packet;
- a financial interest in the outcome;
- a close personal or reporting relationship with another voter or the proposal
  author;
- any other interest a reasonable reviewer would want disclosed.

Rules:

1. `coi.declared` must be `true`. A missing or false declaration makes the
   ballot invalid.
2. Anyone who authored the candidate lane or the evidence being voted on is
   ineligible to vote on it. If they hold a seat, they must recuse.
3. A recusal sets `choice` to `abstain` and `coi.recusal` to `true`. It is
   recorded and excluded from the quorum denominator. A roster entry can
   declare `coi.recusal: true` before the ballot opens; that seat's ballot
   must then use `abstain` with `coi.recusal: true`.
4. A material interest discovered after the close voids that ballot and forces
   a re-tally.
5. A false declaration voids the ballot and is recorded in the packet notes.

### Quorum and tally

Quorum is met when:

- at least 75% of the fixed roster casts a **non-abstaining** ballot, rounded
  up; and
- each of the four roles has at least one non-abstaining ballot.

With one seat per role, a four-person roster needs three non-abstaining
ballots. Abstentions are recorded but do not count toward quorum or the
majority. Recusals are excluded from the denominator.

The tally follows these rules:

- A simple majority of non-abstaining ballots decides.
- A tie means **keep** the status quo.
- No non-abstaining ballots means no decision; the status quo stands.
- Any voter may file a blocking objection. It stops promotion even if the count
  passes, until it is resolved or withdrawn in a new packet.
- Invalid ballots are excluded from the counts and listed in the notes.
- The recorded votes are the record. A changed vote is a new entry that marks
  the first as superseded; it is not a silent edit.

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
It cannot use aliases or same-owner accounts as a roster, cannot claim quorum,
and cannot skip a release. `default_changed` stays `false` until a release
actually changes the default. `maintainer-decide` refuses a packet with
recorded ballots, an open ballot, or a full roster. Opening a ballot starts a
new community round and clears the earlier sign-offs; the old maintainer
decision stays as history.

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

The validator checks the packet structure, ballot fields, roster and recusal
rules, tally counts against the recorded votes, sign-off shape, and evidence
paths. Every collection write validates a copy first, so a refused call leaves
the packet unchanged. It does not cast, generate, or infer votes.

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
page reads the generated snapshot, so after any recorded change run:

```bash
python -m experiments.lane_vote_collect status
python -m experiments.community_store
python -m experiments.lane_vote_packet --validate
```

Commit the packet with the regenerated `labs/data/community/` files and their
`web/public/data/community/` copies. `tests/test_community_store.py` fails if
the committed snapshot does not match the current sources. `npm run build`
renders the new snapshot into the site. A GitHub issue or unmerged pull
request is not a record; only the packet is.

## What is missing

- A real four-person roster with conflict-of-interest declarations. Collection
  is open; 0 of 4 seats are confirmed at `/community`.
- Real ballots from those voters. Ballots stay closed until the roster is fixed.
- A published community tally.

None of those are required for the recorded maintainer decision. They are
required before anyone may claim community consent. The default remains 6+5.
