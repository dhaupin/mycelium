### Changed
- The community nomination path moved off the closed collection thread: `docs/VOTES.md`, `docs/PROMOTION.md`, `docs/COMMUNITY.md`, `README.md`, the lab PRDs, the `/community` page, `labs/data/lane_vote_packet.json`, and the simulated vote receipt now point at the `lane_vote_nomination` issue template. The roster stays empty and ballots stay closed; nothing about the recorded maintainer decision changes.

### Fixed
- `scripts/pr_contract.py` no longer calls a task-key span malformed. A title such as `post-PR #243 follow-ups (T375-T382)` names a range, so the gate now reports the missing declaration and its remedy instead of pointing at the title. Legacy `T1-T254` spans behave the same way.
