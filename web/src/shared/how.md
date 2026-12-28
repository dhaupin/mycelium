---
title: How a site joins the shell
description: Stamp, rebrand, write, gate, ship - one command per step, and the receipt each one should print.
---

Five steps take an empty repository to a green check. Each one is a single command, and each one prints something you can read as a receipt.

## 1. Stamp the tree

```bash
npx coreforge create ./my-site
```

`create` needs a name, a URL, and a repo: pass them as `--name`, `--url`, and `--repo`, or put them in a `site.json` answer file in the target. It writes the landing, the docs tree, the identity file, the packs slot, and the CI lanes that belong to the site: the test battery, the docs caller, the staging fast-forward, and the publish ladder when a publisher is declared. It never clobbers a file that already exists, so a second run over a half-written tree is safe.

The receipt is a tree that passes `doctor` before you have written a word of your own.

## 2. Rebrand in one file

```bash
# edit site.config.js, then
npx coreforge sync
```

The identity, the theme pack and its keys, the nav vocabulary, and the route table all live in `site.config.js`. `sync` regenerates the docs config, the YAML, the bundle's copy of the identity, the token sheet, the paper map, the pre-paint boot, and the manifest from it.

The receipt is `sync: PASS`, with each generated file listed as written or already current. If you edit a generated file by hand instead, `sync --check` names it as drifted.

## 3. Write your pages

Landing pages live in `web/src/pages/`, and docs pages are markdown in `docs/`. Keep the route shape: the sitemap, the prerender list, and the per-page meta all read the same route table in `site.config.js`, and a docs page needs its four frontmatter fields - permalink, layout, title, description.

The receipt is your product, rendered in the shell's voice and palette, with no sample copy left behind.

## 4. Gate it

```bash
npx coreforge check && npx coreforge doctor
```

`check` runs the gates over the tree; it is the verb CI calls. The tier-3 receipts and ownership decisions - ownership, pack, layout, test reach, birth-gate, action pins, prestruct pins, manifest pins, stamp receipt, changelog and release post - wait behind `--all`, which is the set the shell's own battery runs. `doctor` adds the truth battery in front of it: the config parses, no placeholder residue survives, the derived surfaces are current, and then the gates. Each gate prints one line - PASS, FAIL, or SKIP with the reason - and a refusal names a file and a line.

The receipt is `doctor: 0 fail(s) - PASS`. Nothing in the gate set is advisory: doctor exits zero only when nothing failed.

## 5. Ship it, then keep it current

The docs lane builds, runs the SEO layer, and deploys on push to the main branch; the web half deploys to its host. When the shell itself moves, bring it forward with:

```bash
npx coreforge update
```

`update` moves the shell into the tree without clobbering the site, and reports what it found: files it replaced, files the site had changed, and a `needs:` list for any hook the new version imports that this tree lacks. `--check` reports without writing, and `--write-needs` seeds the missing hooks.

## Already have an app?

`create` stamps the shell's landing, which is the wrong start for an app that already has an entry, layout and routes. Set `web: { mode: 'external' }` in `site.config.js` and name that half: `root` (`.` is the repo root), `dist`, `build`, and optionally `identityView`/`tokens` - or name several roots with `web.apps: [{ root, dist?, build?, identityView?, tokens? }]`. mycelium keeps the identity, the docs lane, the release lanes and the output audits; `update` never touches the app's files, and `check` names the web-source gates it skips. Run `npx coreforge update --adopt` once for the baseline receipt. The installed shell's `DEPLOY.md` carries the full contract, including path safety and the generated views.

## When it refuses

A refusal names the file and the line, and it stops at the first one. A generated file that has drifted says so and asks for `sync`. A literal in a stylesheet names the declaration and the token it wanted. A docs page missing a frontmatter field names the field. The point is that a red is a fix, not a mystery, and the next run proves it.

Start from [why the shell exists](/why/), or read [the parts list](/what/) first.
