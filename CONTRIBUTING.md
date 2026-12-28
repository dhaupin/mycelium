# Contributing

Mycelium is a small database and format project. The main risk is not a missing
feature; it is a format or protocol change that quietly breaks another language.
Keep changes narrow, measured, and reproducible.

## Before you start

- For a codec or lane idea, start with
  [`docs/CODEC_PROPOSALS.md`](docs/CODEC_PROPOSALS.md). It walks through both
  tracks: a fixed-corpus result for a registered codec, or a new codec,
  kernel, transform, or fit.
- Read [`AGENTS.md`](AGENTS.md), [`labs/PRD_INDEX.md`](labs/PRD_INDEX.md), and
  the PRD for the area you are changing.
- For a format, SQL, or wire-protocol change, open an issue or ADR first. Those
  changes need a compatibility note, not just a patch.
- Security reports do not go in public issues. Use [`SECURITY.md`](SECURITY.md).
- For site, onboarding, or marketing copy, read
  [`labs/USER_FLOWS.md`](labs/USER_FLOWS.md) for the hobbyist, developer, and
  agent vocabulary and the shared marketing starter, and keep the content
  checks in [`packs/public/mycelium-content/`](packs/public/mycelium-content/)
  in mind.

## Find or submit a codec or lane

- **Lane result on a registered codec.** Run
  `python -m experiments.lane_worker --lane <lane-id> --output /tmp/lane-result.json`,
  check it with `python -m experiments.lane_submit --result /tmp/lane-result.json`,
  and open an issue with the lane result template.
- **New codec, kernel, transform, or fit.** Copy
  `labs/data/algo_submission_example.json`, run
  `python -m experiments.algo_arena --check-submission /tmp/proposal.json`, and
  open an issue with the codec proposal template. Add code, golden fixtures,
  Node parity, and fail-closed tests in a pull request; the checklist is in
  `docs/CODECS.md#submit-a-codec`.

Submissions are data only. An external contributor does not need to reserve a
`T###-LANE-<nonce>` task key; use `Task ID: none (external proposal)` in the
pull request body and your own report filename, and the maintainer assigns a key
if the work lands. Never change the default lane or an existing collection.
Trusted default-branch code reproduces lane results; an issue command is data
and never runs.

## Setup

From a fresh clone:

```bash
git clone --branch staging https://github.com/dhaupin/mycelium.git
cd mycelium
git switch -c <your-branch>
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev,plot,experiments]"
npm ci
npm ci --prefix web
```

## Workflow

- `main` is the release mirror. Do not target it with a pull request.
- `staging` is the integration branch. External pull requests target `staging`.
  Rebase on `origin/staging` before review so checks run against the current base.
- Put a canonical `T###-LANE-<nonce>` task key in the pull request title or body,
  or the exact `Task ID: none (external proposal)` marker for an outside proposal.
- Keep a pull request to one concern. Do not mix generated site output with
  engine or SQL changes.
- Add or update the test that proves the change. A behavior change without a
  test is not ready.
- For a docs page, create `docs/<name>.md` with `permalink`, `layout: default`,
  `title`, and `description` frontmatter, add its URL to `docs/_data/nav.yml`,
  and stage it before `python scripts/check_docs.py` (that check reads tracked
  Markdown only). `python -m pytest -q tests/test_nav_coverage.py` checks the
  menu.
- Add a `changelog.d/<slug>.md` fragment for user-facing changes. The file holds a
  `### Added`, `### Changed`, `### Fixed`, or other Keep a Changelog type heading
  and at least one bullet. Leave `[Unreleased]` empty; `coreforge release cut
  <version> --date YYYY-MM-DD` folds fragments into the dated section. Put
  `no user-facing change` in the pull request body when no fragment is needed.
- Keep shared append points quiet. Edit `labs/TASKS.md` only when a task changes
  state or in a session bookkeeping pull request, never in every fix pull request.
  Put new long-form lane findings or sweep notes in `labs/reports/` and add a
  link from `labs/CODEC_SEARCH.md` in a bookkeeping change, so parallel pull
  requests do not edit the same lines.
- Run `python scripts/preflight.py --changed` to select focused checks before you
  open the pull request.
- Stage and commit with sign-off: `git add <files> && git commit -s -m "<task key>: <summary>"`
  (Developer Certificate of Origin; no CLA is required).
- Push the branch (`git push -u origin <branch>`), open the pull request against
  `staging`, and complete `.github/PULL_REQUEST_TEMPLATE.md`. Use GitHub's web
  form or `gh pr create --base staging --fill` when `gh` is installed; rebase on
  `origin/staging` before review.

## Checks

```bash
npm run build
python -m pytest -q
python scripts/check_docs.py
python -m pytest -q tests/test_nav_coverage.py
node node_modules/coreforge/lib/gates/check-changelog.cjs --root .
python scripts/check_release.py
npm run releases:check
npm run test:edge
npm run sync:check
npm run content
npm run doctor
python -m pytest -q tests/test_web_contract.py
git diff --exit-code -- labs/data
```

Packaging checks are split by runner. The per-commit matrix builds Linux and Windows wheels;
macOS is built nightly and on demand in `.github/workflows/macos.yml`, and the release and publish
lanes still require it. This keeps a scarce macOS pool off the critical path of every PR. A macOS
job stuck in the queue is not limited by `timeout-minutes`; recover it with `gh run rerun --failed`.

For Pages Functions changes, also run:

```bash
npm run smoke:edge
```

For site content changes, also run:

```bash
npm run eyes:check
```

## Design constraints

- **Data, not code.** Never execute a submitted command, query, or lane.
- **One writer per database path.** Do not add a second writer to make a test
  pass.
- **Portable by default.** A snapshot must survive a Python/Node boundary.
- **Generated site output is not committed.** Edit `web/src`, `web/public`, or
  `site.config.js`, then run `npm run build`. `web/dist/` is ignored. Community
  data refreshes with `python -m experiments.community_store`. The legacy
  Python data copier `python -m experiments.build_web` is only for
  `web/public/data` and `web/public/js`; it also writes the ignored `web/dist`.
- **No new dependency without a reason.** Prefer the standard library unless
  the dependency is measured and necessary.

## Package names

The public package name is `mycelium-db` on PyPI, npm, and crates.io. The Python
import name is `mycelium`; the Rust library crate is `mycelium_core`. Do not
publish under the bare `mycelium` name; it is already taken on PyPI and npm.

## License

By contributing, you agree that your contribution is licensed under the MIT
License in [`LICENSE`](LICENSE).
