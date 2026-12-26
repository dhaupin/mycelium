### Added

- `MYCELIUM_FORAGE_RELAY` overrides the default relay for every `forage` command, and `--relay` still wins. The self-hosted relay is `dhaupin/mycelium-sync` at `https://mycelium-sync.creadev.org`.
- `forage status` and `forage join` read the Gistory `serverSeq` and `devices` fields, so the CLI matches the relay's actual response shape.
