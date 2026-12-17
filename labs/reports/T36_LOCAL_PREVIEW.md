# T36 - Local Pages preview, proven

Date: 2026-12-09, updated 2026-12-10
Branch: `scout/t36-local-preview-20261209`
Base: `staging` (`1140562`)
Status: **local preview proven; production live since 2026-12-10; staging
preview degraded because the Pages UI exposes no Preview binding**

> **Update 2026-12-16:** the site later moved to coreforge. `npm run preview`
> now serves `web/dist`, and static headers live at `web/public/_headers`. The
> transcript and commands below describe the T36 tree.

## Hypothesis

A pinned `wrangler` dev dependency plus a minimal Pages config can boot the real
Pages runtime (wrangler + workerd) in this sandbox and exercise the committed
`web/functions/api/lanes/validate.js` over HTTP, with no Cloudflare account, no API
token, and no network at request time.

Result: **supported**. All documented edge paths answered as specified.

## What changed

- `package.json` - private, no runtime deps; `wrangler` 4.172.1 as a dev
  dependency; scripts `preview`, `test:edge`, `smoke:edge`, `smoke:edge:full`.
- `wrangler.jsonc` - local-preview config only: `compatibility_date:
  "2026-12-01"`. It deliberately omits `pages_build_output_dir` so Cloudflare
  does not use it as deployment config and Pages dashboard bindings stay
  editable. The `name` is a local placeholder.
- `scripts/edge_preview_smoke.sh` - boots `wrangler pages dev web`, waits for
  readiness, asserts the status codes below, kills the server on exit. No
  network, no secrets, local only.
- `package-lock.json` - committed for reproducible `npm ci`.
- `.gitignore` - ignores `node_modules/` and `.wrangler/`.
- Docs: `web/functions/README.md`, `DEPLOY.md`, `labs/TASKS.md`.

`web/functions/api/lanes/validate.js` is unchanged. No edge-contract change was
needed; no bug blocked the preview.

## Environment

| Item | Value |
| --- | --- |
| node | v24.22.3 |
| npm | 12.2.2 |
| wrangler | 4.172.1 |
| workerd | 1.20261207.1 |
| host | Linux x64 sandbox |
| Cloudflare account / token | none |
| KV namespace | none |

npm registry was reachable at install time only. The preview itself makes no
outbound requests.

## One-command path

```bash
npm ci                    # or: npm install
npm run smoke:edge        # boot local Pages, assert GET/POST/429/415/413
npm run smoke:edge:full   # above plus the 403 denylist path (~2 min, two 61s waits)
npm run preview           # manual server on http://127.0.0.1:8788
```

`npm run preview` is `wrangler pages dev web`; `wrangler.jsonc` supplies only
local compatibility settings.

## Observed output

`npm run smoke:edge`:

```text
wrangler: 4.172.1
node:     v24.22.3
log:      /tmp/mycelium-edge-preview-8788.log
ready:    http://127.0.0.1:8788/api/lanes/validate

PASS static / (web/index.html)          200
PASS static /lanes                      200
PASS GET /api/lanes/validate            200
PASS POST valid submission              200
PASS POST again (60s cooldown)          429
PASS POST non-JSON (415)                415
PASS POST >64 KiB body (413)            413

RESULT: pass (local Pages runtime, wrangler 4.172.1)
```

`npm run smoke:edge:full` adds:

```text
denylist path: three failed validations on one client key, 61s apart
PASS failed validation #1               400
PASS failed validation #2               400
PASS failed validation #3               400
PASS 4th request (denylisted)           403
```

Server startup log (first lines):

```text
⛅️ wrangler 4.172.1
✨ Compiled Worker successfully
✨ Parsed 5 valid header rules.
...
[wrangler:info] Ready on http://localhost:8788
```

## Raw transcript

