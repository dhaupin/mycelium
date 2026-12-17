# T44d: adversarial probe of the browser verifier and local grid

Date: 2026-12-09
Agent: mycelium-break-hunter
Branch: `hunter/t44-grid-probe-20261209`
Base: `staging` at `8f628c8`
Scope: `experiments/browser_verify.mjs`, `experiments/lane_grid.py`,
`experiments/browser_receipt.py`. Local processes only; no network, no
deployment.

## Result

One material gap: the local grid marked a receipt `verified: true` without
binding it to the task it serves. The trusted verifier recomputes against the
receipt's **own** `corpus`, and the grid accepted any `task_id`, so a cheap
wrong-corpus receipt was stored as a verified result for `local-synthetic-56`.
Two related claims were also unbound: `best_bytes.bytes` and `corpus.runs`.
Malformed request framing and non-object JSON could also kill or stall a
handler thread.

The binding and claim checks are fixed. Regression tests cover each fix.

## Primary finding

```text
AGENT: mycelium-break-hunter
BRANCH: hunter/t44-grid-probe-20261209
PR: https://github.com/dhaupin/mycelium/pull/13
SURFACE: browser receipt / local grid
HYPOTHESIS: a receipt computed on a corpus that is not the served task is
            accepted as verified because the verifier trusts receipt.corpus and
            the grid never compares it to the task manifest.
REPRO: see "Repro" below
OBSERVED: POST returned 200 {"status":"verified","verified":true} with
          task_id "local-synthetic-56" and coverage 1/56, even though the
          receipt used train=1, queries=1, seed=0 instead of 192/64/39.
CLASS: bug (correctness / provenance)
SEVERITY: high for grid integrity; low for the installed package
FIX/TEST: experiments/lane_grid.py binds task_id, corpus dim/train/queries/seed,
          corpus.runs, and the 1..10 run cap; experiments/browser_verify.mjs
          checks best_bytes.bytes and corpus.runs. Tests in
          tests/test_lane_grid.py and tests/browser_verify.test.mjs.
NEXT: exclude timing fields from the receipt id so a re-submission dedupes.
```

### Repro

Build a receipt that is internally consistent but uses a different corpus:

```bash
cat > /tmp/mk_receipt.mjs <<'EOF'
import { buildCorpus, exactTopK, evaluateLane, laneSpecs, pareto } from '/workspace/project/mycelium/web/public/js/lane-codec.mjs';
const corpus = { dim: 64, train: 1, queries: 1, seed: 0 };
const data = buildCorpus(corpus);
const truth = exactTopK(data.train, data.queries, 10);
const specs = laneSpecs(64);
const rows = specs.map((s) => evaluateLane(s, data.train, data.queries, truth));
const frontier = new Set(pareto(rows).map((r) => r.lane_id));
const row = rows.reduce((a, b) => (b.bytes < a.bytes ? b : a));
console.log(JSON.stringify({
  schema: 'mycelium-browser-job@1', task_id: 'local-synthetic-56',
  codec_version: '0.1.0', network: false, verification: false, runs: 1,
  corpus: { ...corpus, runs: 1, lanes: 56, source: 'synthetic-local-seed-0' },
  best_bytes: { lane_id: row.lane_id, bytes: 999999 },
  pareto_ids: frontier.has(row.lane_id) ? [row.lane_id] : [],
  rows: [{ lane_id: row.lane_id, bytes: row.bytes, runs: 1,
           pareto_runs: frontier.has(row.lane_id) ? 1 : 0,
           mse: row.mse, recall_at_10: row.recall_at_10 }],
}));
EOF
node /tmp/mk_receipt.mjs > /tmp/wrong_corpus.json
python -m experiments.lane_grid --root /tmp/grid-probe --port 8789 &
curl -s -X POST http://127.0.0.1:8789/api/lanes/receipt \
  -H 'content-type: application/json' --data-binary @/tmp/wrong_corpus.json
```

Before the fix the POST returned HTTP 200 with `verified: true`,
`task_id: local-synthetic-56`, and `coverage: 0.0178`. After the fix it returns
HTTP 400 with `corpus.train must be 192 for local-synthetic-56` and stores
nothing.

