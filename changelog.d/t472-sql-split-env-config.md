### Added

- Split the 1315-line `docs/SQL.md` into a 69-line overview plus short pages: `SQL_GRAMMAR.md`, `SQL_FUNCTIONS.md`, `SQL_DIALECTS.md`, `SQL_SQLITE.md`, `SQL_ERRORS.md`, `SQL_PLANNER.md`, `SQL_SERVING.md`, and `SQL_CORPUS.md`; added the nested SQL group to `docs/_data/nav.yml`, updated links and the ledger, and expanded `tests/test_sql_docs.py` to pin the split pages and exact function allowlists.
- Added `docs/SITE_CONFIG.md` with all 51 tracked `web/src/site.config.js` leaf keys, parent objects, and 12 optional coreforge keys, plus its nav entry.
- Added `tests/test_docs_env_config.py`: documented `MYCELIUM_*` names must exist in code, every runtime env read must be documented, documented config paths must exist in site config/coreforge, and the config reference must cover all tracked and optional keys.

### Changed

- Documented `MYCELIUM_SRV_*` in `docs/SRV.md`, `MYCELIUM_SIFT_SHA256` in `docs/AUDIT.md`, the native decode baseline/candidate variables in `docs/BENCHMARK.md`, and `MYCELIUM_URL`/`MYCELIUM_SKIP_EXPORT` in `integrations/vant/README.md`.
- Trimmed the next five longest docs pages: `docs/FORMAT.md` 705 -> 545, `docs/CLI.md` 451 -> 389, `docs/FINDINGS.md` 425 -> 379, `docs/PUBLISHING.md` 305 -> 210, and `docs/LANES.md` 299 -> 253; updated their ledger rows and all changed pages.

### Fixed

- Replaced fake documentation example variables `MYCELIUM_HTTP_TOKEN` and `MYCELIUM_SITE_TOKEN` with shell-local token variables in `docs/HTTP_API.md` and `docs/SITE.md`.
- Added `#define MYCELIUM_CAPI 1` in `capi/include/myc.h` to match `docs/ENGINES.md`.
