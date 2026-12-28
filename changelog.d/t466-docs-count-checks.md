### Added

- `scripts/check_docs.py` now rejects stale corpus counts against `sql/corpus/<dialect>/corpus.json`, stale coreforge versions against `package.json`, and stale site route counts against `site.config.js` in active docs. `tests/test_docs_links.py` covers the checks, and `docs/SQL.md` and `AGENTS.md` name the source of truth.
- `labs/TASKS.md` now carries a docs coverage ledger recording which `docs/` pages were checked and when.

### Changed

- Trimmed the next five long docs pages: `docs/DB.md` 276 -> 255, `docs/FORMAT_PLAN.md` 248 -> 225, `docs/SHARDING.md` 222 -> 206, `docs/AUDIT.md` 217 -> 201, `docs/SOAK.md` 215 -> 199.
- Parallel accuracy sweep of the 47 `docs/` pages last passes did not open, plus a re-check of `docs/SOAK.md`: fixed stale claims in 24 pages covering SQL adapters, algorithms, branches, budget, changefeed, filters, cost, high-recall, package timings, lane receipts, site/security/remote behavior, transactions, updates, upgrading, vector shards, connector contracts, and `/srv` runtimes.
- Adopted the four refreshed `/community` CI visual baselines after regenerating the community snapshot for the `docs/PROMOTION.md` hash change.
