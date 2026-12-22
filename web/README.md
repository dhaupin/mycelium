# web

Cloudflare Pages project root for the mycelium site. The site is a coreforge
React shell; the source is `src/`, `public/`, `index.html`, and the
repository-root `site.config.js`. `dist/` is generated and ignored.

## Build

From the repository root:

```bash
npm ci
npm ci --prefix web
npm run build
npm run doctor
```

`npm run build` renders every route into `web/dist`; `web/dist` is not
committed. Cloudflare Pages runs `npm run build` from `web`, which runs
`prestruct build`.

## Styles

`src/styles.css` is owned by the coreforge shell. Do not put site rules there;
`coreforge update` replaces it. Site page rules live in `src/pages.css`, which
is site-owned and imported after the shell in `src/main.jsx`. `src/pages.css`
also carries `.btn { font-family: inherit; }`: a `<button>` keeps the
user-agent Arial otherwise, and fontconfig substitutes that font differently
per host, so the same button renders at two widths.

## Routes

- `/` is the product home: promises, how it works, audience lanes, proof, and
  the boundary between what ships and what does not.
- `/install`, `/hobbyist`, `/developer`, and `/agent` are the on-ramps.
- `/research` is the geometry hub; `/penrose`, `/duoprism`,
  `/duoprism-halfstep-p`, `/duoprism-halfstep-both`,
  `/duoprism-generic-6deg`, `/600cell`, `/24cell`, `/d4`, and `/compare120`
  are the geometry pages.
- `/d4-store`, `/lanes`, `/succession`, `/community`, `/lab`, `/bench`,
  `/scale`, `/findings`, and `/releases` are the technical receipts.
- `/kit` is the style guide; `/terms` and `/privacy` are the legal pages.
- `/releases` reads `src/data/releases.json`, generated from `CHANGELOG.md`
  and the public registry APIs by `python scripts/generate_releases.py`.

## Data

`public/data/` holds the public reports, community snapshot, and geometry
payloads. `python3 scripts/live_frame.py` builds `public/data/live-frame.json`
from the committed lane receipts; `--check` runs in the site prebuild and CI so
a stale frame fails the build. `python -m experiments.community_store` refreshes the community
snapshot in both `labs/data/community/` and `public/data/community/`.
`public/js/codec-core.js` is a generated copy of `shared/codec-core.js`; the
legacy Python data copier (`python -m experiments.build_web`) refreshes it.

`public/_headers`, `_routes.json`, `_redirects`, `host-policy.json`, and
`task-manifest.json` are the static Pages contract. `functions/` contains the
bounded Pages Functions; it stays beside `dist/`, not inside it, because Pages
discovers Functions at the project root.

## Cloudflare Pages

| Setting | Value |
| --- | --- |
| Root directory | `web` |
| Build command | `npm run build` |
| Build output directory | `dist` |
| Functions | `web/functions` auto-detected |

The web package needs Node 20.19 or newer. It does not need Python, numpy, or
the repository root.

## Local preview

From the repo root:

```bash
npm run preview
```

Or from `web`, after the root dependencies are installed:

```bash
cd web
../node_modules/.bin/wrangler pages dev dist
```

Run Wrangler from `web` so it sees `web/functions` and `web/wrangler.jsonc`.
