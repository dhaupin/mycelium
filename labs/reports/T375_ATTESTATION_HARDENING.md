# T375-OPS-6MA80: attestation hardening for edited issues and live self-test

## Changes

- `scripts/verify_lane_issue.py` now binds the predicate to the issue snapshot:
  `predicate.issue.body_sha256` hashes the raw issue body before HTML-comment
  stripping, and `predicate.issue.updated_at` records the event update time.
  The comment repeats both values and ends with a hidden marker
  `<!-- mycelium-lane-attestation:body=<sha>:report=<sha> -->`.
  The GitHub output adds `body_sha256` and `comment_marker`; the CLI JSON adds
  `body_sha256` and `issue_updated_at`.
- `.github/workflows/verify-lane-result.yml` now triggers on issue `labeled` and
  `edited` events. Edits while `submission-valid` is present re-run the trusted
  reproduction. Valid edits produce a fresh attestation and comment. Invalid
  edits remove `submission-valid` and post a safe short comment without
  attesting, with its own hidden body-hash marker to avoid duplicate failures.
  Successful comments are deduplicated with the trusted marker before posting.
  The verify job uploads `/tmp/lane-verify` with pinned `actions/upload-artifact`.
- A `workflow_dispatch` `selftest` job runs the committed valid lane fixture
  through `verify_lane_issue.py`, signs the predicate with the same pinned
  `actions/attest` action, and checks the result with `gh attestation verify`.
  It has only `contents: read`, `id-token: write`, and `attestations: write`;
  it does not post issue comments or write issues.
- `tests/fixtures/issue_events/valid_lane_opened.json` gains `updated_at` for the
  snapshot proof.
- `tests/test_lane_attestation.py` adds body-hash/marker checks, an edit-changes-
  snapshot test, fixture reproduction for the self-test, and static checks for
  triggers, permissions, dedupe, invalid-edit cleanup, artifact upload, and pins.

The trust boundary is unchanged: the verify job checks out only the trusted
default branch, parses the issue body as data, never runs `command`, never
imports submitted code, never fetches issue URLs, and has no `pull_request_target`
or repository secrets.

## Checks run

```text
python3 -m pytest -q tests/test_lane_attestation.py tests/test_issue_workflow.py tests/test_issue_validation.py
41 passed in 25.80s
python3 scripts/check_issue_actions.py
ok: validate-issue-selftest.yml (2 action uses)
ok: validate-issue.yml (2 action uses)
python3 scripts/verify_lane_issue.py --event-file tests/fixtures/issue_events/valid_lane_opened.json --out-dir /tmp/lane-verify-t375 --trusted-commit 0000000000000000000000000000000000000000 --runner selftest
reproduced true, lane d4.v1.d64.b4.q2, profile synthetic-64, body sha256 and updated_at present
```

Workflow YAML parses, every `run:` block passes `bash -n`, and `git diff --check`
is clean. Live GitHub Actions execution of the edited-issue path, artifact
upload, Sigstore attestation, and `gh attestation verify` self-test is not
exercised in this sandbox; trigger `workflow_dispatch` after merge to prove it.
