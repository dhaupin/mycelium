# T225 - Maintainer decision for the 6+5 default

Date: 2026-12-16
Status: recorded
Packet: `labs/data/lane_vote_packet.json`

## Decision

The maintainer keeps `e8.v1.d64.b8.q6.r5` (6+5) as the default for new
collections. The 7+5 proposal remains evidence, not a default. No migration is
authorized.

## Authority

The project does not have four distinct real voters. Filling the four seats with
aliases, shared accounts, or same-owner accounts would make the tally look like
community consent when it is not. The packet therefore records a
single-maintainer decision:

| field | value |
| --- | --- |
| status | `decided` |
| authority | `maintainer` |
| decided by | `dhaupin` |
| result | `keep-e8.v1.d64.b8.q6.r5` |
| community vote | `false` |
| quorum met | `false` |
| binding | `true` for the maintainer decision |
| default changed | `false` |

The four-seat community vote remains defined in the packet for a future attempt.
Issue #119 stays open as the recruitment path if four distinct real people join.

## Evidence reviewed

- `labs/data/lane_gate.json`
- `labs/data/lane_real_report.json`
- `labs/data/lane_second_corpus.json`
- `labs/data/lane_node_conformance.json`
- `labs/reports/vant_shard_75_parity.json`
- `docs/MIGRATION.md`

The 7+5 evidence gates pass, but a default change still needs a release; no
release changes the default lane.

## Tooling

`experiments.lane_vote_collect` adds:

- `record_maintainer_decision(packet, decided_by, result, basis)`.
- `maintainer-decide` on the CLI.

The function requires a maintainer sign-off, refuses to override recorded
ballots, and validates the packet before saving.

```bash
python -m experiments.lane_vote_collect maintainer-decide \
  --decided-by dhaupin \
  --result keep-e8.v1.d64.b8.q6.r5 \
  --basis "No four-person real roster exists; keep the 6+5 default."
```

## Verification

```bash
python -m experiments.lane_vote_packet --validate
python -m experiments.lane_vote_collect status
python -m experiments.lane_promotion_gate
python -m pytest -q tests/test_lane_vote_packet.py tests/test_lane_vote_collect.py tests/test_lane_promotion_gate.py
```

The gate reports `maintainer_decision=true`, `maintainer_signoff=true`,
`ready_for_binding=true`, `binding=true`, and `default_changed=false`.

## Consequences

- `binding` means the recorded maintainer decision is authoritative. It does not
  mean a community vote passed.
- Readers must check `decision.authority` and `decision.community_vote`.
- The site and docs must say "maintainer decision" and must not claim community
  support.
- A future community packet must use four distinct real people and a fresh
  roster. This packet cannot be retrofitted into a community mandate.
