# Governance

Mycelium is a small project with a deliberately narrow compatibility surface.
The goal is to keep the format, the Python host, the Node host, and the SQL
doors in agreement.

## Maintainers

Maintainers merge changes, cut releases, and own the package names. The current
maintainer is the repository owner. Add maintainers by lazy consensus in an
issue or ADR; do not add a maintainer in the same change that grants registry
access.

## Decisions

- Use an ADR in [`labs/DECISIONS.md`](labs/DECISIONS.md) for format, SQL,
  wire-protocol, package-name, and license changes.
- Use the PRD index for product direction: [`labs/PRD_INDEX.md`](labs/PRD_INDEX.md).
- Lazy consensus applies to ordinary code changes. A format or protocol change
  needs an explicit ADR and a conformance update.

## Releases

- `main` is the release mirror; `staging` is integration.
- The first npm, crates.io, and native PyPI uploads were a manual bootstrap;
  the pure-Python PyPI project used OIDC. Later releases use OIDC trusted
  publishing, not long-lived registry tokens.
- A release needs a green test matrix, a clean site build and site doctor
  (`npm run build`, `npm run doctor`), a changelog entry, and matching version
  surfaces.
- Do not publish under the bare `mycelium` name. The public package is
  `mycelium-db` on PyPI, npm, and crates.io.

## Compatibility

- Snapshot, delta, and WAL formats are versioned and checksummed.
- SQL dialects share one core but keep dialect quirks in adapters.
- `pgwire` compatibility is a protocol claim, not a marketing claim; it needs
  the conformance corpus.
- SQLite is a separate lane. Do not claim SQLite file-format compatibility.

## Security and conduct

See [`SECURITY.md`](SECURITY.md) and [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
Do not put secrets, tokens, or private data in issues, PRs, or generated site
output.

## Contributing

No CLA. Contributions are MIT-licensed. Use `git commit -s` for DCO sign-off.
See [`CONTRIBUTING.md`](CONTRIBUTING.md).
