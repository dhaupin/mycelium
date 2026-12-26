### Added

- `mycelium forage keygen`, `run --sign`, `verify --require-signature`, and `publish --require-signature`: receipts carry an Ed25519 signature over their content hash, and verification reports unsigned receipts separately. The signing seed is read from `MYCELIUM_FORAGE_KEY` and is never written to disk.
- `mycelium forage claim` and `run --shard`: a device claims free shards by its hash priority with a lease that expires, skips live claims, and runs only the shards it claimed. Two devices on the same foray claim different shards in the test relay.
