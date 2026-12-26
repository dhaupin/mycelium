# T427-OPS (branch prune audit)

Every remote head except `main` and `staging` was checked for orphaned work
before deletion. Method: the GitHub branches API for the head list, the pulls
API with `head=dhaupin:<branch>&state=all` for the PR and its merge state, and
`compare/staging...<branch>` for ahead/behind and the changed-file set. Then the
tip SHA of each branch was compared with the head SHA the PR recorded, which is
the only reliable way to spot commits pushed after a merge: a squash merge
makes every branch look "ahead", so ahead/behind alone proves nothing.

73 heads found, 71 to delete.

## Classification

- 65 merged PR branches. 12 were fully contained in
  `staging` (`ahead_by == 0`); 53 had a squash merge, so their
  original commits never entered the history even though the content did.
- 6 closed-unmerged PR branches. Their content was re-landed through
  other PRs; the check is below.
- 1 merged branch carried a commit pushed after its PR merged: the orphan check
  below.

## Orphan check

`freebuff/codec-followups` merged as PR #234, then moved on to `cd1908f7`
(`perf(web): trim release data from page bundle`), one commit past the PR head.
That commit is 110 commits behind `staging`. Its two implementation files are
byte-identical on `staging`:

| file | orphan | staging | diff lines |
| --- | --- | --- | --- |
| `scripts/generate_releases.py` | 434 lines | 434 lines | 0 |
| `tests/test_releases.py` | 116 lines | 116 lines | 0 |

The rest of the commit (`web/src/data/releases_ui.json` and the page imports)
is also present on `staging`, so the work was re-landed with the same bytes and
nothing is lost by deleting the branch.

The six closed-unmerged PRs were checked the same way, by looking for their
files and a distinctive added line on `staging`:

| PR | branch | evidence on staging |
| --- | --- | --- |
| #236 | `agent/lane-conformance-grid` | `tests/test_lane_conformance_grid.py` present |
| #237 | `agent/lane-rate-floor` | `scripts/lane_rate_floor.py`, `tests/test_lane_rate_floor.py`, `RF-1` in `labs/THEOREMS.md` |
| #238 | `agent/lane-control-coverage` | `experiments/lane_control.py`, `tests/test_lane_control.py` |
| #239 | `agent/agent-ergonomics` | `experiments/doctor.py`, `tests/test_agent_ergonomics.py`, `submission_schema` in `mycelium/lane_lab.py` |
| #240 | `agent/macos-runner-resilience` | `.github/workflows/macos.yml`, arm matrix rows in `test.yml` |
| #242 | `agent/timing-free-report` | `TIMING_FIELDS` in `experiments/lane_sweep.py`, `tests/test_timing_free_report.py` |

Every other merged branch's tip equals the SHA its PR merged, so no commit
existed outside the PR.

## Deleted

Squash-merged branches (53):

