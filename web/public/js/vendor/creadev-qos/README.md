# Vendored @creadev.org/qos files

These files are copied unchanged from `@creadev.org/qos` `0.7.2` (MIT, copyright
2026 dhaupin; source: https://github.com/dhaupin/appstruct/tree/main/lib/qos).

- `retry.js` - `withRetry` and `CircuitBreaker`
- `clock.js`, `clock-guard.js` - the monotonic clock that `retry.js` imports
- `timeout.js` - `timeoutSignal`
- `LICENSE` - the package license

`web/public/js/colony-client.mjs` imports them by relative path, so the site
carries them without a bundler step. Do not edit them by hand. Update them with
`node scripts/vendor_qos.mjs` after a version bump, and keep the pinned hashes
in `tests/colony_client.test.mjs` in step.
