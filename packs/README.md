# packs/ - the extension-surface directory

This directory is the shell's slot for **packs**: optional, self-contained extension bundles that adopters (or you) drop in to teach a host new behaviors. The `packs/` contract is a family spec, not shell content - the shell ships only what it needs to run itself: the `coreforge-ledger` theme, and the three preset packs that name its site recipes.

## This tree's packs

`packs/public/mycelium-content/` is the site-owned content pack: the baked-tree checks poststruct runs after the site build.

`npm run lint:packs` runs packstruct over this tree, resolving the repo's own exact devDependency and never downloading a linter.

## The `preset` profile

A preset is a pack whose entry is a recipe over the shell's site frame (`lib/presets.mjs`): `routes`, `docsOnly`, `hydrate`, `theme`, `layout`. The entry is `preset.mjs` and it calls the frame's own validator, so a pack can narrow the frame but never widen it - a switch the frame does not carry refuses by name, in the pack, before a site is stamped:

```js
import { preset } from 'coreforge/presets'

export default preset({ routes: ['/', '/terms', '/privacy'], hydrate: false })
```

One pack per preset, so a site can ship its own recipe without touching the shell's: `create --preset coreforge-preset-static`, or drop a pack in `packs/local/<name>/preset.mjs` and pass its name. Explicit flags win over a recipe - `--preset <name> --theme coreforge-ledger` is a static site with the ledger palette, not a conflict. The frame's third layer is the site's own `site.config.js`, which is where a recipe lands once it is applied.

## The shape (the 30-second version)

```
packs/public/<pack-name>/     tracked, shipped packs
packs/local/<pack-name>/      gitignored, private packs (same semantics,
                              different visibility - nothing about a pack's
                              loading changes based on where it lives)
  pack.json                   REQUIRED manifest (schemaVersion 1)
  <entry file>                REQUIRED - the module pack.json's "entry" names
```

`pack.json` at SPEC v1: `schemaVersion` (must be 1), `name` (kebab-case, MUST match its directory name), `description`, `version` (the pack's OWN semver - never bump it for shell releases), `entry` (relative path, must exist), optional `armedByKey`, plus acknowledged host-owned keys (`env` claims block, `plugins`, `package`). Extra keys/files are allowed.

## Who owns what (the struct family)

- **The spec** lives in SPEC v1, [dhaupin/packstruct](https://github.com/dhaupin/packstruct) - the frozen manifest table, entry profiles, lifecycle norms, and the `implements: packstruct@1` pin convention.
- **packstruct** is also the linter: `packstruct lint <packs-dir>` enforces the manifest grammar + directory contract (exit 0 conforming / 1 violations / 2 usage error). Adopting repos pin the SPEC commit and wire the lint lane in CI - see dhaupin/crashtest's lane for the working shape (pinned-SHA clone, lint + receipt byte-compare).
- **dhaupin/crashtest** is the `scenario`-profile reference implementation: its loaders execute hostile scenarios in-process against a fake transport (the fake transport IS the product - zero sockets), and its docs + packs (`packs/public/*/pack.json`) double as the real-world corpus packstruct lints against.
- **dhaupin/poststruct** is the `check`-profile sibling: declarative, pure-reading verifiers over files on disk. It is queued on the same SPEC; its birth thread reserves its column in the shared refusal matrix.
- **dhaupin/eyestruct** is the `check`-profile capture lane: it loads `eye-shapes` / `eye-text-leg` / `eye-ci-gate` through the same pinned SPEC, conformance-checked at load, so its `implements: packstruct@1` pin is verifiable rather than honorary.
- **dhaupin/govstruct** is the govern arm: it holds `registry.v1.json` and `members/<id>.json` - the family roster this rig's site half is a member of. It lints its own pack battery through the same SPEC and publishes the per-member conformance status the family reads.

The two forges compose a member's two halves and are not arms themselves: **coreforge** (the shell's rig) rigs the site half, **monoforge** stamps the repo half, and **railyard** composes them.

## Shell rules for this directory

- One manifest grammar: manifest shape validates ONCE. If your host adds meaning to a key, that is a host-owned extension - the spec's host-owned list extends in a patch revision, not a schemaVersion bump.
- Adopters wire a lint lane against a PINNED packstruct commit; a floating linter is a random CI. When the pinned SPEC moves, re-derive in one reviewed commit.
- Pack semver is per-pack: minor shell version bumps don't drag packs along (crashtest's house policy, now yours).

Related docs: [../AGENTS.md](../AGENTS.md) (map + house rules), [../CHANGELOG.md](../CHANGELOG.md) (version history - and note packs are versioned independently of it).