| branch | last commit | PR | ahead | files |
| --- | --- | --- | --- | --- |
| `hypha/rd-perf-filtered-search` | 2026-12-18 | #150 | 5 | 11 |
| `sql/t275-t276-60jf7-xvy73` | 2026-12-20 | #153 | 5 | 35 |
| `hypha/0.4.0-overhaul` | 2026-12-20 | #152 | 12 | 176 |
| `hypha/browser-high-recall` | 2026-12-20 | #158 | 2 | 33 |
| `hypha/high-recall-followups` | 2026-12-20 | #160 | 1 | 43 |
| `hypha/native-hp-encode-speed` | 2026-12-20 | #161 | 2 | 9 |
| `hypha/native-hp-decode-speed` | 2026-12-20 | #163 | 1 | 10 |
| `hypha/t288-decode-numbers` | 2026-12-20 | #164 | 1 | 5 |
| `hypha/native-hp-decode-alternating` | 2026-12-20 | #166 | 1 | 2 |
| `hypha/filtered-batch-subset` | 2026-12-20 | #170 | 5 | 10 |
| `hypha/payload-exact-count` | 2026-12-20 | #172 | 2 | 11 |
| `hypha/range-bound-count` | 2026-12-20 | #173 | 2 | 10 |
| `hypha/compound-filter-pages` | 2026-12-20 | #174 | 2 | 11 |
| `hypha/index-aggregates` | 2026-12-21 | #177 | 2 | 6 |
| `hypha/snapshot-mmap` | 2026-12-21 | #178 | 3 | 8 |
| `hypha/service-defaults` | 2026-12-21 | #179 | 1 | 7 |
| `hypha/sql-not-in` | 2026-12-21 | #180 | 5 | 4 |
| `hypha/task-ids-empty-check` | 2026-12-21 | #181 | 1 | 2 |
| `hypha/filtered-batch-clone` | 2026-12-21 | #182 | 1 | 5 |
| `feat/T316-SYN-P0QY8-rust-srv` | 2026-12-21 | #183 | 5 | 11 |
| `hypha/sql-plan-estimate` | 2026-12-21 | #186 | 1 | 13 |
| `feat/T318-SYN-R7HTM-srv-fixture` | 2026-12-21 | #185 | 1 | 9 |
| `hypha/sql-portable-door` | 2026-12-21 | #187 | 2 | 11 |
| `hypha/sql-srv-fixture` | 2026-12-21 | #188 | 1 | 8 |
| `hypha/sql-attach-portable` | 2026-12-21 | #189 | 1 | 12 |
| `hypha/sql-portable-reexport` | 2026-12-21 | #190 | 1 | 9 |
| `hypha/sql-payload-read-refs` | 2026-12-21 | #191 | 1 | 5 |
| `fix/T319-SYN-B91GQ-sql-fsync` | 2026-12-21 | #194 | 1 | 3 |
| `feat/T322-SYN-78VEE-pushdown-cache` | 2026-12-21 | #195 | 1 | 12 |
| `hypha/prd-crypto-games` | 2026-12-21 | #196 | 1 | 8 |
| `hypha/prd-interop-cabi` | 2026-12-21 | #197 | 1 | 8 |
| `feat/T069-SYN-X9RDB-ann-tryget` | 2026-12-21 | #198 | 2 | 9 |
| `feat/T069-SYN-96MXM-world-ledger` | 2026-12-21 | #200 | 1 | 8 |
| `feat/T069-SYN-96MXM-world-g2-g5` | 2026-12-21 | #202 | 1 | 8 |
| `hypha/sql-filter-refs` | 2026-12-22 | #204 | 1 | 7 |
| `feat/T069-SYN-96MXM-capi` | 2026-12-22 | #205 | 2 | 8 |
| `feat/T069-SYN-96MXM-g6-g10` | 2026-12-22 | #206 | 1 | 5 |
| `hypha/sql-key-probe-refs` | 2026-12-22 | #207 | 1 | 10 |
| `hypha/sql-read-refs` | 2026-12-22 | #209 | 1 | 8 |
| `feat/T069-SYN-96MXM-g7-godot-demo` | 2026-12-22 | #210 | 1 | 11 |
| `feat/T069-SYN-96MXM-g9-engine-docs` | 2026-12-22 | #211 | 2 | 2 |
| `hypha/sql-vector-refs` | 2026-12-22 | #212 | 1 | 9 |
| `perf/T069-SYN-96MXM-index-delta-door` | 2026-12-22 | #213 | 1 | 8 |
| `hypha/next-wins-2` | 2026-12-22 | #216 | 8 | 38 |
| `docs/t295-p250g` | 2026-12-22 | #218 | 11 | 29 |
| `freebuff/codec-followups` | 2026-12-24 | #234 | 1 | 14 |
| `agent/t402-lane-profile-guard` | 2026-12-25 | #266 | 1 | 9 |
| `agent/t403-lane-mine-profiles` | 2026-12-26 | #268 | 1 | 9 |
| `agent/t404-forage-p0` | 2026-12-26 | #269 | 1 | 6 |
| `agent/t405-forage-colony` | 2026-12-26 | #270 | 1 | 9 |
| `agent/t406-forage-sign-claim` | 2026-12-26 | #271 | 1 | 7 |
| `agent/t407-forage-relay` | 2026-12-26 | #273 | 1 | 5 |
| `agent/forage-client-ua` | 2026-12-26 | #274 | 1 | 1 |

Contained branches (12, `ahead_by == 0`):

| branch | last commit | PR | ahead | files |
| --- | --- | --- | --- | --- |
| `feat/T069-SYN-96MXM-temporal-default` | 2026-12-22 | #214 | 0 | 0 |
| `feat/T069-SYN-96MXM-select-shape-memo` | 2026-12-22 | #217 | 0 | 0 |
| `hypha/range-count-next` | 2026-12-22 | #220 | 0 | 0 |
| `hypha/engine-wins-2` | 2026-12-22 | #222 | 0 | 0 |
| `hypha/engine-wins-3` | 2026-12-22 | #223 | 0 | 0 |
| `hypha/engine-wins-4` | 2026-12-22 | #226 | 0 | 0 |
| `fix/T069-SYN-96MXM-wal-clippy` | 2026-12-22 | #228 | 0 | 0 |
| `feat/community-flow` | 2026-12-22 | #225 | 0 | 0 |
| `core/t364-mycelium-coreforge-1.10.4` | 2026-12-22 | #227 | 0 | 0 |
| `freebuff/community-continue` | 2026-12-23 | #229 | 0 | 0 |
| `freebuff/codec-submission` | 2026-12-24 | #230 | 0 | 0 |
| `integration/lanes-2026-12-24` | 2026-12-24 | #244 | 0 | 0 |

Closed-unmerged branches (6, content re-landed):

| branch | last commit | PR | ahead | files |
| --- | --- | --- | --- | --- |
| `agent/lane-conformance-grid` | 2026-12-24 | #236 | 1 | 2 |
| `agent/lane-rate-floor` | 2026-12-24 | #237 | 1 | 3 |
| `agent/lane-control-coverage` | 2026-12-24 | #238 | 1 | 3 |
| `agent/agent-ergonomics` | 2026-12-24 | #239 | 1 | 7 |
| `agent/macos-runner-resilience` | 2026-12-24 | #240 | 1 | 5 |
| `agent/timing-free-report` | 2026-12-24 | #242 | 1 | 3 |

## Local refs

The sandbox clone had 26 local branches. 24 were deleted after the same check:
each mapped to a remote head above or to an old `staging` snapshot, and 11
carried local-only names whose tasks are recorded `done` in `labs/TASKS.md`
(`T278`, `T280`, `T282`, `T283`, `T284`, `T287`, `T291`, `T326`, `T341`,
`T349`, `T394`). `main` and `staging` are kept.

Local clones with stale refs can catch up with:

```bash
git fetch --prune
git branch -vv | grep gone
```
