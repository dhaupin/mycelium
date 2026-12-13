# web

Cloudflare Pages project root for the mycelium site.

- `dist/` is the legacy committed static output during the coreforge
  migration: plain HTML/JS, no runtime dependencies. It is generated, not
  hand-edited.
- `public/js/` is the source of truth for browser code during the migration.
  The legacy Python builder copies it into `dist/js/`.
- `public/data/` holds the public reports, community snapshot, and geometry
  payloads. The legacy builder generates it from `labs/data` and copies it
  into `dist/data/`.
- `public/_headers`, `_routes.json`, `_redirects`, `host-policy.json`, and
  `task-manifest.json` are the static Pages contract.
- `functions/` contains the bounded Pages Functions. It stays beside `dist/`,
  not inside it, because Pages discovers Functions at the project root.

The active migration plan is in `../labs/COREFORGE_MIGRATION.md`.

## Routes

- `/` is the product home: promises, how it works, audience lanes, proof, and
  the honest boundary between what ships and what does not.
- `/hobbyist`, `/developer`, and `/agent` are the three marketing lanes. Each
  has one job, one on-ramp, and links back to the shared proof.
- `/research` is the hub for the geometry pages, findings, succession proof,
  store proof, lane frontier, and browser lab.
- `/d4-store`, `/lanes`, `/succession`, `/community`, `/lab`, and `/bench` stay
  technical: they are the receipts, not the lander.

`community.html` reads a public `MYCS3` snapshot through
`public/js/community-reader.mjs` and fails closed on a stale pointer, a tampered byte,
or a non-public lane.

`lab.html` is the local browser lane lab. It starts only after explicit consent,
uses one Web Worker, and has no upload path.

`bench.html` is the local browser benchmark arena. It runs fixed workloads in
`public/js/bench-worker.mjs`, labels results `field`, and keeps aggregate reports
local until the user explicitly copies one.

## Rebuild

```bash
python -m experiments.build_web
```

This regenerates `dist/` from the geometry code. Do not hand-edit `dist/`.

## Cloudflare Pages

| Setting | Value |
| --- | --- |
| Root directory | `web` |
| Build command | `exit 0` |
| Build output directory | `dist` |
| Functions | `web/functions` auto-detected |

The site is committed prebuilt, so Pages does not install Python or numpy. The
`exit 0` command keeps the Functions path enabled without a real build step.

## Local preview

From the repo root:

```bash
npm run preview
```

Or directly:

```bash
cd web
../node_modules/.bin/wrangler pages dev dist
```

Run Wrangler from `web` so it sees `web/functions` and `web/wrangler.jsonc`.
