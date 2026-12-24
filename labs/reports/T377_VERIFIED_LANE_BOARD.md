# T377-WEB-5X3FD: verified lane results and floor-cost board

Follow-up work after PR #243. This change publishes attested lane results on
`/lanes` and `/ideas`, and shows rate-floor distance, search time, and the
budget flag next to the lane frontier.

## Verified lane results

- `scripts/lane_evidence.py` records data-only ledger rows from
  `predicate.json` (`mycelium-lane-attestation@1`) and the canonical
  `submission.json`. It checks the submission bytes against
  `subject.sha256`, requires the issue body sha256 and edit time, limits the
  values to finite scalar metric summaries, and strips timing fields.
- It never fetches a URL, runs a command, or imports submitted code. Proof and
  issue links are stored as data only.
- `record` dedupes by issue number and issue body sha256. A new attestation for
  the same snapshot replaces the row; an identical record is counted as a
  duplicate. `check` validates the schema, sort order, unique keys, and
  byte-identical labs and web copies.
- The committed ledger is an honest empty list until a live attestation is
  recorded. No attested result was invented.
- `/lanes` has a "Verified lane results" section with the issue, trusted
  commit, attestation proof, lane, profile, outcome, and metric summary.
  `/ideas` loads the same ledger beside the documented negative-results
  archive, which is labeled as documented evidence, not workflow-attested
  results.

## Rate floor and cost on the board

- `/lanes` fetches `/data/lane_frontier.json` and shows lane, bytes/code, MSE,
  recall@10, search milliseconds, RF-1 floor ratio, and the within-budget flag.
  The file is produced by T378-PERF-CQ9QX; the page shows a clear loading or
  unavailable state if it is absent.
- The committed frontier file currently has 15 rows at a 5 ms search budget.

## Files

- `scripts/lane_evidence.py`
- `labs/data/verified_lane_results.json`
- `web/public/data/verified_lane_results.json`
- `web/src/pages/Lanes.jsx`
- `web/src/pages/Ideas.jsx`
- `tests/test_lane_evidence.py`
- `tests/test_lane_board.py`

## Checks

- `python3 -m pytest -q tests/test_lane_evidence.py tests/test_lane_board.py
  tests/test_ideas_archive.py`: 16 passed.
- `python3 -m pytest -q tests/test_web_contract.py tests/test_web_marketing.py
  tests/test_lane_board.py tests/test_lane_evidence.py tests/test_ideas_archive.py`:
  37 passed.
- `python3 scripts/verify_lane_issue.py` on the valid lane fixture followed by
  `python3 scripts/lane_evidence.py record` and `check` on temp paths: accepted,
  recorded, and checked.
- `npm run build`: 28/28 routes rendered; SEO/HEAD/SHIPPED audit clean.
- `pytest` also passed `tests/test_lane_board.py` after T378 published
  `lane_frontier.json` (schema `mycelium-lane-frontier@1`, 15 rows).
- Not verified: a live GitHub Actions attestation has not been produced yet;
  the UI's fetched sections were not exercised in a browser preview in this
  workstream.
