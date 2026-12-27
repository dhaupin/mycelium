### Fixed

- `forage status`, `claim`, `publish`, and `join` now pull a stable read identity that includes the device's own prior blobs, so a repeated `forage claim` sees its live lease instead of claiming the same shard again.
- The Python pairing-token parser accepts the same case-insensitive `GS1-` prefix as the browser client (`gs1-...` no longer fails only on the Python side).
