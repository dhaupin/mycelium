# T224 - T42/T52 roster collection opened

> Superseded by T225. The project does not have four distinct real voters, so
> the packet now records a single-maintainer decision to keep 6+5. Issue #119
> remains the future recruitment path. See
> [T225_MAINTAINER_DECISION.md](./T225_MAINTAINER_DECISION.md).

C1 shipped, so ADR-53 no longer blocks community collection. Roster collection
opened at https://github.com/dhaupin/mycelium/issues/119; ballots stayed closed
because four real seats were never filled.

## State at T224 (historical)

| item | value |
| --- | --- |
| packet | `labs/data/lane_vote_packet.json` |
| status | `awaiting-votes` |
| roster status | `collecting` |
| roster entries | 0 |
| ballots | 0 |
| ballots open | false |
| binding | false |
| default changed | false |

The packet allows a partial roster while `status=awaiting-votes`. It still
rejects ballots and a published tally before the roster is fixed.

## Collection path

`experiments/lane_vote_collect.py` writes only explicit roster entries and
ballots:

```bash
python -m experiments.lane_vote_collect status
python -m experiments.lane_vote_collect roster-add --voter-id HANDLE --role hobbyist --coi-detail "none"
python -m experiments.lane_vote_collect open
python -m experiments.lane_vote_collect ballot-add --voter-id HANDLE --choice keep-e8.v1.d64.b8.q6.r5 --confidence 0.8 --reason "..." --coi-detail "none"
python -m experiments.lane_vote_collect tally
```

`open` refuses an incomplete roster. `ballot-add` refuses a voter who is not on
the fixed roster or a ballot before `status=open`. `tally` publishes the
counts, quorum, and result but does not set `binding` or change the default.

## Evidence

- `tests/test_lane_vote_collect.py` (7) covers roster fill, duplicate and
  overfilled seats, ballots before open, incomplete open, a full keep/promote
  tally, a blocking objection, and recusal.
- `tests/test_lane_vote_packet.py` (9) still passes.
- `labs/data/community/community.mycs` is regenerated with
  `roster_status=collecting` and `ballots_open=false`.
- `npm run build` renders `/community` and the `/lab` nav entry.
