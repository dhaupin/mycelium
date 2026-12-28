---
permalink: format-golden
layout: default
title: "Canonical JSON and golden vectors"
description: "Canonical JSON differences, byte-identical operations, golden vector artifacts, tests, and known format gaps."
---

# Canonical JSON and golden vectors

Canonical JSON, byte-identical operations, test fixtures, and open format gaps. See the [byte formats overview](/mycelium/format) for the other format pages, and [Format rules and version matrix](/mycelium/format-rules) for the core rules.

## 8. Canonical JSON

Canonical JSON is used where a hash must be stable: browser receipt ids (`web/functions/api/lanes/receipts.js`), `LaneSpec.spec_hash()`, `ShardSpec.spec_hash()`, and succession fingerprints (`mycelium/store/succession.py`).

Rules: object keys sort ascending by Unicode code point; no whitespace between tokens; arrays preserve order; strings use JSON escaping; numbers are finite JSON numbers (`NaN` and infinities invalid); `null` is allowed; UTF-8 without a BOM.

Python uses `json.dumps(value, sort_keys=True, separators=(",", ":"))`; the JavaScript receipt helper recursively sorts `Object.keys(value)` and calls `JSON.stringify` on scalars. They differ:

| value | Python | JavaScript |
| --- | --- | --- |
| `{"mse": 1.0}` | `{"mse":1.0}` | `{"mse":1}` |
| `{"x": 1e-7}` | `{"x":1e-07}` | `{"x":1e-7}` |
| `{"s": "café"}` | `{"s":"caf\u00e9"}` | `{"s":"café"}` |
| `{"n": NaN}` | `{"n":NaN}` (invalid JSON) | `{"n":null}` |

Lane and shard specs contain only integers and ASCII strings, so their hashes are stable today. Receipts with floats, non-ASCII labels, or `-0` stay runtime-local until both runtimes share one canonicalizer. Do not compare a Python `spec_hash` with a JavaScript receipt id, or add a float/non-ASCII field to a canonical object without a shared fixture. RFC 8785 JCS or a documented Python subset is the planned fix.

## 9. Operations that must be byte-identical

Byte-identical: D4 encode (packed code bytes) and decode (float64 vector after fixed arithmetic); E8 base encode (bytes with parity bits), residual encode (full bytes with float32 scale), and decode (float64 vector); `LaneSpec` (canonical JSON, lane id, spec hash); `MYCS3` codes (concatenated bytes) and manifest (parsed content; exact bytes are per producer); `MYCD3` put frame (header + key + payload + vector + CRC) and delete frame (header + key + CRC); receipt id (canonical JSON + first 32 SHA-256 hex chars); shard routing (index for fixed key/count); shard spec (canonical JSON + spec hash); `MYCS4` sections (section bytes + directory).

Not byte-identical today:

- compressed manifest bytes across zlib implementations;
- `created`/`updated` timestamps;
- native `.myc` ZIP archives;
- index internals (IVF state, graph state);
- any host filesystem metadata.

For canonical export, `export_snapshot(..., sort_keys=True, timestamps=False)` orders records by key and omits `created`; two stores with the same keys, payloads, codes, and fit produce the same bytes on one zlib implementation. For a base merge, take either compacted side, replay merged deltas, and re-export canonically; both sides agree without choosing a binary.

## 10. Golden vectors

Reuse these artifacts before adding fixtures:

