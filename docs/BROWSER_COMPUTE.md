# Browser compute

The browser lab is volunteer compute. It is opt-in, local-first, and deliberately
boring about safety: no hidden worker, no background service, no crypto, no
third-party code, no arbitrary submissions.

## The contract

- The user checks **“Use this device for this sweep”** before any worker starts.
- One worker by default; visible progress and a Stop button.
- The tab pauses when hidden and terminates the worker when closed.
- No service worker, iframe, or auto-start.
- No network call in T43: no fetch, form, or submission endpoint.
- The fixed corpus is public and synthetic; user vectors never leave the tab.
- Browser compute is **not** promotion authority. One device, one task; no votes.

## What it runs

`web/lane-codec.mjs` implements the reviewed D4 and packed-residual-E8 codecs in
plain JavaScript. `web/lane-lab-worker.mjs` sweeps the same 56 E8/D4 lane
parameters as T33/T39 on a deterministic local corpus.

The browser D4 and E8 encoders are checked byte-for-byte against Python golden
vectors in `tests/lane_lab.test.mjs`. If browser and Python disagree by one bit,
the lab result is not reusable.

## T43 result

- 56 lanes in **394 ms**
- **20 Pareto** lanes on the local synthetic corpus
- D4 16..64 B; E8 37..133 B
- session badges: first sweep, pareto hunter, byte forager, full grid
- no upload path

## T44: opt-in verified grid

A grid is only allowed after T36/KV and T43 parity:

1. Static task manifest with public corpus and reviewed `LaneSpec` candidates.
2. Explicit per-run opt-in; one worker; pause on hidden; stop on close.
3. Small JSON receipt only; no raw vectors, no private data.
4. Edge is a receipt store, not a compute backend.
5. Trusted CI or a batch job recomputes the top candidates and a random sample.
6. Browser results never become votes; promotion stays in `docs/PROMOTION.md`.
7. Kill switch in the task manifest; no service worker or hidden execution.

Cloudflare Pages serves the static files. Heavy compute never runs in Pages
Functions or Workers. If the free-tier budget is tight, the local lab still
works with no backend at all.
