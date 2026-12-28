### Added

- Short count-source note in `docs/SQL.md`: corpus totals come from the `cases` list in each `sql/corpus/<dialect>/corpus.json` and the matching `labs/data/sql_corpus_*_receipt.json`.

### Changed

- Swept corpus counts to PostgreSQL 120/120, MySQL 106/106, and SQLite 68/68 across `README.md`, lab docs, `docs/SQL.md`, tests, and regenerated `labs/data/sqlite_corpus_plan.json` (68 cases, 200 steps) after merging staging T464 paging and audit work.
- Trimmed the next five long docs pages (`docs/LANES.md`, `VOTES.md`, `CODECS.md`, `HTTP_API.md`, `CODEC_PROPOSALS.md`) without dropping facts.
- Coverage fixes on newest-work pages: soak fresh-run wording and latency estimate, colony pages' local-receipt vs `--publish`/credential wording, and forage/symbiont/install notes for signing, shards, and the checkout-only `forage` extra.
- README onboarding: complete first Python query, `mycelium --version` first command, matching Node search command, and clear source-quickstart ordering.
