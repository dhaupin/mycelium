# Hypha horcrux

`hypha-p_mycelium-lattice-2026.svg` is a Vant horcrux: an encrypted brain
embedded in an SVG carrier. It is the continuity brain for **Hypha**, the
lead-development agent on Mycelium.

The password is the text after `p_` in the filename, per Vant's boot
convention. This is an OSS-shared brain, so the password is public metadata,
not a secret against repository readers.

## Restore

```bash
vant horcrux restore horcrux/hypha-p_mycelium-lattice-2026.svg mycelium-lattice-2026
```

## Current state

Refreshed 2026-12-12 at repo `staging` `3cc9de2`; release tag `v0.2.0` points at
`74b6e31`. The brain describes 0.2.0 as released: npm, PyPI, PyPI native, and
crates.io all report 0.2.0, and npm plus both PyPI projects carry provenance. It
records T115-T119 and the trusted-publisher fix. The measured wall is 759
Python passed with 9 skipped, 238 Node passed, 18 Rust tests, and conformance
123/123.

SHA-256: `053717928c4c754e4e5ada6d5c5255c350952291ed93842f7dd892ff60b1a10e`

This committed stone is the durable copy. The live brain lives in the Vant tree
under `models/private/hypha` and is gitignored there.

## Refresh

The source brain lives in the local Vant tree and is gitignored there. Refresh
the boot stone, then copy it into this repository:

```bash
cd /workspace/project/vant
VANT_BRAIN=hypha node bin/vant.js horcrux create \
  models/public/hypha/boot/hypha-p_mycelium-lattice-2026.svg \
  mycelium-lattice-2026 --brains hypha
cp models/public/hypha/boot/hypha-p_mycelium-lattice-2026.svg \
  /workspace/project/mycelium/horcrux/hypha-p_mycelium-lattice-2026.svg
```

Use `create --brains hypha`, not `refresh`. `refresh` can include every brain
in the Vant tree; the shared stone should carry only Hypha. Vant deprecates a
positional password because it is visible in `ps`; the value above is the
public filename convention, not a secret.

The stone is point-in-time. Refresh it after meaningful brain changes, update
the SHA-256 above, and commit the new stone. The committed copy is the durable
backup; the live brain is gitignored in the Vant tree.

## Contents

- identity and operating boundaries
- goals and current priorities
- cadence, branch, commit, and test rules
- Mycelium context: packages, hosts, formats, docs
- codec evolution: D4/E8, the codec contract, `MYCS4`, lifecycle
- release and brand: Creadev.org, registry names, publishing order
- invariants: format, codec, security, operations
- handoff: five-minute pickup for another agent or human
- glossary and open questions
- brain security rules

## Security

Do not put registry tokens, API keys, private keys, customer data, or
credentials in the brain or the stone. The stone is encrypted, but this brain is
meant to be shared.
