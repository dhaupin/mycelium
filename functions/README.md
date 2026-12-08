# Cloudflare Pages Functions

The only function is `api/lanes/validate.js`, reachable at
`/api/lanes/validate`.

- `GET` returns readiness and the body limit.
- `POST` accepts one bounded JSON submission (`64 KiB` max).
- It validates the schema, canonical `LaneSpec` hash, metric ranges, and the
  command label.
- It does **not** execute the submitted command, persist anything, or require a
  secret.
- It returns `measured`; the Python validator (`experiments/lane_submit.py`)
  performs fixed-corpus reproduction.

Local checks:

```bash
node --test tests/lane_edge.test.mjs
npx wrangler pages dev web
```

The edge route is intentionally small. The heavy E8/D4 sweep runs in
`experiments/lane_worker.py` or a batch worker. See `DEPLOY.md`.
