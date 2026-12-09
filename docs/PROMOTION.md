# Lane promotion

A lane is a versioned codec, and "default" is a compatibility promise. Promotion
is a reviewed decision, not a popularity contest and not an automatic metric
winner.

## Current dry run (T41)

This is the first initialization of the mechanism. It is deliberately a
**simulated role panel**, not a community vote.

- Proposal: `e8.v1.d64.b8.q6.r5` → `e8.v1.d64.b8.q7.r5`
- Real holdout: +0.6 recall points, MSE 5.13e-06 → 1.24e-06
- Cost: +8 B/code, +8.6% size
- Simulated ballot: **13 keep / 11 promote / 0 abstain**, quorum met
- Recommendation: **keep 6+5**; advisory only
- Binding: **false**; the default has not changed

Role split:

| role | keep | promote |
| --- | ---: | ---: |
| hobbyist | 4 | 0 |
| edge-maintainer | 4 | 0 |
| release-maintainer | 4 | 0 |
| accuracy-reviewer | 0 | 4 |
| agent-developer | 0 | 4 |
| community-reviewer | 1 | 3 |

The split is the useful output: byte/migration roles say 8 B and a default change
are not worth 0.6 points; accuracy roles say the MSE and recall gain are cheap.
That is a real tradeoff, not a mystery score.

## T42 evidence update

The 7+5 candidate now has a second-corpus/larger-holdout result. On sklearn
digits (64D, 1,197 fit / 600 queries, seeds 7/11/23), 168/168 lane evaluations
passed and 24 lanes appeared on a per-seed Pareto frontier. 7+5 gained **+0.60
recall points** for **+8 B/code** and cut mean MSE from 0.01125 to 0.00264.
This is image-pixel modality, not text evidence; 20 Newsgroups and Olivetti
downloads returned HTTP 403. Default remains 6+5.

Remaining before a binding vote: real role votes with conflict-of-interest
disclosure, migration note review, maintainer/release sign-off. See
[MIGRATION.md](MIGRATION.md).

## Mechanism

### 1. Proposal

A proposal names `from`, `to`, scope, byte delta, recall delta, MSE delta, and
evidence paths. It must say whether existing collections are rewritten. They are
not, unless a separate migration is proposed.

### 2. Evidence gate

A binding vote requires:

- schema-valid `LaneSpec`
- Python conformance
- Node conformance on the same bytes
- fixed-corpus score row
- real-corpus holdout with disjoint fit/query splits
- a second real corpus or a larger held-out set
- no failed lanes in the candidate sweep

The T41 dry run fails the Node and second-corpus gates. That is why it remains
advisory even though the simulated quorum was met.

### 3. Ballot

Voters are roles, not anonymous popularity counts:

- hobbyist / local storage
- edge maintainer / free-tier budget
- release maintainer / migration and support
- accuracy reviewer / retrieval quality
- agent developer / nested search and tool loops
- community reviewer / reproducibility and evidence

Each vote carries `choice`, `confidence`, `reason`, and a conflict-of-interest
field in a real ballot. Simulated votes are labeled as simulated.

### 4. Quorum and decision

- Quorum: 75% of non-abstaining eligible votes.
- Advisory result: simple majority of cast votes.
- Binding result: quorum + maintainer and release sign-off + every evidence gate.
- No silent default rewrite. Old lanes stay readable; new collections choose the
  new default only after a release.
- A blocking objection stops promotion even if the count passes.

### 5. Release

A binding promotion updates the release notes, changelog, `LANE_DEFAULT.md`,
`labs/data/lane_default.json`, and the default codec constant. It never rewrites
an existing collection.

## First-init extraction

The first run gives us more than a tally:

1. **A tested objection list.** The byte and migration roles are the swing
   votes, not the accuracy roles.
2. **A concrete evidence queue.** Node conformance and a second real corpus are
   the two hard blockers.
3. **A calibration target.** Real voters can be compared with the simulated
   role split rather than replacing it with an unexplained number.
4. **A safe boundary.** The page and JSON say `binding: false`; nobody can
   mistake the simulation for a default change.
5. **A reusable artifact.** The proposal, votes, tally, objections, and next
   gates are one JSON file plus one generated page.

## Jev adapter

The panel uses a Jev-shaped choice model: options, utility weights, confidence,
and per-voter reasons. This environment has no `JEV_API_KEY` and no
`typesafe-sdk`, so Jev was **not called**. The `jev` block in
`labs/data/lane_promotion_vote.json` records `available: false`, `used: false`.

When a key exists, a Jev adapter should classify each voter's role-specific
question against the candidate set, then keep the same quorum, evidence, and
sign-off rules. Model output is not authority; the rules are.

## Reproduce

```bash
python -m experiments.lane_promotion --force
python -m experiments.build_web
```

Artifacts:

- `labs/data/lane_promotion_vote.json`
- `web/data/lane_promotion_vote.json`
- `web/lanes.html`
- `labs/LANE_DEFAULT.md`
