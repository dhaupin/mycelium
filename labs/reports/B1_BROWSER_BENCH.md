# B1 browser benchmark arena receipt

Date: 2026-12-12
Status: shipped local arena
Command:

```bash
node experiments/bench_example.mjs
python -m experiments.build_web
python -m pytest -q tests/test_bench_web.py
node --test tests/bench_core.test.mjs
```

## Surface

`/bench` runs six fixed workloads on the browser codec/index path in one Web
Worker:

- build;
- batch put;
- search;
- mixed read/write;
- delete/compact;
- reload.

Tiers are 1k, 10k, 100k, and 1M rows. The default seed is `20261212`, the
dimension is 32, the codec is E8 6+5, and the default memory budget is 512 MiB.
The 1M tier either completes within that budget or fails closed with
`memory_budget_exceeded` (estimate gate) or `allocation_failed` (browser
allocation failure); it does not silently freeze the tab.

## Committed example

`labs/data/browser_bench_example.json` is a 1k-row run of all six workloads.
The page links it at `/data/browser_bench_example.json`.

Example medians from the committed run:

| Workload | p50 | p95 | errors |
| --- | ---: | ---: | ---: |
| build | 0.121 ms | 0.468 ms | 0 |
| batch put | 0.049 ms | 0.126 ms | 0 |
| search | 0.060 ms | 0.245 ms | 0 |
| mixed | 0.006 ms | 0.037 ms | 0 |
| delete/compact | 0.058 ms | 0.086 ms | 0 |
| reload | 0.074 ms | 0.116 ms | 0 |

The example is labeled `field`, not controlled scale evidence.

## Privacy

- No network call after load.
- Results stay local by default.
- Export JSON works from every completed report with no network call.
- The aggregate report contains no vectors, keys, payloads, identifiers, IP
  addresses, or full user agent. Device class is bucketed cores, device memory,
  and heap limit only.
- Submit is explicit: the page copies the aggregate report and opens a normal
  GitHub issue form. Nothing is sent automatically.

## Boundary

This is the browser codec/index path, not full MyceliumDB browser write mode.
Controlled scale evidence remains S1/S2 in `PRD_SCALE.md`.