| Artifact | What it proves |
| --- | --- |
| `experiments/conformance/golden/` | D4/E8 `MYCS3` and `MYCD3` corpus; 185 parity checks across Python, Node, and the browser |
| `labs/reports/conformance_phase0.json` | committed conformance receipt; the test fails if a live run differs |
| `labs/data/codec_golden/packed_e8.json` | non-64D E8 residual code bytes and decoded float32 bytes |
| `labs/data/codec_golden/packed_e8_base.json` | non-64D base-E8 code bytes and decoded float32 bytes |
| `labs/data/codec_golden/packed_residual_e8_hp.json` | high-recall scalar-residual code bytes and decoded float32 bytes |
| `labs/data/codec_golden/packed_residual_e8_e8.json` | high-recall E8-residual code bytes and decoded float32 bytes |
| `labs/data/codec_golden/packed_e8_base.mycs` | a base-E8 `MYCS3` snapshot read by Node |
| `labs/reports/e1-format-boundary-audit.md` | mutation matrix, observed reader behavior, and open gaps |
| `labs/data/browser_receipt_example.json` | canonical receipt id `05ed38b125fee61a5fd7bd87a672714e` |
| `labs/data/lane_node_conformance.json` | E8 7+5, 101 B/code, 256 records, Node top-1 |
| `labs/data/lane_scores.jsonl` | lane ids and measured lane rows |
| `labs/data/lane_promotion_vote.json` | lane ids used by the promotion packet |
| `labs/data/succession_report.json` | generation labels, codecs, counts, checksums |
| `labs/data/succession_real_report.json` | real-corpus succession results |
| `tests/lane_receipts.test.mjs` | canonical receipt hash and normalization |
| `tests/test_lane_node_conformance.py` | Node 7+5 read contract |
| `tests/test_portable.py` | `MYCS1`/`MYCS2`/`MYCS3` read/write/checksum |
| `tests/test_portable4.py`, `tests/portable4_node.test.mjs` | `MYCS4` sections, record ranges, and Python/Node parity |
| `tests/test_portable_shards.py` | portable shard manifest and checksums |
| `tests/test_succession_break.py` | truncation, trailing bytes, tamper, rollback |

New fixtures must be small, deterministic, and checked in; reproduce large snapshots from a seed and short vector list instead of committing them.

## 11. Known gaps

Phase 0 findings; closed entries have tests, the rest stay open or out of scope:

1. `MYCS3` has no section directory (ranged reads need the full manifest), its compressed manifest makes whole-file bytes unstable across zlib versions, and its single trailer gives no per-section checksum.
2. Legacy `MYCW1` logs have no per-frame CRC; the writer rewrites them as `MYCW2` on next append.
3. Node reads and writes all six registered codecs. Earlier releases wrote only the E8 family and kept `packed-d4` and `scalar-int8` read-only.
4. The Node portable shard reader does not verify key-to-shard routing; Python does.
5. Canonical JSON is not one function across Python and JavaScript. Integral floats, exponent formatting, and non-ASCII strings differ; see section 8.
6. The native `.myc` format is not a portable contract.
7. The `MYCS3` digest excludes the magic, so a one-byte magic change plus removal of the 32-byte trailer turns a checksummed file into an accepted `MYCS2` file; legacy reads need an explicit opt-in or an authenticated version field.
8. Closed: Python and Node validate `code_nbytes` and `base_center`/`base_scale` lengths against `(codec, dim, bits)` before decoding; a malformed manifest now raises instead of returning wrong vectors.
9. A torn `MYCD3` tail is rejected but not repairable, so one interrupted append makes the intact base snapshot unreadable too.
10. Python writers use native-endian `float32` in `packed.py` and `wal.py`; on a big-endian host they would not match the little-endian contract.
11. `MYCS3` carries manifest `"version": 2` and `MYCS4` carries `"version": 4`; container and manifest versions advance independently.
12. Python `LaneSpec.from_lane_id` and the JavaScript edge parser both reject non-canonical ids, including non-canonical transform suffixes. Keep both parsers in sync for a new transform tag.
13. Closed: the `MYCS4` header bytes 40-63 are outside the header CRC; both readers require them to be zero (ADR-55), so they are reserved rather than unchecked padding.

Each gap needs either a test that closes it or an explicit decision that it is out of scope.

See [Delta journals, snapshots, and WAL](/mycelium/format-journals) for the related `MYCD3` tail-gap detail.
