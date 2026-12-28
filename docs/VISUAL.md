---
permalink: visual/
layout: default
title: Visual regression with eyestruct
description: Capture the desktop/mobile and dark/light site matrix, compare committed baselines in CI, and inspect candidates locally.
---

# Visual regression with eyestruct

`eyestruct` keeps a committed visual memory under `labs/.eyes/`. The manifest
pins one Chrome build and names every route, viewport, and theme. CI captures
the same matrix and fails on byte drift. Candidates are disposable and live in
`labs/.eyes-candidates/`, which is gitignored.

## The matrix

The committed matrix covers six pages at two widths and two themes:

| page | desktop 1280x800 | mobile 390x844 |
| --- | --- | --- |
| `/` | dark, light | dark, light |
| `/install` | dark, light | dark, light |
| `/lanes` | dark, light | dark, light |
| `/lab` | dark, light | dark, light |
| `/bench` | dark, light | dark, light |
| `/community` | dark, light | dark, light |

The paths carry `?theme=dark` or `?theme=light`. `web/index.html` applies that
query before first paint, so the capture exercises the real theme tokens even
though the site normally stores the choice in `localStorage`. The manifest uses
`overlay: clean` because these baselines compare page pixels, not the element-id
annotation layer.

## Local loop

Install the pinned browser once, then build the site and compare:

```bash
npx --yes @puppeteer/browsers@3.3.2 install "chrome@159.0.8154.59" --path "$HOME/.cache/puppeteer"
npm run build
npm run eyes:check
```

The installer needs `unzip`. `labs/.eyes/manifest.yml` names the same
executable under `browser-exec`, so a machine with a different Chrome uses that
path only when it is installed there. Set `EYESTRUCT_BROWSER=/path/to/chrome` to
override the pin for a one-off look.

`labs/.eyes/fonts.conf` pins grayscale antialiasing and hinting. Hosted runners
default to subpixel rendering even with the same DejaVu Sans font, which changes
text edges while leaving the layout identical. On Linux, `scripts/eyes.mjs`
exports `FONTCONFIG_FILE` for the browser unless the caller already set one, so
local captures and CI compare the same raster. On other platforms the host font
stack still applies; the CI lane is Linux.

The font *file* has to match too, and the page font is not the only one a
capture uses. A `<button>` does not inherit the page font: the user-agent sheet
gives it Arial, which fontconfig substitutes per host - DejaVu Sans on a bare
container, Liberation Sans (Arial's metric clone) on a runner that has it. Only
the pages with real `<button>` elements (`/lab`, `/bench`) drifted, and only at
desktop width. `web/src/pages.css` sets `.btn { font-family: inherit; }`, so the
element form renders with the page font on every host. Links styled as buttons
always inherited. If you need to reproduce a runner locally, install Liberation
Sans (`~/.local/share/fonts` + `fc-cache -f`) and confirm `fc-match Arial`
answers `Liberation Sans`.

`eyes:check` starts a short-lived local server, walks the manifest, and compares
each fresh PNG to `labs/.eyes/<slot>/<view>/current.png`, where the slot folds
the path and query theme together (`theme-light`, `lanes-theme-light`,
`community-theme-dark`, and so on). A failure prints the slot and leaves the
candidate in `labs/.eyes-candidates/`. Open the PNG, decide whether the change
is intended, then refresh the committed baselines:

```bash
EYESTRUCT_BROWSER=/path/to/chrome npm run eyes:update
npm run eyes:gate
```

`eyes:update` copies candidates into the canon slots and appends one `adopt`
wave row. The row starts as an unratified proposal; this repo's CI runs
`eyes:gate` and `eyes:check`, not `eyestruct ratify`, so a local update never
claims official canon. Run `eyestruct ratify <base-url>` in the pinned browser
if you need a ratify row.

To inspect one page without touching the ledger:

```bash
npm run eyes:serve
npm run eyes:spot -- http://127.0.0.1:4173/lab?theme=dark --viewport 390x844 --no-overlay
```

The spot PNG is a candidate. Read it with your own vision, fix the page, and
spot again.

## CI

The `web` job in `.github/workflows/test.yml` installs the pinned Chrome, runs
`npm run eyes:gate` (browserless ledger accounting), then `npm run eyes:check`.
On failure it uploads `labs/.eyes-candidates/` as the `eyes-candidates` artifact
for seven days. The browser pin is `labs/.eyes/manifest.yml`; update the
manifest and the Chrome install line together.

## Why a Python server

`eyestruct serve` serves `.mjs` as `application/octet-stream`, so the community
page's dynamic import fails closed under `nosniff`. `scripts/eyes.mjs` starts
Python's `http.server` instead, which serves `.mjs` as `text/javascript`. The
capture still uses eyestruct's walk and manifest; only the static origin differs.
