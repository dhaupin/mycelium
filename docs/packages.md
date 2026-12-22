---
permalink: packages/
layout: default
title: A monorepo's docs
description: docs.packages gives every package a section of the one docs site - projected by sync, gated at the source, never a second site.
---

# A monorepo's docs

A tree with fifteen packages publishes fifteen npm packages. Until 1.10 it also served one undifferentiated docs site: `release.packages` gave each package a tag on the release half, and nothing on the site half read the list at all. A package could ship with no page, and every gate stayed green.

`docs.packages` is the missing axis, and it sits on top of the identity model rather than beside it:

```js
// site.config.js
release: {
  packages: [{ dir: '.' }, { dir: 'components/security' }, { dir: 'components/http' }],
},
docs: {
  enabled: true,
  packages: [{ dir: 'components/security' }],
},
```

## Declared once, defaulted twice

The list defaults to `release.packages`, so a tree that already declares its packages does not declare them twice, and a `mount` defaults to the package directory's basename - `{ dir: 'components/security' }` serves that package's docs at `/security/` with no second list to drift.

A mount is one URL segment: letters, digits, `.`, `_`, `~` and `-`. `assets`, `_data`, `_layouts` and `_includes` are reserved, two packages cannot share a mount (the second is refused by name), and a `dir` may not point outside the tree. `{ dir: '.' }` is skipped on purpose: the root package's docs *are* the site's docs, so there is no section to mount.

There are two kinds of entry, and the difference is the difference between declaring and inheriting:

- an entry **`docs.packages` named** is a promise. The package ships no `docs/*.md`, and the gate fails by name.
- an entry **inherited from `release.packages`** may ship no docs at all. The release lane does not need them, so it is skipped, never failed.

## The projection

`coreforge sync` writes each package's pages into `docs/<mount>/` as a GENERATED surface - the same contract a shared page has. The projected copy carries its own frontmatter (`permalink`, `layout`, `title`, `description`, `section`) and a banner naming the file to edit, so a hand edit is drift and `sync --check` refuses it.

Links are rewritten the way an author writes them. A sibling link inside a package's own `docs/` is a filename (`guide.md`, `./deep/page.md#top`, `../guide.md`), which as written would resolve against the *served* URL and 404; the projection resolves each to the permalink the page is actually served at. A link inside a fence or an inline code span is left exactly as written, because an example is not a link. Anything the projection cannot place - a link out of the package, or to a file that is not a page - stays the author's words, and the gate names the source file.

`sync` also derives `docs/_data/nav_packages.yml`: one group per package, its index first, then `nav_order`, then the path. The layout renders that file after the site's own nav, so a section cannot be forgotten, and a hand-kept nav for a package's pages is exactly the drift the derivation removes.

The mount rides every projected page as `section:`, and the layout turns it into `<html data-section="security">` - the hook a section needs to style itself with the pack's tokens without a site-wide change.

## What the gate refuses

`check-docs-packages` grades the source, not the generated copy:

- a package `docs.packages` declared that ships no `docs/*.md`
- a mount the site's own pages already own (`docs/<mount>.md` claims `/<mount>/`)
- a package page with no `description`
- a projection that is missing, or whose permalink is not the one the source projects to

Every finding names the file to edit. A tree with neither list passes by name - one site, one tree, nothing to project.

## One identity per tree

A package contributes pages and a nav section. It carries no `site.config.js`, no domain, no title of its own: the identity is the tree's, the brand census gate can still see every literal, and `coreforge update` still knows which files are the shell's.

Nothing here is required. A single-package site declares no list, `sync` writes no `nav_packages.yml`, and the docs lane serves exactly what it served before.
