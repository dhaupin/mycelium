# T44e: edge receipt store

Date: 2026-12-09
Base: `staging` @ `8f628c8`
Branch: `vant/edge-receipt-store-20261209`
Scope: one Pages Function, `web/functions/api/lanes/receipts.js`, plus a shared
bounded body reader. No `web/src` or `web/public` edits, no deployment, no
Cloudflare account or secret.

> **Update 2026-12-16:** the route is live in production (T36/T44g), and the
> task manifest and kill switch are done (T44f). The production receipt smoke
> (T44g) and the disabled/enabled kill-switch drill (T44h) pass; see
> `T44G_PRODUCTION_RECEIPT_SMOKE.md` and `labs/TASKS.md`. The findings below
> are the T44e snapshot.

## Hypothesis

The local T44c receiver proves the receipt contract but not the edge. A Pages
Function can validate one `mycelium-browser-job@1` receipt, store the normalized
form under `MYCELIUM_LANE_EDGE_KV` with a TTL, and fail closed when the binding is absent
without recomputing a lane or executing a submitted command.

## Contract

- `GET /api/lanes/receipts` returns readiness. Without KV the status is
  `degraded`; the route still answers.
- `GET /api/lanes/receipts?id=<id>` returns one receipt by id (`32` lowercase
  hex), `404` for an unknown id, `400` for a malformed id.
- `POST /api/lanes/receipts` accepts JSON only, at most `256 KiB`, using the
  same streamed byte-cap helper as the merged validator body fix.
- Structure is checked, metrics are not recomputed:
  - `schema` must be `mycelium-browser-job@1`;
  - `network` must be `false`; `verification: true` is rejected;
  - `runs` must be `1..10`, each row's `runs` must match;
  - lane ids must be canonical `LaneSpec` ids; leading zeros, wrong blocks,
    missing residuals, unknown kernels, and duplicate lanes are rejected;
  - `bytes` is a positive integer, `mse` finite and non-negative,
    `recall_at_10` in `[0, 1]`, `pareto_runs` within `runs`;
  - `pareto_ids` must be unique and reference submitted lanes;
  - `best_bytes` must name a canonical lane with a positive byte count;
  - at most `64` rows.
- The receipt id is `sha256(canonical-json(normalized receipt))[:32]`. The
  canonical form sorts keys recursively and uses compact separators.
- The value is stored at `lane:receipt:v1:<id>` with `expirationTtl` of
  30 days (`2592000`).
- Re-posting the same canonical receipt is idempotent: same id,
  `duplicate: true`, no second write.
- Missing or throwing KV returns `503 {"error":"receipt store unavailable"}`.
  No receipt is reported as stored when the write failed.
- Unverified extras (`fit_ms`, `search_ms`, client `kernel`) and any submitted
  `command` are dropped by normalization.

## Evidence

`npm run test:edge` passes 30/30: 11 validator tests (including CORS/OPTIONS) and
19 receipt-store tests using a fake KV.

`npm run smoke:edge` boots the real local Pages runtime (wrangler `4.172.1`,
workerd) with no KV binding and passes 10/10, including:

```text
PASS GET /api/lanes/receipts (no KV)    200
PASS POST receipt without KV (503)      503
PASS POST receipt >256 KiB (413)        413
```

`npm run smoke:edge:kv` restarts wrangler with a local
`--kv MYCELIUM_LANE_EDGE_KV --persist-to <tmp>` namespace and passes 15/15:

```text
PASS GET receipts (KV bound)            200
PASS POST receipt (KV)                  200
PASS POST receipt again (idempotent)    200
PASS GET receipt by id                  200
PASS GET unknown receipt id (404)       404
```

The committed example receipt normalizes from 766 bytes to a 628-byte canonical
value. Its id is `d2ddc4cc0677e55895b74ff4797e3dbb`; Python

```python
hashlib.sha256(json.dumps(receipt, sort_keys=True,
    separators=(",", ":")).encode()).hexdigest()[:32]
```

produces the same id, so the canonical form is stable across Python and Node.

## Boundary probes

| Probe | Result | Class |
| --- | --- | --- |
| legacy `{type: "done"}` export | `400` schema | expected (edge is v1 only) |
| `network: true` | `400` | expected |
| `verification: true` | `400` | expected (browser cannot self-verify) |
| `runs: 11` | `400` before any KV write | expected |
| `d4.v1.d64.b4.q9`, `e8.v1.d64.b8.q5`, `d4.v1.d064.b4.q2` | `400` | expected |
| duplicate lane, dangling `pareto_ids` | `400` | expected |
| `NaN` MSE, recall `1.5`, `bytes: 0` | `400` | expected |
| submitted `command` / `exec` | dropped; stored JSON has neither | expected |
| key order and whitespace changed | same id | expected |
| one metric changed | different id | expected |
| 300 KiB body, declared or streamed | `413`; stream pull bounded | expected |
| invalid UTF-8 | `400` | expected |
| KV missing, `get` throws, `put` throws | `503` | expected (fail closed) |
| stored value over the cap | `503` | expected |

## Open findings (not fixed here)

1. **Receipt writes have only a 60-second per-client cooldown.** TTL still
   bounds retention, and the dashboard rule remains the outer guard. The
   validator's `EdgeLimiter` is not reused here, so a client can fill KV with
   256 KiB values for 30 days. The route is data-only; the production
   deployment is tracked in T36/T44g.
2. **No verification link** (gap, low). `GET` returns the claim, not a verdict.
   A stored receipt is not evidence; `experiments/browser_verify.mjs` must still
   recompute it.
3. **No listing endpoint** (deliberate). There is no key enumeration; a caller
   must already know the id.
4. **Duplicate race** (gap, low). Two concurrent first posts both write the same
   key and canonical value, so the result is still one value; `duplicate` may be
   `false` for both. Harmless, but not a compare-and-set.
5. **Task manifest / kill switch** was open at T44e and is done in T44f.
   This function stores receipts; it does not decide whether the grid is
   enabled.

## Commands

```bash
npm ci
npm run test:edge
npm run smoke:edge
npm run smoke:edge:kv
node --test tests/lane_receipts.test.mjs
python -m pytest -q
```

NEXT (at T44e): gate the route on the signed task manifest / kill switch, or
add a stricter quota before production deploy. Both manifest/kill-switch work
and production deploy are now done; see the update note.
