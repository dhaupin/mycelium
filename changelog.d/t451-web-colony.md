### Added

- A browser sync client and colony view at `/colony` (`web/public/js/gistory-codec.mjs`, `web/public/js/colony-client.mjs`): the same PBKDF2-SHA256 + AES-256-GCM + raw-DEFLATE Gistory chain as the CLI, with handshake, push, pull, and status. A read uses `status` and `pull` only; a join pushes one encrypted device snapshot. Credentials stay in memory, and the relay is contacted only when the user presses a button.
- Local haul progress on the pools page (`web/public/js/forage-progress.mjs`): pick a haul folder or receipt files in the tab to see units done, left, signed, and unsigned per official pool, the same view as `forage pools --dir`. No token is needed and files never leave the browser.
- `Colony` is linked from the site menu, and `docs/FORAGE.md` links the pools and colony views with what is local and what needs a token.
