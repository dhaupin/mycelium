### Changed

- Rebuilt the docs coverage ledger as one row per `docs/*.md` page with last-checked date and source; rechecked the 25 older pages against code, receipts, and the live site, and fixed stale claims in 19 pages.
- Trimmed the next five longest docs pages without dropping facts: `docs/SQL.md` 1488 -> 1373, `docs/FORMAT.md` 783 -> 744, `docs/FINDINGS.md` 522 -> 462, `docs/CLI.md` 510 -> 474, `docs/PUBLISHING.md` 368 -> 332.
- Audited `CHANGELOG.md`: removed duplicate blocks copied from older sections, fixed the wrong release date and coreforge version references, corrected the SQL locking-clause entry, removed the redundant `sql-window-locking-spec.md` fragment, and regenerated the release data.
