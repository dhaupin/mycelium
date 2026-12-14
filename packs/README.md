# packs/

`packs/public/mycelium-content/` is the site-owned content pack. It carries
the baked-tree checks that poststruct runs after the site build. Any new
`pack.json` dropped under `packs/public/` is gated from its first commit.

`npm run lint:packs` runs packstruct over this tree. The lane resolves the
repo's own exact devDependency and never downloads a linter. The pack grammar
is the shared packstruct SPEC v1, the same contract poststruct uses for its
`check` profile.

Poststruct audits the baked site through `coreforge check-shipped`, with its
prose pack armed. `npm run content` runs the pack lint and the tree gates
together. Add a site pack here when a content rule should live beside the site
rather than in the built-in prose pack.
