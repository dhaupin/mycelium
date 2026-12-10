# T44g: production receipt store smoke

Date: 2026-12-10
Base: production Pages project, `main` at `ab1279d`
Status: **pass**

## What was exercised

`npm run smoke:edge:prod` hits the canonical host and checks the live
`MYCELIUM_LANE_EDGE_KV` path, not a local fake:

```text
PASS GET readiness                        200
PASS POST receipt                         200
PASS POST receipt again (idempotent)      200
PASS GET receipt by id                    200
PASS GET unknown receipt id (404)         404

RESULT: pass (live Pages receipt store)
```

The receipt is `labs/data/browser_receipt_example.json`; its canonical id is
`d2ddc4cc0677e55895b74ff4797e3dbb`. The first write returned
`duplicate: false`; the second returned `duplicate: true` without a second
store. Readback returned `status: "found"`; an unknown id returned `404`.

## Kill switch

The switch is `LANE_GRID_ENABLED`. Readiness is `disabled` when it is `false`;
writes return `503 {"error":"grid disabled"}`; reads still serve stored
receipts.

`npm run drill:edge:kill` expects the disabled state. After restoring the
variable, `EXPECT=enabled npm run drill:edge:kill` confirms readiness again.
The current baseline is enabled:

```text
PASS GET readiness (enabled)              200
RESULT: pass (live Pages kill switch, enabled)
```

The disabled-state drill passed on 2026-12-10 with
`LANE_GRID_ENABLED=false` in production:

```text
PASS GET readiness (disabled)             200
PASS POST receipt (503)                   503
PASS GET existing receipt (read still works) 200

RESULT: pass (live Pages kill switch, disabled)
```

Pages briefly served the previous deployment from an old isolate after the
redeploy; the drill now polls for up to 60 seconds before asserting.

After restoring the production variable, the enabled check passed:

```text
PASS GET readiness (enabled)              200
RESULT: pass (live Pages kill switch, enabled)
```

The production receipt smoke also passed again after restore, so T44h is done.
