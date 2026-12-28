### Added

- Split the 545-line `docs/FORMAT.md` into a 27-line overview plus six topic pages: `FORMAT_RULES.md`, `FORMAT_PORTABLE.md`, `FORMAT_CODECS.md`, `FORMAT_JOURNALS.md`, `FORMAT_SHARDS.md`, and `FORMAT_GOLDEN.md`; added the nested Mycelium byte formats group to `docs/_data/nav.yml`, updated links and the ledger, and kept section numbers across pages.
- Added heading-anchor checking to `scripts/check_docs.py`: local `page.md#heading` links must match a heading on the target page, and `docs/` pages must not repeat a heading anchor. Added tests in `tests/test_docs_links.py` and proved the check with a deliberate broken anchor.

### Changed

- Trimmed the next five longest docs pages: `docs/CLI.md` 389 -> 347, `docs/FINDINGS.md` 379 -> 326, `docs/SQL_GRAMMAR.md` 306 -> 261, `docs/VOTES.md` 295 -> 255, and `docs/HTTP_API.md` 288 -> 260; updated their ledger rows and all changed pages.

### Fixed

- Updated cross-links to moved format sections in `docs/FORMAT_PLAN.md`, `docs/LANE_RECEIPT.md`, `docs/GIT_DELTA.md`, `docs/LANES.md`, `docs/DB.md`, `docs/CODECS.md`, and `docs/CODEC_PROPOSALS.md`.
