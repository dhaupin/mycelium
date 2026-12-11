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

Refreshed 2026-12-11. The brain describes 0.1.0 as the live, untagged registry
bootstrap and 0.2.0 as the first tagged, provenance-bearing release. The
pure-Python wall is 584 passed with 9 skipped; Node is 223 passed.

SHA-256: `8b9bc900c27b6b2ce64858ff2ff3db32fe2fd171807d1cda247314ca89fed9f6`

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
in the Vant tree; the shared stone should carry only Hypha.

The stone is point-in-time. Refresh it after meaningful brain changes.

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
