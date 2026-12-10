# web

Cloudflare Pages project root for the mycelium site.

- `dist/` is the committed static output: plain HTML/JS, no runtime
  dependencies.
- `functions/` contains the bounded Pages Functions. It stays beside `dist/`,
  not inside it, because Pages discovers Functions at the project root.

`lab.html` is the local browser lane lab. It starts only after explicit consent,
uses one Web Worker, and has no upload path.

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
