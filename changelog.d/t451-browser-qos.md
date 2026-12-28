### Changed

- The browser colony client (`web/public/js/colony-client.mjs`) now uses the vendored `@creadev.org/qos` `0.7.2` helpers (`web/public/js/vendor/creadev-qos/`): a fresh per-attempt `timeoutSignal` (15 s default), `withRetry` for idempotent GETs only (2 retries, exponential backoff, `Retry-After` honored), and a `CircuitBreaker` around each request that fails fast with `ColonyError('circuit_open')`. `POST /sync/handshake` and `/sync/push` stay single-attempt, matching `qosFetch`'s unsafe-method rule. Definite client answers such as 404 do not count as circuit failures.

### Added

- `scripts/vendor_qos.mjs` (`npm run vendor:qos`, `npm run vendor:qos:check`) copies and verifies the vendored qos files against the pinned devDependency; tests pin their SHA-256 hashes, retry, timeout, and circuit breaker behavior.
