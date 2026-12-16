## What changed

<!-- One or two sentences. -->

## Why

<!-- The problem, the gate, or the PRD item this serves. -->

## Checks

- [ ] `python -m pytest -q`
- [ ] `npm run test:edge` (if edge code changed)
- [ ] `npm run sync:check` (if site config or generated surfaces changed)
- [ ] `npm run build`
- [ ] `npm run content`
- [ ] `npm run doctor`
- [ ] `python -m pytest -q tests/test_web_contract.py` (if web content changed)
- [ ] `git diff --exit-code -- labs/data`
- [ ] No generated `web/dist/` file was hand-edited

## Compatibility

<!-- Format, SQL, wire, or API impact. Write "none" when there is none. -->

## Sign-off

- [ ] Commits use `git commit -s` (DCO)
