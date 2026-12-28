### Added

- Docs tree test `tests/test_docs_tree.py` checks that every page under `docs/` appears in `docs/_data/nav.yml` exactly once, every nav entry points at a real page, no page is orphaned, and frontmatter has a title and description unique across the tree.
- Code-sample drift test `tests/test_docs_code_samples.py` checks that every documented `mycelium`/`mycelium_ext` import names a real attribute and every `mycelium` or SQL shell command uses flags present in `--help`. Deliberate breaks: a ghost import in `docs/DB.md` failed as a missing attribute, and `--dims` in `docs/CLI.md` failed against `--help`; both restored. The real checks found zero gaps (73 pages, 34 import blocks, 168 commands), so no page needed a check-driven correction.

### Changed

- Trimmed the next five longest docs pages: `docs/SQL.md` 1375 -> 1315, `docs/FORMAT.md` 744 -> 705, `docs/CLI.md` 474 -> 451, `docs/FINDINGS.md` 462 -> 425, and `docs/LANES.md` 320 -> 299; updated their coverage ledger rows.
