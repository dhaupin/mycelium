### Added

- `mycelium forage join|status|publish` carry a colony over a Gistory chain: the Python client derives the chain key with PBKDF2, encodes the `iv.ciphertext` payload with the `0x01`/`0x02` tags, and exposes handshake, push, and pull without Node or npm. The pairing token and passphrase are read from environment variables and never written to disk. `publish` merges a forage directory's receipts into the colony. Installing `mycelium-db[forage]` adds `cryptography`.