## Findings

| Probe | Before | After | Class |
| --- | --- | --- | --- |
| Partial coverage (1 or 2 of 56 rows) | `verified: true`, coverage reported | unchanged; documented behavior | expected |
| Omitted `pareto_ids` | warning only | unchanged | expected |
| Extra / duplicate `pareto_ids` | error | unchanged | expected |
| Duplicate lane rows | error | unchanged | expected |
| Unknown lane | error | unchanged | expected |
| NaN / Infinity metrics | 400 from validator | unchanged | expected |
| `best_bytes.bytes` tamper | 200 `verified: true` | 422, `best_bytes.bytes ... != recomputed` | bug, low |
| `corpus.runs` vs `runs` mismatch | 200 `verified: true` | 422, `corpus.runs must match runs` | bug, low |
| Wrong corpus / wrong `task_id` | 200 `verified: true` | 400, not stored | bug, high |
| Omitted `network` on current schema | grid injected `false`, 200 | 400, `network must be explicitly false` | bug, medium |
| `runs` above the 1..10 manifest cap | stored, then 422 | 400, not stored | gap, low |
| Duplicate id canonicalization | `elapsed_ms` changes the id | unchanged | gap, low |
| Concurrent duplicate POSTs | both may recompute; report write is not atomic | unchanged | gap, low |
| Non-numeric `Content-Length` | uncaught `ValueError`, connection dropped | 400 | security/robustness, medium |
| Negative `Content-Length` | `read(-1)` blocks until the client disconnects | 400 | security/robustness, medium |
| JSON body is an array/string | uncaught `AttributeError` | 400, `receipt must be a JSON object` | crash, medium |
| Path traversal via ids | receipt id is SHA-256, safe | unchanged | expected |
| Verifier/grid disagreement on `network` | verifier rejects, grid accepts | both reject | bug, medium |

## Fixes

- `experiments/lane_grid.py`
  - `_binding_errors` rejects a receipt whose `task_id`, corpus
    `dim/train/queries/seed`, or `corpus.runs` does not match the served task,
    and enforces the manifest's 1..10 run cap before storing anything.
  - Current-schema receipts must declare `network: false` explicitly.
  - `Content-Length` is parsed safely; negative values and non-integers are 400.
  - The body read has a 10 s socket timeout and returns 408 instead of pinning a
    worker thread.
- `experiments/browser_verify.mjs`
  - `best_bytes.bytes` must equal the recomputed cheapest lane, not just its id.
  - `corpus.runs` must match `runs` when present.
- `experiments/browser_receipt.py`
  - `validate` returns an error for non-object JSON instead of raising.

## Tests

```text
python -m pytest -q                        214 passed
node --test tests/*.test.mjs               20 passed
python3 integrations/vant/srv/mycelium-sidecar/test_mycelium_sidecar.py
python -m examples.quickstart
git diff --check
```

New regression tests:

- `tests/test_lane_grid.py::test_grid_binds_receipt_to_served_task_and_corpus`
- `tests/test_lane_grid.py::test_grid_enforces_task_run_cap`
- `tests/test_lane_grid.py::test_grid_rejects_non_object_json`
- `tests/test_lane_grid.py::test_grid_rejects_invalid_content_length[abc]`
- `tests/test_lane_grid.py::test_grid_rejects_invalid_content_length[-1]`
- `tests/test_browser_receipt.py::test_receipt_rejects_non_object_payload`
- `tests/browser_verify.test.mjs`: tampered `best_bytes`, `corpus.runs` mismatch

## Remaining, not fixed

- Receipt ids include `elapsed_ms` and per-row timing fields, so a re-submission
  of the same sweep produces a new id instead of an idempotent duplicate.
- The duplicate path reads a report that another thread may still be writing.
  Atomic replace or a per-id lock would close it.
- A partial receipt is still `verified: true` with low coverage. That is the
  documented contract; the grid should decide a minimum coverage before calling
  a task complete, but it does not claim a full sweep.
