## Contract

- [ ] Task key `T###-LANE-<nonce>` is in the title or body, or this is an outside proposal and the body says `Task ID: none (external proposal)`
- [ ] Branch targets `staging` and is rebased on the current `origin/staging`
- [ ] Focused checks selected with `python scripts/preflight.py --changed`
- [ ] `changelog.d/<slug>.md` fragment added, or the body says `no user-facing change`
- [ ] Report or evidence path is named below (or in the body)
- [ ] Issue and lane submissions stay data-only; trusted default-branch code reproduces results and an issue command never runs

## What changed

<!-- One or two sentences. -->

## Why

<!-- The problem, the gate, or the PRD item this serves. -->

## Report or evidence

<!-- Path to the report, receipt, or issue, or "none" for a small fix. -->

## Checks

- [ ] `python scripts/preflight.py --changed` (or the focused checks selected by it)
- [ ] `python -m pytest -q`
- [ ] `python scripts/check_docs.py` (if docs changed)
- [ ] `python scripts/check_release.py` and `npm run releases:check` (if version or CHANGELOG changed)
- [ ] `npm run test:edge` (if edge code changed)
- [ ] `npm run sync:check` (if site config or generated surfaces changed)
- [ ] `npm run build`
- [ ] `npm run content`
- [ ] `npm run eyes:check` (if web content changed)
- [ ] `npm run doctor`
- [ ] `python -m pytest -q tests/test_web_contract.py` (if web content changed)
- [ ] `git diff --exit-code -- labs/data` (unless the pull request updates committed receipts)
- [ ] No generated `web/dist/` file was hand-edited

## Compatibility

<!-- Format, SQL, wire, or API impact. Write "none" when there is none. -->

## Sign-off

- [ ] Commits use `git commit -s` (DCO)
