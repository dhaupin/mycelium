## What changed

<!-- One or two sentences. -->

## Why

<!-- The problem, the gate, or the PRD item this serves. -->

## Checks

- [ ] `python -m pytest -q`
- [ ] `npm run test:edge` (if edge code changed)
- [ ] `python -m experiments.build_web`
- [ ] `git diff --exit-code -- web/dist labs/data`
- [ ] No generated `web/dist/` file was hand-edited

## Compatibility

<!-- Format, SQL, wire, or API impact. Write "none" when there is none. -->

## Sign-off

- [ ] Commits use `git commit -s` (DCO)
