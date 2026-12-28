---
permalink: apps/
layout: default
title: App integrations
description: Connect an app provider to a mycelium site without copying a layout - the descriptor, the CLI verbs, the lock, and the gates that keep them honest.
---

# App integrations

mycelium builds the site shell; it does not decide what an app inside that shell looks like. The app-provider seam is how a site says "this tree also runs this app" without handing its layout to the app, and without the app importing mycelium's internals.

The seam is data. A provider is a `coreforge.provider@1` descriptor, usually `coreforge.provider.json` beside the provider's code or a `coreforge.provider` path in its `package.json`. mycelium reads the descriptor and never imports the provider runtime. That is what keeps the dependency direction honest: the site depends on the provider, the provider depends on the site's published contract, and mycelium depends on neither.

## The site side

An integration is one entry in `site.config.js`:

```js
export default {
  // ...identity, nav, routes...
  integrations: [
    { id: 'appstruct', source: '@appstruct/coreforge-provider', version: '1.4.0', capabilities: ['booking'] },
  ],
}
```

`id` is the local name and the provider's namespace, `source` is a package, a path, or a built-in id, and `capabilities` narrows what the site actually uses. `coreforge app add` writes both this entry and `coreforge.providers.lock.json`; `coreforge app remove` reverses the generated half. The lock records the descriptor path and hash, roles, capabilities, files, hooks, islands, and env names, so a later descriptor edit is drift rather than a silent upgrade.

```bash
coreforge app validate ./providers/booking
coreforge app plan ./providers/booking --capabilities booking
coreforge app add ./providers/booking --capabilities booking
coreforge app remove booking
coreforge app health .              # env presence; --resolve probes health endpoints
coreforge app recipe <recipe.json> .
```

`app list`, `app plan`, `app health`, and `app recipe` accept `--json`; the shape is the railyard contract (`coreforge.providers@1`, `coreforge.plan@1`). A plan is the review artifact: the same object the add command consumes, with the config, lock, island, and hook actions it would take. If the plan has an error, nothing is written.

## Namespaces belong to the layer, not the name

An island and a hook are words every layer uses, and they are not interchangeable. mycelium's island registry is the site-owned map the shell mounts; prestruct's islands are the runtime that performs the mounting; freestruct's hooks are post-render injection slots; a provider's island is one component it offers. `islands` alone therefore names nothing. Every contribution is `${namespace}:${name}`:

| namespace | layer | owns |
| --- | --- | --- |
| `coreforge:*` | shell | the site-owned file slots (`coreforge:islands`, `coreforge:functions`, `coreforge:build`, ...) |
| `site` | site | a local island (`site:booking`, or the bare `booking` shorthand) |
| `prestruct` | dependency | prerender/runtime hooks and islands (`prestruct:islands`) |
| `freestruct` | dependency | docs post-render hooks (`freestruct:postBuild`) |
| a provider id | provider | that provider's islands and capabilities (`appstruct:booking`) |

The namespace is the owner, not a decoration. `coreforge:islands` and `prestruct:islands` can both exist in one plan and mean different things; a bare `requires: ["islands"]` is refused with the namespace that owns it. A provider id may not shadow `coreforge:*`, `site`, `prestruct`, or `freestruct`.

## The provider side

```json
{
  "contract": "coreforge.provider@1",
  "id": "booking",
  "version": "1.4.0",
  "roles": ["client", "server"],
  "capabilities": ["booking"],
  "client": {
    "type": "react-islands",
    "islands": [{ "name": "checkout", "entry": "./client/Checkout.jsx", "load": "visible" }]
  },
  "server": { "kind": "pages-functions", "base": "/api/booking", "health": "/api/booking/health" },
  "env": [{ "name": "BOOKING_API_KEY", "public": false, "required": true }],
  "requires": ["coreforge:islands", "coreforge:functions"]
}
```

