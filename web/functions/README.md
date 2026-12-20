# Cloudflare Pages Functions

Two data-only functions:

- `api/lanes/validate.js` at `/api/lanes/validate`
- `api/lanes/receipts.js` at `/api/lanes/receipts`

Both share `api/lanes/_body.js`, which enforces the byte cap on the request
stream (per-chunk `byteLength`, cancel on overflow, fatal UTF-8 decode). The
declared `content-length` is only a fast path. They also share
`api/lanes/_lane.js`, the one edge kernel table plus spec normalization,
lane-id parsing, canonical JSON, and SHA-256 hashing. Files whose name starts
with `_` are not routed by Pages Functions.

## `/api/lanes/validate`

- `GET` returns readiness and the body limit.
- `POST` accepts one bounded JSON submission (`64 KiB` max), JSON only.
- It applies a 60s per-client cooldown and a 10-minute denylist after three
  failed validations. The client key is a SHA-256 hash, not a raw IP.
- It validates the schema, canonical `LaneSpec` hash, 64-hex corpus hash,
  code and harness version strings, command label, and metric ranges.
- It does **not** execute the submitted command, persist anything, or require a
  secret.
- It returns `measured`; the Python validator (`experiments/lane_submit.py`)
  performs fixed-corpus reproduction.
- `MYCELIUM_LANE_EDGE_KV` is optional for local preview but required for
  cross-isolate cooldowns; without it the limiter is isolate-local.

## `/api/lanes/receipts`

The T44 receipt store. It accepts a browser-lab export, checks its structure,
and writes one normalized receipt to `MYCELIUM_LANE_EDGE_KV`. It never recomputes a
lane, never executes a submitted command, and never changes the default lane.

- `GET /api/lanes/receipts` returns readiness. Without the KV binding the
  status is `degraded`; the endpoint still answers.
- `GET /api/lanes/receipts?id=<id>` returns one stored receipt, or `404` when
  the id is unknown. Ids are `32` lowercase hex characters. Malformed ids are
  `400`.
- `POST /api/lanes/receipts` accepts one `mycelium-browser-job@1` receipt as
  JSON, up to `256 KiB`.
- The receipt id is `sha256(canonical-json(receipt id payload))[:32]`, where
  the id payload is the normalized receipt without `calibration`. Device
  calibration is stored with the receipt but does not split otherwise
  identical receipts. The canonical form sorts keys recursively and uses
  compact separators, so key order and whitespace do not change the id.
- The normalized receipt is stored at `lane:receipt:v1:<id>` with
  `expirationTtl` of 30 days.
- Posting the same receipt id payload again is idempotent: it returns the same
  id, `duplicate: true`, and does not rewrite the key.
- If the KV binding is missing or throws, `POST` and `GET ?id=` return `503`
  with `{"error": "receipt store unavailable"}`. Nothing is reported as stored
  when it was not.
- A new receipt is limited to one write per hashed client per 60 seconds
  (`429` with `Retry-After`). A duplicate is returned before the gate, so an
  idempotent retry still succeeds.
- Both endpoints return public CORS headers and answer `OPTIONS`, so the
  canonical host and the direct Pages origin can call each other.
- Set `LANE_GRID_ENABLED=false` (or `0`) to report readiness as disabled and
  reject new receipts with `503`. Unset means enabled.

Validation is structural only:

- `schema` must be `mycelium-browser-job@1`;
- `network` must be `false`; `verification: true` is rejected;
- `runs` must be an integer `1..10`, and each row's `runs` must match;
- `corpus` must carry a positive `dim` (a multiple of 8), positive `train` and
  `queries`, an integer `seed`, and `lanes` in `1..64`; the optional transform
  is `identity` or `hadamard`, with bounded seed and outlier fields; an
  optional `high_recall` boolean marks the opt-in 62-lane receipt and is kept
  only when `true`;
- lane ids must be canonical `LaneSpec` ids (`d4.v1.d64.b4.q6`,
  `e8.v1.d64.b8.q5.r5`, or opt-in `e8-hp.v1.d64.b8.q6.r10` /
  `e8-e8.v1.d64.b8.q6.r10` with residual bits 2..16); optional transform,
  search, and `.private` suffixes follow the same canonical spelling. Leading
  zeros, wrong blocks, unknown kernels, missing residuals, and duplicate lanes
  are rejected. Kernel blocks, families, codecs, and base/residual bit ranges
  all come from the shared `_lane.js` table;
- `bytes` is a positive integer, `mse` is finite and non-negative,
  `recall_at_10` is in `[0, 1]`, and `pareto_runs` is within `runs`;
- optional `pareto_ids` must be unique and reference submitted lanes;
- optional `best_bytes` must name a canonical lane and carry a positive byte
  count;
- at most `64` rows.

Unverified extras such as `fit_ms`, `search_ms`, the client's `kernel`, and any
submitted `command` are dropped by normalization. A trusted job
(`experiments/browser_verify.mjs`) still has to recompute the metrics.

Bind `MYCELIUM_LANE_EDGE_KV` under Production in the Pages dashboard:
Settings -> Bindings -> Add -> KV namespace. Set it before relying on either
function's persistence or cross-isolate cooldowns. The committed
`web/wrangler.jsonc` is local-preview only and deliberately has no
`pages_build_output_dir`, so the dashboard stays editable. Preview is optional;
if the UI exposes it, bind the same namespace there, otherwise staging reports
`degraded`. The legacy `LANE_EDGE_KV` name remains accepted as a fallback.

Local checks, from the repo root:

```bash
npm ci                     # installs the pinned wrangler dev dependency
npm run test:edge          # handler unit tests with a fake KV, no server
npm run smoke:edge         # real local Pages runtime: validate + receipts
npm run smoke:edge:full    # adds the 403 denylist path (~2 min)
npm run smoke:edge:prod    # live production receipt store smoke
npm run drill:edge:kill    # live kill-switch check (set LANE_GRID_ENABLED=false first)
npm run preview            # manual server on http://127.0.0.1:8788
```

`npm run preview` runs Wrangler from `web` against `dist`; `web/wrangler.jsonc`
supplies only local compatibility settings. The smoke
run needs no Cloudflare account, token, or KV namespace; see
`labs/reports/T36_LOCAL_PREVIEW.md` and
`labs/reports/T44E_EDGE_RECEIPT_STORE.md`.

The edge routes are intentionally small. The heavy E8/D4 sweep runs in
`experiments/lane_worker.py`, `experiments/browser_verify.mjs`, or a batch
worker. See `DEPLOY.md`.