```text
$ curl -i http://127.0.0.1:8788/api/lanes/validate
HTTP/1.1 200 OK
Content-Length: 136
Content-Type: application/json; charset=utf-8
Cache-Control: no-store

{"schema":"mycelium-lane-edge-receipt@1","status":"ready","max_body_bytes":65536,"note":"Data-only validation. No command is executed."}

$ curl -i -X POST http://127.0.0.1:8788/api/lanes/validate -H "content-type: application/json" -H "cf-connecting-ip: 198.51.100.10" --data @labs/data/lane_submission_example.json
HTTP/1.1 200 OK
Content-Length: 193
Content-Type: application/json; charset=utf-8
Cache-Control: no-store

{"schema":"mycelium-lane-edge-receipt@1","valid":true,"status":"measured","lane_id":"d4.v1.d64.b4.q2","spec_hash":"c7de4e5989714d1d7902cabc09fbc2d018fc7ecd01ad3e508565b8c81a10afd5","errors":[]}

$ (same POST again inside 60s)
HTTP/1.1 429 Too Many Requests
Content-Length: 20
Content-Type: application/json; charset=utf-8
Cache-Control: no-store
Retry-After: 60

{"error":"cooldown"}

$ curl -i -X POST ... -H "content-type: text/plain" --data "{}"
HTTP/1.1 415 Unsupported Media Type
Content-Length: 49
Content-Type: application/json; charset=utf-8
Cache-Control: no-store

{"error":"content-type must be application/json"}

$ python3 -c "...70000 a..." > /tmp/big.json ; curl -i -X POST ... --data @/tmp/big.json
HTTP/1.1 413 Payload Too Large
Content-Length: 29
Content-Type: application/json; charset=utf-8
Cache-Control: no-store

{"error":"payload too large"}

$ curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8788/ ; ... /lanes
GET / -> 200
GET /lanes -> 200
```

`/lanes.html` returns `308` to `/lanes`, which is the Pages clean-URL redirect;
`/lanes` itself returns `200`.

## Findings

1. The preview works: `wrangler pages dev web` serves `web/` and mounts the
   `functions/` tree at `/api/...`. The Wrangler file is local-only so Pages
   dashboard bindings remain editable.
2. The committed static site is served by the same local runtime
   (`/` and `/lanes` both `200`), and `web/public/_headers` is parsed
   (`Parsed 5 valid header rules.`). The preview therefore exercises the real
   Pages routing, not just the handler in isolation.
3. The edge contract behaves as documented locally: readiness, a `measured`
   receipt with canonical `lane_id`/`spec_hash`, `429` with `Retry-After: 60`,
   `415` for non-JSON, and `413` for an oversized body.
4. The `403` denylist needs three failures at least 60 seconds apart, because
   each failed validation sets the cooldown before the failure counter is read.
   That is the intended contract, not a bug; the full smoke run uses two 61s
   waits to walk it. A test that posts three failures back to back only sees
   `429`, never `403`.
5. Without `MYCELIUM_LANE_EDGE_KV` the limiter is isolate-local, so restarting the local
   server clears cooldown and failure state. Each smoke run is independent.

## Caveats

- `cf-connecting-ip` is synthetic in local dev; wrangler does not set it.
  Without the header every local client shares the `"local"` key hash, so the
  smoke script sends explicit headers to separate cooldown and denylist cases.
  Production Cloudflare supplies the real header.
- The KV-backed limiter path is not exercised locally (the binding is
  deliberately unbound, since a local-only binding could not be validated
  against production). It is covered by the unit test's fake KV in
  `tests/lane_edge.test.mjs`.
- A spoofed `content-length` larger than the actual body makes curl hang: the
  runtime waits for the declared bytes before invoking the handler. The 413
  check uses a real 70,008-byte body instead.
- npm in this sandbox blocked the `esbuild` and `workerd` postinstall scripts.
  The platform binaries shipped in the optional dependency packages were still
  present and usable, so the preview ran. A normal install runs those scripts.
- `wrangler`, `node_modules`, and `.wrangler/` are dev-only and are not part of
  the Python package or any runtime path.

## Other checks run

```text
npm run test:edge                      6/6 pass
node --check integrations/vant/lib/mycelium-snapshot.js        ok (CJS detection still works)
node --check integrations/vant/lib/sharded-snapshot.js         ok
node --test tests/lane_lab.test.mjs                            pass
python -m pytest -q                    204 passed
```

`package.json` deliberately has no `"type"` field, so Node keeps treating both
ESM `functions/*.js` and CJS `integrations/vant/lib/*.js` correctly.

## Production status

T36 production is live (2026-12-10):

- `https://mycelium.creadev.org/api/lanes/validate` works
- `https://mycelium.creadev.org/api/lanes/receipts` -> `status: "ready"`,
  `kv_bound: true`
- `https://mycelium-pub.pages.dev/api/lanes/receipts` -> same

The current Pages project UI does not expose a Preview binding, so
`staging.mycelium-pub.pages.dev/api/lanes/receipts` returns
`status: "degraded"`, `kv_bound: false`. Preview is optional; production does not
depend on it. Dashboard rate limiting / Bot Fight Mode remain optional
hardening.

## Reproduce

```bash
npm ci
npm run test:edge
npm run smoke:edge
npm run smoke:edge:full
```
