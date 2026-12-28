---
title: Why a shell
description: A site is built by three tools and the identity is copied into each. What that costs, and the four things the shell does about it.
---

A site of any size is built by more than one tool. There is a landing built by a bundler, a docs tree built by a static site generator, and a CI lane written in YAML. None of the three can import the others, so the name, the public URL, the palette, and the nav get copied into each one by hand. The copies are correct on the day they are written and wrong by the third release, because nothing in any of the three notices when the other two move.

The shell exists to make that copying a build step instead of a habit. Everything the shell does follows from that one decision.

## What it costs without a shell

The failures are ordinary, which is why they keep happening.

**The two halves drift.** The landing ships one accent and the docs ship the one somebody typed into a stylesheet last spring. The header and the footer disagree about what the product is called, and the build is green through all of it.

**A rebrand is a hunt.** Renaming the product means grepping three languages for the old string, plus the manifest, the social card, the sitemap, and the structured data. Each miss stays invisible until a reader sees the old name in a tab title.

**Every tree re-ports the same gates.** Frontmatter fields, dead links, prose style, colour contrast, a11y basics, the prerender and hydrate parity check. Each one was learned the hard way somewhere, fixed there, and forgotten before the next repo needed it.

**An agent rebuilds the rig from memory.** Asked to ship a site, an agent invents a config shape, a palette, and a build script that are close to the family's but not the same. The result looks finished and disagrees with every sibling site on the details that matter.

## What the shell does about it

**One identity file.** `site.config.js` holds the name, the URL, the docs mount, the theme pack and its keys, the nav vocabulary, the route table, and the app roster. The bundle imports the generated ESM view (`web/src/site.config.js`, or an external app's `identityView`). The surfaces that cannot import JavaScript are generated from it. The brand census gate refuses the product name anywhere else, so a copy cannot quietly come back.

**One generated set.** `coreforge sync` writes the Jekyll config, the after-build config, the bundle's copy of the identity, the token sheet, the paper map, the pre-paint boot, and the web manifest. Every one of them opens with a header naming its source, so a hand edit is drift and drift fails `sync --check`.

**Gates that fail at cause.** A gate names the file and the line. Contrast is measured against the pairs the pack ships; a hardcoded scale value is refused by name with the token it wanted. The head is read back out of the built HTML, and the shipped tree is audited after the build rather than before.

**A verb set, not a wiki.** `create` stamps a real tree, `sync` regenerates, `check` gates, `doctor` proves, and `update` moves a site forward without clobbering it. Each verb answers with an exit code and one line per file or gate it touched, so a CI job reads the result without parsing prose.

## What it does not do

The shell does not write your pages, choose your palette, or make a weak sentence strong. A gate can only see what is in the tree: it will refuse a literal colour, not a paragraph that should have been shorter. What the shell buys is correctness of structure and identity, so the writing is the only thing left to argue about.

The next page, [what the shell is](/what/), is the parts list. [How a site joins it](/how/) is the path from an empty repo to a green check.
