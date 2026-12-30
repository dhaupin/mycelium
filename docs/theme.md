---
permalink: theme/
layout: default
title: The theme and its primitives
description: The token scales, the primitives that consume them, and the gates that refuse a literal.
version: 0.5.2
---

# The theme and its primitives

The theme is a contract, not a mood board. One pack declares the values, the primitives consume them by name, and a gate refuses a layout that writes a value itself. A site that renders a live style guide of every class below is holding itself to the only acceptance test that matters: if a class is not good enough to put there, it is not good enough to ship.

## The scales

Every pack declares these, and `check-theme-pack` refuses a layout that reads a token the pack does not hold. The numbers are the pack's; the names are the contract.

| scale | examples | what it is for |
| ----- | -------- | -------------- |
| color | `--paper`, `--surface`, `--raised`, `--ink`, `--ink-soft`, `--accent`, `--moss`, `--err`, `--line` | thirteen color tokens (these nine plus `--accent-deep`, `--accent-contrast`, `--code-bg`, `--nav-bg`), four schemes, two halves. Nothing names a hue. |
| space | `--space-1` … `--space-27` | padding, margin, gap. A layout never writes a pixel. |
| radius | `--radius-1` … `--radius-8` | corners. |
| type | `--text-1` … `--text-20` | font sizes, plus `--leading-*` for the rhythm (`--leading-display` is the headline's: a 46px line wants less than body's 1.5). |
| faces | `--font-sans`, `--font-display`, `--font-mono` | the families, not a stack in the layout. `--font-display` defaults to `--font-sans`; a pack may swap it (a serif for a print pack) as long as it ships the file. |
| measure | `--measure`, `--measure-tight` | the line length a paragraph is allowed. |
| motion | `--dur-fast`, `--dur-base`, `--ease-out` | the only durations and easings. |
| layering | `--z-sticky`, `--z-overlay`, `--z-modal`, `--z-tooltip` | who sits above whom. |
| icons | `--icon-sm`, `--icon-md`, `--icon-lg` | the three icon sizes. |

The face itself ships with the shell: `web/public/fonts/inter-var-latin.woff2` (Inter Variable, latin subset, SIL OFL, one 48 KB file) with its licence beside it, declared once per lane - `@font-face` in `web/src/styles.css` for the landing and in `docs/_layouts/default.html` for the docs, where it is resolved through `relative_url` because the docs deploy on its own host - and preloaded in both heads. Before it shipped, every stack named `Inter` first and nothing ever loaded it, so each machine drew its own fallback: the display type came out wide and heavy on DejaVu, fine on SF Pro, and no two family sites looked alike. A pack that swaps `--font-display` ships its own file; the shell's typography test holds the tokens, the two byte-identical copies and the display weights.

`check-tokens` reads the stylesheets and refuses a literal in any of those properties, and it prints the declaration count it read - a number this page does not keep, because the count moves whenever the layout does. A literal that slips in is a value no theme can retune.

## The primitives

Each one owns its contract, and a gate reads the contract from the source.

| primitive | contract | gate |
| --------- | -------- | ---- |
| `Feedback.jsx` - `Spinner`, `Skeleton`, `Progress`, `Empty` | every busy region announces itself (`role="status"` or `role="progressbar"` with a label) | `check-feedback` |
| `Overlay.jsx` - `Dialog`, `Toast`, `Popover` | dialog traps Tab and returns focus; toast is announced; popover closes on Escape and outside press | `check-overlays` |
| `Media.jsx` - `AspectBox`, `Figure`, `Video`, `Audio`, `Embed` | every embed rides an aspect box; every iframe carries a title | `check-media` |
| `Tooltip.jsx` | opens on hover and keyboard focus, describes rather than labels, Escape dismisses | `check-overlays` |
| `Icon.jsx` | one registry owns the path data; `aria-hidden` unless a label is passed | `check-icons` |
| the field system - `.field`, `.field__control`, `.field__check` | every control opts into a shell class; naked browser chrome is refused | `check-forms` |

Two more hold the frame around them. `check-a11y` proves the skip link is the first Tab stop, `<main id="main">` exists, and one `prefers-reduced-motion` guard resets animation and transition together. `check-contrast` reads every surface the pack defines and four pairs each at AA, and reports the lowest ratio it found.

