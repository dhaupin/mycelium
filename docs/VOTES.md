---
permalink: votes
layout: default
title: "Lane vote packet"
description: "The real-vote packet for the 7+5 lane proposal, with roster, conflict-of-interest, quorum, and authority rules."
---

# Lane vote packet

This is the real-vote packet for the 7+5 lane proposal. It defines who may vote,
what they are voting on, how a ballot is cast, how conflicts of interest are
declared, and when a result could bind.

**Status: `awaiting-votes`; roster collection open, ballots closed.** No
roster entries, no ballots, no sign-off. Nominate one real person per role in
[issue #119](https://github.com/dhaupin/mycelium/issues/119). The default
remains `e8.v1.d64.b8.q6.r5` (6+5). Machine-readable packet:
`labs/data/lane_vote_packet.json`.

**C1 shipped; roster collection is open.** The community layer now stores
roster, proposals, ballots, and receipts in MyceliumDB and exports a read-only
`MYCS3` snapshot for the site. Ballots open only after all four seats are filled
and the roster is fixed. No vote is solicited before that point.

The T41 role panel was a **simulation**. It is calibration for this packet, not
community input, and it carries no authority. See
[PROMOTION.md](/mycelium/promotion).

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

This packet asks whether 7+5 should become the default for **new** collections
in a future release. It does not rewrite an existing collection.

## The four voting roles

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
are not ballots. If the project later decides those roles need seats, that is a
packet change made before the ballot opens, not a mid-vote expansion.

## Roster and eligibility

The roster is **empty as collection opens**. There are no names, aliases, or
generated voters in this packet. Nominate at
[issue #119](https://github.com/dhaupin/mycelium/issues/119), or add a confirmed
entry with `python -m experiments.lane_vote_collect roster-add`.

- One real person per role by default; one person holds at most one seat.
- A voter joins by opening a pull request to `staging` that adds
  `{voter_id, role, coi}` to `eligibility.roster` **before** `status` becomes
  `open`.
- A maintainer checks that the handle is a real person, the role is declared,
  and the seat is not double-filled.
- The roster is fixed at `open`. Late additions do not count for this ballot.
- The roster (minus pre-declared recusals) is the quorum denominator. An empty
  roster cannot meet quorum.

## Ballot

| choice | effect |
| --- | --- |
| `keep-e8.v1.d64.b8.q6.r5` | Keep 6+5 as the default. |
| `promote-e8.v1.d64.b8.q7.r5` | Promote 7+5 for new collections in a future release. |
| `abstain` | Recorded, but not counted toward quorum or the majority. |

Every ballot carries `voter_id`, `role`, `choice`, `confidence` (0 to 1),
`reason`, and a conflict-of-interest declaration. A vote is cast by a pull
request to `staging` that appends one object to `votes`. The reviewer checks the
public handle, the role, the declaration, and that the ballot is the voter's own.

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

## Conflict of interest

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
   recorded and excluded from the quorum denominator.
4. A material interest discovered after the close voids that ballot and forces
   a re-tally.
5. A false declaration voids the ballot and is recorded in the packet notes.

## Quorum and tally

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

The packet records `tally.state: "not-tallied"` until the ballot closes. A
published tally must match the recorded votes and the fixed roster.

## Authority boundary

This packet is **advisory** today. `binding` is `false` and `default_changed` is
`false`.

A binding promotion requires all of:

1. `status: closed` with a published tally and quorum met;
2. no invalid ballots and no unresolved blocking objection;
3. every evidence gate true in `labs/data/lane_gate.json`;
4. release-maintainer sign-off recorded in `signoff`;
5. maintainer sign-off recorded in `signoff`;
6. a release that updates `CHANGELOG.md`, `labs/LANE_DEFAULT.md`,
   `labs/data/lane_default.json`, and the default codec constant.

Only the maintainer and release maintainer may mark a packet binding, and only
after the tally is public. Sign-off is not a vote and does not replace quorum.

This packet cannot change the default, rewrite an existing collection, treat the
T41 simulation as real votes, treat a comment or reaction as a ballot, or skip
a release.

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
preprocessing-sensitive. Voters should read that as evidence, not as a promise.

## Validate and reproduce

```bash
python -m experiments.lane_vote_packet --validate
python -m experiments.lane_vote_collect status
python -m experiments.lane_promotion_gate
python -m pytest -q tests/test_lane_vote_packet.py tests/test_lane_vote_collect.py
```

The validator checks the packet structure, ballot fields, roster rules, and
evidence paths. It does not cast, generate, or infer votes.

## What is missing

- A real named roster with conflict-of-interest declarations.
- Real ballots from those voters.
- A published tally.
- Maintainer and release-maintainer sign-off.
- The release itself.

Until then, 6+5 stays the default and the 7+5 evidence remains a proposal.
