# Edge guard: 64 KiB cap measured in UTF-16 units, and unbounded body read

Date: 2026-12-09
Base: `staging` @ `1140562`
Branch: `hunter/edge-guard-20261209`
Environment: Linux 6.8.0-1055-gke (x86_64), Node v24.22.3 (undici `Request`)
Scope: one bounded adversarial run on one surface, the Pages Function edge
validator `web/functions/api/lanes/validate.js`. Local Node only; no network, no
deployment, no `web/` edits.

## Hypothesis (written before running)

`onRequestPost` advertises a 64 KiB byte cap (`MAX_BODY_BYTES`,
`max_body_bytes` in the GET receipt) but enforces it two ways:

```js
const declared = Number(request.headers.get("content-length") || 0);
if (declared > MAX_BODY_BYTES) return json({ error: "payload too large" }, 413);
...
const text = await request.text();
if (text.length > MAX_BODY_BYTES) return json({ error: "payload too large" }, 413);
```

`String.length` counts UTF-16 code units, not UTF-8 bytes, and `request.text()`
buffers the whole body before the check. So a client that omits or understates
`content-length` (chunked) and sends multibyte text should get a body several
times larger than the advertised cap accepted, and an arbitrarily large body
buffered into memory before rejection.

## Repro

```bash
mkdir -p /tmp/edge_probe && cd /tmp/edge_probe
# probe2.mjs: A) multibyte under UTF-16 cap, B) 8 MiB streamed body pull count,
#             C) chunked multibyte bypass. See the run log below.
node probe2.mjs
node --test /path/to/mycelium/tests/lane_edge.test.mjs
```

`probe2.mjs` imports the function directly and feeds `Request` objects with
`duplex: "half"` streams, so no server is needed.

## Observed (before the fix)

```text
A multibyte-bypass        {"status":200,"utf16Units":64723,"utf8Bytes":192723,"valid":true,"lane_id":"d4.v1.d64.b4.q2"}
B unbounded-read          {"status":413,"pulledBytes":8388608,"total":8388608}
C chunked-multibyte-bypass{"status":200,"utf8Bytes":192723,"valid":true}
```

- A/C: a 192,723-byte UTF-8 body (2.9x the cap) is accepted with `200` and a
  valid receipt because it is only 64,723 UTF-16 units. The client sends no
  `content-length`, so the declared pre-check never fires.
- B: an 8 MiB streamed body is read in full (`pulledBytes == total`) before the
  handler returns `413`. The size guard does not bound the read.

## Class and severity

CLASS: security (guard bypass / memory amplification), SEVERITY: medium.

The endpoint executes nothing (data-only validation), so this is not remote
code execution. It is a documented-limit bypass and a cheap memory-amplification
path: the cap that the receipt advertises is not the cap that is enforced.

## Fix

`web/functions/api/lanes/validate.js` now imports a `readBoundedBody` helper
from `web/functions/api/lanes/_body.js`. The helper reads `request.body` and
counts `byteLength` per chunk, cancels the stream as soon as the total crosses
`MAX_BODY_BYTES`, and decodes with `TextDecoder("utf-8", { fatal: true })` so
invalid UTF-8 is a `400` rather than a lossy replacement decode. The declared
`content-length` check is kept as a cheap fast path but is no longer the only
bound.

Regression tests in `tests/lane_edge.test.mjs`:

- multibyte body under the UTF-16 cap but over the byte cap -> `413`;
- 4 MiB chunked body -> `413` and the handler pulls only a bounded prefix;
- valid body with no `content-length` -> `200`;
- invalid UTF-8 -> `400`.

Result: 10/10 tests pass; probes A/B/C now return `413` and B pulls 192 KiB of
the 8 MiB stream instead of all of it.

## Boundary probes that stayed clean or are expected

| Probe | Result | Class |
| --- | --- | --- |
| lying small `content-length` (10) over a 131 KiB ASCII body | `413` | expected (byte cap) |
| missing `content-length`, 262 KiB ASCII chunked | `413` | expected |
| duplicate JSON keys (`spec_hash` twice) | last value wins, `200` | expected (single parser) |
| `mse: 1e999` -> `Infinity` | `400`, "must be finite" | expected |
| metrics array, negative `mse`, fractional `bytes_per_code` | `400` | expected |
| extra raw `spec` key | dropped by normalization, hash matches | expected |
| malformed `content-length` (`abc`, `-1`, `1e3`, blank) | falls through to byte cap | expected |
| content type `APPLICATION/JSON` | `415` (case-sensitive match) | expected/low |

## Open findings not fixed in this run (out of the one-gap budget)

1. **Cooldown race / concurrent double-submit** (CLASS: gap, low). Five
   concurrent POSTs for one client all pass `limiter.check` before any
   `limiter.record` runs, so all return `200`. `check` then `record` is a TOCTOU
   on both the in-memory map and KV. Impact is low because validation executes
   nothing; closing it needs a KV compare-and-set or an optimistic reservation
   written before body processing.
2. **KV outage throws instead of failing closed cleanly** (CLASS: gap, low).
   With a KV that throws, `onRequestPost` rejects with the raw error (the Pages
   runtime would emit `500`). It does not fail open, so the guard is not
   bypassed, but a KV outage turns into an unhandled rejection and a valid
   submission can fail after validation.
3. **Size rejections skip the throttle** (CLASS: gap, low). The `413` paths
   return before `limiter.record`, so repeated oversized requests neither set
   the cooldown nor count toward the denylist. Bounded now, but free retries.

NEXT: close the cooldown TOCTOU with a reservation write before body processing,
or document the race as accepted for a data-only endpoint.