## Why the gates read source

A screenshot shows what a browser did with the markup; it does not show why. These gates read the component and refuse the shape that produces the bug - a dialog that never traps Tab, an iframe with no name, a tooltip that only sighted mouse users get. The visual lane (eyestruct) and the shipped-HTML audit (poststruct) sit on top of that, not in place of it.

## Changing the theme

Change the pack (`web/src/themes/default.css` and its schemes), then run the battery. The scales are the API: a new value gets a name before it gets a consumer, and a new consumer is what proves the name is needed. The docs surface paints from the same pack; `check-theme-parity` holds the two halves together. `check-tooltip` holds the WCAG 1.4.13 tooltip contract, `check-apps` enforces a declared roster order, `check-pack` validates every shipped pack, `check-ownership` refuses an ownership entry that names no file, and `check-docs-theme` plus `check-theme-boot` prove the docs lane and the browser's first paint derive from the same pack.

## A site's own tokens: `theme.overrides`

A pack is shared, so a site that wants its own inks does not edit it and does not fork the layout. It declares the delta:

```js
theme: {
  pack: 'default',
  overrides: { '--paper': '#0a1113', '--accent': '#8894f4' },
},
```

`sync` appends that map as a `:root` block after the pack in **both** generated surfaces - `web/src/themes/active.css` and `docs/assets/docs-theme.css` - so the web and the docs cannot disagree, and the override wins by source order. This is the seam a re-stamp leaves alone: the shell is replaced, the pack stays the pack, and the site's palette lives in its own config.

An external app moves the web sheet with `web.tokens` (relative to its `web.root`); a `web.apps` tree gives each entry its own `tokens` path, or `false` when that surface imports no shell sheet. The docs sheet stays `docs/assets/docs-theme.css`, so both halves still paint from the same pack.

The map is validated at the authoring point: keys must be CSS custom properties (`--name`), and values may not carry `;`, `{` or `}` - an override is a declaration, never a rule. A site that needs more than tokens (new components, a different skeleton) owns a stylesheet, not an override.

## The docs lane reads this pack

`docs/assets/docs-theme.css` is generated from the pack by `coreforge sync`: every token rule (`:root`, the light half, each paint scheme in both halves) is copied verbatim, and the shell's component rules are dropped. Edit the pack, never the generated file; `sync --check` refuses a hand edit, and the docs layout carries no palette of its own.

## Where a pack lives

`site.config.theme.pack` is a name, and `check-pack` (first in `theme:check`) refuses one that resolves to nothing. The resolver looks in four places, in order: the site's own `web/src/themes/<name>.css`, then a pack the tree carries (`packs/public/<name>/`, then `packs/public/themes/<name>/`), then an installed `node_modules/<name>/`, then - for `default` only - the installed shell's own palette in `node_modules/coreforge/templates/site/web/src/themes/default.css`. That last stop is what lets a docs-only tree, which has no `web/src` at all, still render the family look instead of unstyled docs. A pack directory may carry a `pack.json` (`schemaVersion`, `name` matching the directory, `version`, `entry`), and a pack without a manifest is read as `theme.css`. `layout.kit` is the same idea one axis over: a kit is a pack too, so it resolves at `packs/public/<name>/` and must carry a `layout.jsx`; `default` means the shell's own layout, so it needs no pack. There is no `layouts/` wrapper, deliberately - a nested directory under the pack root is refused by `lint:packs` (`VIOLATION layouts [manifest-missing]`), and a flat namespaced name (`coreforge-layout-<kit>`) is the same rule packs follow for everything else.

## The packs that ship

Two theme packs ship today (alongside the three `coreforge-preset-*` recipes). `default` is the sea-ink theme the family uses, carried as the site's own `web/src/themes/default.css`. `coreforge-ledger` is a print-derived theme in the installed shell package under `node_modules/coreforge/packs/public/coreforge-ledger/`: warm paper and graphite, a rust accent, and a compact rhythm. Pack names carry the project that owns them (`<project>-<pack>`), so two trees can never collide on a bare `ledger` - the rule the family is moving to, and the reason the shell renamed its own pack (the manifest keeps `renamedFrom: ["ledger"]` as the record). Pick one with `theme.pack` in `site.config.js`; `check-pack` validates the name, the manifest, and every shipped pack, and the shell's theme-swap test proves a swap changes rhythm as well as color.