Roles describe what kind of provider this is: a platform provider such as appstruct, a client or server provider such as booking, or a thin build provider (`platform`, `client`, `server`, `build`, `template`). Capabilities are the public verbs the site can request; a capability the descriptor does not advertise is refused by name. Hooks are the parts of a layer the provider expects: `coreforge:islands`, `coreforge:functions`, `coreforge:build`, and the rest of the coreforge hook table, or a dependency requirement such as `prestruct:islands`. A dependency requirement is reported, never satisfied by the shell. Env names are declared, never injected; `app health` checks presence and never reads or prints a value.

`coreforge app add` registers a local or package provider's client islands in a shell site's `web/src/AppIslands.jsx` as lazy `{ load: () => import(...) }` entries. The registry key is the namespaced id (`booking:checkout` for provider `booking`), so two providers may each offer a local `checkout` without colliding; a site-owned island stays `checkout` and is classified `site:checkout`. An external app owns its own registry; mycelium writes no shell registry entry for it and says so in the plan. A name the registry already owns refuses before any file is touched. A built-in descriptor such as `appstruct` has no local source to import; it writes only the config and lock, with a warning that the runtime package still has to be installed by the app.

An island receives its props as serializable JSON:

```jsx
<pre-island data-pre-island="booking:checkout" data-pre-props='{"service":"cut"}' />
```

`data-pre-load` is `eager`, `visible`, or `idle`. `check-islands` refuses a placeholder with no registry entry, a duplicate registry name, an unknown strategy, and an island namespace that no declared integration owns; the engine itself fails soft in the browser so a missing island never takes down the page.

## App shapes, no layout lock-in

The integration seam is independent of the tree's web shape. A shell site keeps `web/src`; a root app sets `web: { mode: 'external' }` and owns its entry, layout, routes, and menu; a nested app sets its own web root and dist, and the shell reads the same identity, docs, and release lanes against it. The provider contract does not change between those shapes: only which files own the layout changes.

```js
export default {
  // ...identity...
  web: { mode: 'external', root: '.', identityView: './src/site.config.js', dist: 'dist' },
  integrations: [{ id: 'appstruct', source: '@appstruct/coreforge-provider' }],
}
```

A root app (the gistory shape; the shell's `examples/app-shapes/gistory-root/` is the fixture) can therefore add appstruct without moving into `web/`. A nested app (the vant shape; the shell's `examples/app-shapes/vant-nested/` is the fixture) can keep its web roots where they are - one `web.apps` entry per root, each with its own dist, identity view, tokens, and build script. The gates grade the declared dist, not a hard-coded directory, and no gate reads a layout class as a brand fact.

## A railyard recipe

Railyard selects a recipe and opens the PR; mycelium resolves it without writing. A recipe is data:

```json
{
  "contract": "coreforge.recipe@1",
  "name": "gistory-root",
  "answers": { "name": "Gistory", "url": "https://gistory.creadev.org", "repo": "https://github.com/dhaupin/gistory", "description": "..." },
  "web": { "mode": "external", "root": ".", "dist": "dist", "identityView": "src/site.config.js", "tokens": "src/themes/active.css", "build": "build" },
  "integrations": []
}
```

`answers` is the same answer set `create` consumes, `web` is the same shape `site.config.js` carries, and `integrations` is the same provider list. `coreforge app recipe <file> [dir] --json` validates all three and returns the resolved plan; it writes no config, no lock, and no file. A provider with no build contract is refused by name rather than guessed at.

`coreforge check` runs both provider gates: `check-integrations` resolves every declared descriptor and compares the committed lock field by field; `check-islands` holds the site-owned registry and the page placeholders together. `coreforge doctor` runs the same battery. Neither gate imports the provider runtime at build time.

## What is not here

The provider descriptor is not a layout template. It names the hooks and files the site needs, not the JSX the page must render. A provider that wants a page owns that page in its own package; the site's route table and the app's route table stay the site's decision. That boundary is the point: appstruct can ship booking, mycelium can ship its mounts, and neither one can make a mycelium site look like a different product.
