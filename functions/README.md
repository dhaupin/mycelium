# Cloudflare Pages Functions

The only function is `api/lanes/validate.js`, reachable at
`/api/lanes/validate`.

- `GET` returns readiness and the body limit.
- `POST` accepts one bounded JSON submission (`64 KiB` max), JSON only.
- It applies a 60s per-client cooldown and a 10-minute denylist after three
  failed validations. The client key is a SHA-256 hash, not a raw IP.
- It validates the schema, canonical `LaneSpec` hash, metric ranges, and the
  command label.
- It does **not** execute the submitted command, persist anything, or require a
  secret.
- It returns `measured`; the Python validator (`experiments/lane_submit.py`)
  performs fixed-corpus reproduction.
- The optional `LANE_EDGE_KV` binding is required for cross-isolate cooldowns;
  without it the limiter is isolate-local.

Local checks:

```bash
node --test tests/lane_edge.test.mjs
npx wrangler pages dev web
```

Set the Pages KV binding `LANE_EDGE_KV` before relying on cooldowns in production.

The edge route is intentionally small. The heavy E8/D4 sweep runs in
`experiments/lane_worker.py` or a batch worker. See `DEPLOY.md`.
