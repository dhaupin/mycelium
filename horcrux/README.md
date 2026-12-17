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

## Committed stone

The committed stone is a point-in-time capture: it was refreshed for T216 at
`staging` `05b602e`. The repository has moved on since then (for example T226,
T229, T230, and T231), so see `labs/TASKS.md` for current work; refresh the stone
to carry newer brain changes. The stone carries only the Hypha brain
(`Brains: 1`) and describes the current release at `a92c88e`, the
T204-T211 engine batch, the 10M synthetic native-wheel probe and its float32
rerun, the 10M Gaussian e8ivf Pareto, the real 9.99M deep-image probe and flat
control, the true SIFT 10M nprobe curve, the D1/HTTP foreign-key fix, and the
merged staging/main tree. See
[`/releases`](https://mycelium.creadev.org/releases) for the live version. At
that capture, the measured wall was 1274 Python passed, 249 Node passed, and
29 sidecar passed; the release recorded 16 Rust tests, and conformance was
123/123.

SHA-256: `f5b6a244fcb5bb832450d679c140ffbdc35c419c4f6ab13a6b63a58284445af3`

This committed stone is the durable copy. The live brain lives in the Vant tree
under `models/private/hypha` and is gitignored there.

## Refresh

The source brain lives in the local Vant tree and is gitignored there. Refresh
the boot stone, then copy it into this repository:

```bash
cd /workspace/project/vant
VANT_BRAIN=hypha VANT_BRAIN_PASSWORD=mycelium-lattice-2026 \
  node bin/vant.js horcrux create \
  models/public/hypha/boot/hypha-p_mycelium-lattice-2026.svg "" \
  --brains hypha --force
cp models/public/hypha/boot/hypha-p_mycelium-lattice-2026.svg \
  /workspace/project/mycelium/horcrux/hypha-p_mycelium-lattice-2026.svg
sha256sum /workspace/project/mycelium/horcrux/hypha-p_mycelium-lattice-2026.svg
```

Use `create --brains hypha`, not `refresh`. `refresh` can include every brain
in the Vant tree; the shared stone should carry only Hypha. `--force` is needed
because the boot stone already exists; the overwrite is intentional. The empty
`""` placeholder keeps the password in `VANT_BRAIN_PASSWORD` instead of argv.
The filename value is public metadata, not a secret against repository readers.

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
