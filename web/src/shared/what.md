---
title: What the shell is
description: One identity file, one theme pack, the surfaces sync generates from them, the gates that refuse drift, and the six hooks a site owns.
---

Everything in a mycelium tree is one of three things: generated from the identity, consumed by name from the theme pack, or owned by you. This page draws that line, because a part that is none of the three is a part nobody can keep current.

## The identity

`site.config.js` is the only file that knows who the site is. It holds the name, the public URL, the docs mount and base path, the theme pack and its localStorage keys, the nav vocabulary, the route table (which drives the sitemap and the prerender list), the app roster, and the maker line.

The bundle imports it directly. The three surfaces that cannot import JavaScript - Jekyll's `_config.yml`, the after-build layer's YAML, and the web manifest - are generated from it, and each generated file says so in its own header. A literal of the product name outside that file is a refusal, not a warning: that is the brand census.

## The generated set

`coreforge sync` writes these, and `sync --check` refuses a tree where any of them has been hand-edited.

| File | What it carries |
| --- | --- |
| `docs/_config.yml` | the Jekyll identity, base URL, and nav |
| `docs/freestruct.config.yml` | the after-build SEO layer: origin plus base path |
| `web/src/site.config.js` | the same identity, readable by the bundle |
| `web/src/themes/active.css` | the pack, plus this site's own overrides |
| `web/src/theme-paper.js` | one paper value per scheme, for the switches |
| `web/public/theme-boot.js` | the pre-paint boot and the theme-color meta |
| `web/public/site.webmanifest` | the install name, colours, and icons |
| `docs/assets/content.css` | the prose surface the docs and the landing share |
| `docs/assets/docs-theme.css` | the docs palette, generated from the pack |
| `docs/assets/site.css` | the docs chrome: header, sidebar, search modal |
| `docs/assets/apps-menu.css` | the app roster's menu, in the pack's tokens |
| `docs/_data/nav_packages.yml` | a package's section, written only when `docs.packages` is declared |

A tree that shares its docs between packages gets one more generated surface per package; the docs lane's *A monorepo's docs* page is the reference for that axis. (It is a docs page, so it is not linked from here: this page renders on both halves, and the landing has no `/packages/` route to land on.)

Two of those carry a rule worth knowing. The boot owns the `theme-color` meta: a static one in `index.html` cannot follow a pack swap, so the theme boot gate fails a tree that ships both. And the manifest takes its colours from the pack's pre-paint paper, because the browser reads it before any stylesheet parses. The publish lane is the same kind of surface with a different owner: `coreforge publish declare` renders it from the tree's `release:` line, and `publish declare --check` refuses a lane that disagrees with the declaration.

## The theme

A pack declares values; the primitives consume them by name. The pack ships the colour tokens and the scales - space, radius, type size, leading, z-index, duration, and easing - and the layout never writes a value of its own. The `TOKENS` gate counts the declarations in every stylesheet and refuses a literal, naming the token it wanted; the contrast gate measures the surface pairs the pack ships rather than trusting a comment.

A scheme is a block in the pack, not a fork of the stylesheet. Adding one is a block plus a `data-scheme` selector, and `sync` walks the cascade so the picker and the pre-paint boot learn it with no second list to forget.

## The two halves

`web/` builds with Vite and bakes one directory per route, so the first paint needs no JavaScript. `docs/` builds with Jekyll and then runs the after-build SEO layer over the rendered HTML. The two share the pack, the prose surface, and the nav vocabulary, which is why a reader sees one product instead of two repos that happen to share a footer.

## The gates

Each gate names the file and the line, and the flow stops at the first refusal, so a red is one fix rather than a list. These are the ones a new site meets first; `coreforge check` runs the whole set, and `MANIFEST.md` at the repo root carries the full table.

| Gate | What it refuses |
| --- | --- |
| `CONFIG` | an identity that does not parse, or a field it names that does not resolve |
| `TOKENS` | a stylesheet that writes a scale value itself |
| `THEME PACK` | a scheme missing a token the layout reads |
| `CONTRAST` | a surface pair below the ratio, measured |
| `A11Y` | a missing skip link, reduced-motion, forced-colors, or print rule |
| `HEAD` | a baked head whose tags are missing, fake, or unbalanced |
| `SHIPPED` | a built tree that fails the after-build audit |
| `THEME BOOT` | a static theme-color or paper map competing with the boot |
| `FRONTMATTER`, `DOCS LINKS`, `DOCS STYLE` | a docs page missing a field, a dead link, or prose that breaks the voice |
| `BRAND CENSUS` | the product name outside `site.config.js` |

## What you own

Six hooks belong to the site, and `update` never overwrites them: `web/src/pages/routes.jsx` (extra routes), `web/src/pages/nav.js` (nav extras and drawer sections), `web/src/pages/shell.jsx` (layout before and after), `web/src/pages/seo.js` (prerender overrides), `web/src/pages.css` (page styles), and `web/head.html` (head extras).

Your pages, your pack, and your prose are yours as well. When a new shell version imports a hook the tree does not have yet, `update` prints a `needs:` list instead of guessing, and `--write-needs` seeds the missing files. [How a site joins the shell](/how/) is the path through those steps.