In a stamped site, `packs/public/` is the site's own slot: the template ships it empty, and the pack you pick is a file the site owns, so a retune is a local edit and a rollback is a name change. To add a pack, create `packs/public/<name>/` with a `pack.json` (`schemaVersion: 1`, `name` matching the directory, `version`, `entry`) and the CSS it names. The pack must declare every color token and every scale token the layout reads, and each of its schemes needs both halves; `coreforge check` (its `THEME PACK` gate) tells you what is missing.

## Picking a pack when you stamp

`coreforge create <dir> --theme coreforge-ledger` vendors the chosen pack into the site's own `packs/public/coreforge-ledger/` and writes `theme.pack: 'coreforge-ledger'`, so the first `sync` renders `active.css` and the docs theme from it. The pre-rename name `--theme ledger` refuses, and the refusal names the new one (`it was renamed "coreforge-ledger" - pass --theme coreforge-ledger`): a rename is recorded, never aliased, because an alias that outlives its rename is a permanent second name for a pack that no longer has that name. The same run accepts `--layout <pack>` (a pack at `packs/public/<name>/` with a `layout.jsx`), `--preset <name>` (a recipe pack at `packs/public/<name>/preset.mjs`), and `--profile <name>` (landing, content, docs, static). A name that resolves to nothing refuses before a single file is written, and `--profile` is checked against the route set the template actually ships, so a profile the shell cannot satisfy refuses now instead of failing `profile:check` later.

## The cascade: shell, pack, overrides, site files

A site changes the shell by overriding a layer, never by forking one, and the outermost layer that sets a thing wins:

| layer | owner | a re-stamp replaces it |
| --- | --- | --- |
| the shell (`templates/site/**`: layout, includes, assets) | the shell | yes |
| the pack (shared tokens) | the shell or a pack author | yes |
| `theme.overrides` (this site's token delta) | the site | no |
| `docs/assets/site.css` (this site's own rules) | the site | no |
| `site.config.js` (identity) | the site | no |

`docs/assets/site.css` loads after the shell's stylesheets. `sync` writes the stub once and never touches it again, and `sync:check` does not read an edit there as drift - the file belongs to the site. Tokens cover palette, so a component tweak belongs in this file rather than in a layout fork.

To see where a tree stands, run the census:

    node node_modules/coreforge/lib/gates/shell-fork.cjs --root <tree> [--json]

It classifies the tree's `docs/_layouts/default.html` as `template` (matches the shipped layout), `forked` (differs, and the report names the lines), or `absent`. It always exits 0: a fork is a fact to migrate, not a failure. The `--json` shape is what railyard's `doctor` renders.

## A package section can style itself

A projected package section is part of the one docs site and rides the site's single pack, which is what keeps the brand census possible. What it still needs is a hook, because "this section wants a wider table" should not cost a site-wide rule.

`sync` writes the mount onto every page it projects as `section:`, and the layout turns that into `<html data-section="<mount>">`. A site's `docs/assets/site.css` can then scope a rule to one section, using the pack's tokens like every other rule:

```css
[data-section="security"] .table { --measure: var(--measure-wide); }
```

The attribute is derived, never authored: a package declares its `dir` and optional `mount` in `site.config.js`, and the section follows. A page the site writes itself has no `section`, so the attribute is simply absent.

## The paper, and the boot that paints it

The pack is the only source for the color a browser paints before the app loads. The installed shell's `lib/theme-paper.mjs` resolves the effective `--paper` per scheme and per theme by walking the pack's blocks in cascade order (base, then `[data-scheme]`, then `[data-theme="light"]`), and `sync` generates two surfaces from that map: `web/src/theme-paper.js`, which the theme and scheme switches import, and `web/public/theme-boot.js`, the synchronous pre-paint script that applies the persisted theme and scheme and owns the `theme-color` meta.

`web/index.html` therefore carries no paper map and no static `theme-color` meta, and `check-theme-boot` refuses both if they come back. Deriving the map caught a real bug the hand-written one had shipped: `jade` overrides no paper in the pack, so its paper is the base one, and the hand map had given it golden's for months.
