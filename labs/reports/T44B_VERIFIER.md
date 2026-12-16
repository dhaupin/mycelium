# T44b: trusted browser receipt recompute

Date: 2026-12-09

The browser lab exports `mycelium-browser-job@1` with `verification: false`.
`experiments/browser_verify.mjs` is the trusted local job that checks the claim
instead of trusting it.

## Contract

- Input: one bounded browser receipt, local file only.
- Rebuilds the deterministic corpus from `corpus.{dim,train,queries,seed}`.
- Reruns all 56 reviewed D4/E8 lanes with the browser codec.
- Compares each submitted row:
  - `bytes` exact;
  - `mse` within 0.1% relative;
  - `recall_at_10` within 0.002;
  - `runs` and `pareto_runs` exact.
- Recomputes the Pareto frontier across all 56 lanes; declared `pareto_ids` must
  be a subset of it.
- Refuses receipts with `network != false`, unknown lanes, duplicate lanes, or
  more than 10 runs. The run cap keeps one verification bounded.
- Never fetches, posts, or executes a submitted command.

Output schema: `mycelium-browser-verification@1`.

## Evidence

`labs/data/browser_receipt_example.json` (2 rows, 5 runs):

```json
{
  "schema": "mycelium-browser-verification@1",
  "verified": true,
  "lanes_checked": 2,
  "lanes_expected": 56,
  "coverage": 0.0357,
  "pareto_expected": 29,
  "errors": [],
  "warnings": ["receipt declares 2 of 29 recomputed frontier lanes"]
}
```

The full 56-lane, one-run test is in `tests/browser_verify.test.mjs` and reports
`verified: true`, `lanes_checked: 56`, `coverage: 1`. The same test suite rejects
a 10% MSE tamper, a one-byte tamper, `network: true`, and `runs: 1000`.

Timing on this machine: 5 runs / 56 lanes about **1.7 s**; one run about
**0.66 s**.

## Scope

This is trusted recomputation, not the grid. The edge receipt store, task
manifest, kill switch, and Cloudflare binding were later delivered in T44e,
T44f, and the T44g/T44h production drills; see those reports. A partial receipt
is reported with its coverage; it is not treated as a full sweep.
