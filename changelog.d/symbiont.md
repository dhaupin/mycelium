### Added

- `mycelium forage symbiont`: a bounded, opt-in idle-cycle loop for a pinned foray, with a separate compute identity, `--share` duty cycle, active-time cap, signed receipts, and `--no-publish` for local runs.
- `search` is a foray grid axis, so a shard can name a registered search policy rather than always running flat search.
- `gistory-sync>=1.3.0` is the transport; Mycelium keeps the relay env, bounded 429/503 retries, and own-read semantics.

### Fixed

- `forage verify` binds a receipt to its unit, spec, foray, corpus, and pins, requires every deterministic metric, and rejects a rehashed receipt whose metadata or metrics do not reproduce.
- `forage publish`, `colony.load_receipts`, and remote colony merges reject an unbound receipt instead of treating its hash as a proof.
- A foray whose `pins.code` differs from `MYCELIUM_CODE_PIN` or `MYCELIUM_GIT_COMMIT` is refused.
