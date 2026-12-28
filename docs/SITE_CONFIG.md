---
permalink: site-config
layout: default
title: "Site config keys"
description: "Every key in site.config.js: identity, docs, theme, web, build, release, routes, footer, and the optional coreforge keys."
---

# Site config keys

`site.config.js` is the single authored config for the site identity, docs mount, theme, web app, build hooks, and release lanes. `npm run sync` derives the generated mirror `web/src/site.config.js`, the Jekyll and prestruct configs, the webmanifest, and the theme projections. Edit `site.config.js`, then run `npm run sync`.

This page is the reference for the keys in the tracked config. `tests/test_docs_env_config.py` checks that every leaf in `web/src/site.config.js` and every documented config path is listed here or in the coreforge optional set.

## Identity and metadata

| Key | Type | Meaning |
| --- | --- | --- |
| `name` | string | Product name used in titles, the manifest, and brand checks. |
| `wordmark.accent` | string | Accent half of the wordmark. |
| `wordmark.rest` | string | Rest of the wordmark; may be empty for a one-word brand. |
| `badge` | string | Small status label shown beside the identity. |
| `tagline` | string | Short positioning line. |
| `description` | string | Site description used by metadata and the manifest. |
| `url` | string | Absolute public site origin. |
| `docsOnly` | boolean | Render a docs-only tree without the landing app. |
| `repo` | string | Source repository URL or `owner/name`. |
| `npm` | string | npm package page. |
| `author` | string | Author name used in metadata. |
| `license` | string | License identifier. |
| `keywords` | array | Metadata keywords. |
| `robots.aeo.aiBots` | boolean | Allow AI crawlers in the generated robots policy. |
| `maker.label` | string | Maker credit label. |
| `maker.url` | string | Maker credit URL. |
| `org.name` | string | Organization name. |
| `org.url` | string | Organization URL. |
| `profile` | string | Site profile (`landing` or `docs`). |

## Release and docs mount

| Key | Type | Meaning |
| --- | --- | --- |
| `release.publishers` | array | Publish targets (npm, crates, and other lanes). |
| `release.refuseZero` | boolean | Refuse a zero package version in release commands. |
| `release.cratesPackage` | string | Cargo package name for the crates release lane. |
| `release.tagTrigger` | string | Tag pattern that triggers the release workflow. |
| `release.environments.crates` | string | GitHub environment for the crates release lane; the parent object `release.environments` groups per-lane environment names. |
| `docs.enabled` | boolean | Enable the docs lane. |
| `docs.title` | string | Docs site title. |
| `docs.url` | string | Absolute docs URL; must equal `docs.host` plus `docs.baseurl`. |
| `docs.host` | string | Docs origin without the base URL. |
| `docs.baseurl` | string | Docs mount path. |
| `mount.path` | string | Site mount path. |
| `mount.mode` | string | Site mount mode. |

## Layout, theme, and web

| Key | Type | Meaning |
| --- | --- | --- |
| `layout.kit` | string | Layout kit name; `default` uses the shell layout. |
| `theme.pack` | string | Theme pack name resolved by `check-pack`. |
| `theme.themeKey` | string | Local storage key for the theme choice. |
| `theme.schemeKey` | string | Local storage key for the scheme choice. |
| `theme.defaultMode` | string | Default light or dark mode. |
| `theme.defaultScheme` | string | Default color scheme within the pack. |
| `web.mode` | string | Web mode: `shell` uses the shell app, `external` uses the site's app. |
| `build.prebuild` | array | Commands run before the web build. |
| `build.check` | array | Commands run by `coreforge build --check`. |
| `build.verify` | array | Commands run by `coreforge build --verify`. |
| `performance.jsKb` | number | JavaScript gzip budget in KiB. |
| `performance.cssKb` | number | CSS gzip budget in KiB. |

## Navigation, apps, routes, and 404

| Key | Type | Meaning |
| --- | --- | --- |
| `nav` | array | Primary site navigation entries. |
| `footerExtras` | array | Extra footer links. |
| `apps` | array | App roster entries shown on the apps page. |
| `routes` | array | Site route registry (`path`, `component`, and metadata). |
| `notFound.heading` | string | 404 page heading. |
| `notFound.body` | string | 404 page body text. |
| `notFound.primaryCta.label` | string | 404 primary call-to-action label. |
| `notFound.primaryCta.href` | string | 404 primary call-to-action link. |

## Optional coreforge keys

These keys are read by coreforge when present. They are not in the tracked `web/src/site.config.js` mirror because this site does not set them, but they are valid config paths and coreforge owns their validation.

| Key | Meaning |
| --- | --- |
| `release.packages` | Monorepo package list; each entry names a `dir` (and optional `docker`); defaults the docs package list. |
| `release.binProbe` | Set `false` to render `--no-bin-probe` when a published CLI has no `--version` output. |
| `docs.packages` | Per-package docs sections (`{ dir, mount }`); defaults to `release.packages` when omitted. |
| `theme.overrides` | Map of CSS custom properties (`--name`) appended after the pack to both generated theme sheets. |
| `web.root` | Web app root for `web.mode: 'external'` (default `web`). |
| `web.dist` | Built output directory for the external web app (default `<root>/dist`). |
| `web.build` | npm script name coreforge runs to build the external web app. |
| `web.identityView` | Generated identity module path for the external app, or `false` to skip it. |
| `web.tokens` | Generated theme token sheet path for the external app, or `false` to skip it. |
| `web.apps` | List of external app entries (`root`, `dist`, `build`, `identityView`, `tokens`); cannot mix with top-level `web.root` fields. |
| `build.postbuild` | Commands run after the web build and before the shipped-tree audit. |
| `integrations` | Provider descriptors listed by `coreforge app list` and validated by the integrations gate. |

The parent objects `release`, `docs`, `theme`, `web`, `build`, `layout`, `mount`, `robots`, `performance`, `notFound`, `maker`, `org`, and `wordmark` group the child keys above. The exclusivity rules for `web.root`, `web.apps`, and `web.identityView` are validated by coreforge; see [Coreforge site CLI](/mycelium/shell-cli/) and [The theme and its primitives](/mycelium/theme/).
