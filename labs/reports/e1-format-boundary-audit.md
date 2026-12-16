# E1 Phase 0 - format boundary audit

**Task:** shared engine Phase 0, format and conformance audit.
**Branch:** `hunter/e1-format-boundary` (rebased onto current `staging`).
**Date:** 2026-12-10.

> **Status update (2026-12-16):** this is a dated audit, not a current open-issue
> list. Later changes close or narrow several items: T96 implements the `MYCS4`
> section-directory container and range readers (closing F8 and gap 10); T118
> adds negative-corpus fuzzing and harder manifest/length checks; the shared JS
> codec now rejects a manifest `code_nbytes` or `n_blocks` mismatch (part of
> F7). F3, torn `MYCD3` tail repair, is still absent in
> `mycelium/store/delta.py`. Check current `docs/FORMAT.md` and tests before
> treating an item as open.

**Normative spec:** [`docs/FORMAT.md`](../../docs/FORMAT.md). That document is
the contract; this report records what the current readers and writers actually
do, which mutations are caught, and where the code and the spec still disagree.
Where the two differ, the code is the defect, not the spec.

**Sources read:** `labs/PRD_ENGINE.md` (Phase 0), `docs/DB.md`,
`docs/PACKAGE.md`, `docs/FORMAT.md`, `mycelium/portable.py`,
`mycelium/portable_reader.py`, `mycelium/store/wal.py`, `mycelium/store/kv.py`,
`mycelium/store/packed.py`, `mycelium/store/delta.py`,
`mycelium/store/codecs.py`, `mycelium/store/lane_spec.py`,
`integrations/vant/lib/mycelium-snapshot.js`,
`integrations/vant/lib/sharded-snapshot.js`, `web/public/js/lane-codec.mjs`.

**Environment.** Linux 6.8 x86_64, Python 3.13.15, numpy 2.5.5, Node v24.22.3.
Probe corpus: 16 vectors x 64D, compact `packed-residual-e8` 6+5, exported to
`MYCS3` (2645 bytes: 6 magic + 4 + 1111 compressed manifest + 4 + 1488 codes +
32 digest), `MYCS2` (same, no trailer) and `MYCS1` (raw JSON manifest).

This is an audit, not a rewrite. No snapshot byte was changed and no format
semantics were altered.

---

## 1. Byte map

The authoritative text is `docs/FORMAT.md` sections 2-8. This section is the
audit's compact map, with the details that matter for mutation testing.

### 1.1 `MYCS3` snapshot

```
off 0      6   magic ASCII "MYCS3\n"
off 6      4   u32le manifest_length M
off 10     M   zlib deflate of the UTF-8 JSON manifest
off 10+M   4   u32le codes_length C
off 14+M   C   concatenated codes, code_nbytes each
off 14+M+C 32  SHA-256 over bytes [6, 14+M+C)  (magic excluded)
EOF exactly at 46+M+C
```

- `MYCS2` is the same layout without the digest; `MYCS1` is the same layout with
  a raw JSON manifest and no digest (`docs/FORMAT.md` section 2).
- The digest covers both length fields, the compressed manifest, and the codes.
  It does not cover the magic.
- Readers require `count * code_nbytes == C` and exactly 32 trailing bytes.

### 1.2 Manifest

The manifest is JSON, not canonical JSON. Python writes insertion order with
`separators=(",", ":")`; Node writes `JSON.stringify` of a spread object. Field
order and the volatile `created`/`updated` fields differ between producers, so
only the parsed content is a contract (`docs/FORMAT.md` section 1, "What
byte-identical means").

Required fields and codec-specific consistency rules are in
`docs/FORMAT.md` sections 3.2-3.4. `version` is the manifest schema version
(`2`), not the magic version. That is documented and not a defect.

### 1.3 `MYCD3` delta journal

```
off 0  6   magic ASCII "MYCD3\n"
repeat:
  op          u8      1=put, 2=delete
  key_length  u16le
  payload_len u32le   UTF-8 JSON bytes; 0 for delete
  dim         u32le   float32 count; 0 for delete
  key         key_length bytes UTF-8
  payload     payload_len bytes UTF-8 JSON
  vector      dim*4 bytes float32le
  crc32       u32le   over header||key||payload||vector
```

`MYCD2` uses the same 10-byte header without `op` (always a put) plus the CRC.
`MYCD1` is that header with no CRC (`docs/FORMAT.md` section 5.2).

### 1.4 Packed codes

- **D4:** `nbytes = ceil(dim * bits / 8)`, `dim % 4 == 0`, 2..8 bits. Per 4D
  block: nearest D4 point, clip to `±limit`, parity repair by moving the
  max-|q| coordinate inward, then write `q + 2^(bits-1)` LSB-first.
- **E8 base:** `base_nbytes = ceil(n_blocks * (8*base_bits + 1) / 8)`. Per 8D
  block: nearest E8 point, parity bit, `units = floor(point)` clipped, parity
  repair, then 8 units and 1 parity bit, contiguous LSB-first.
- **E8 residual:** `residual_nbytes = ceil(dim * residual_bits / 8)`,
  `code_nbytes = base_nbytes + residual_nbytes + 4`. Layout is
  `[base][residual][float32le scale]`, and the residual **starts at byte
  `base_nbytes`**, not at the last used base bit. When
  `n_blocks * (8*base_bits + 1)` is not a multiple of 8 (every dim not a
  multiple of 64) the gap bits are zero.
- Rounding is round-half-to-even; E8 uses `floor` for units. Unused high bits
  in the last byte are zero (`docs/FORMAT.md` sections 1, 4.1-4.3).

### 1.5 CRC-32

IEEE 802.3 reflected CRC-32, polynomial `0xEDB88320`, init `0xFFFFFFFF`, final
XOR `0xFFFFFFFF`. Node uses a 256-entry table; Python uses `binascii.crc32`.
They agree on every baseline and mutated journal tested. The CRC covers the
record body only, not the magic.

### 1.6 Lane ids

```
d4.v1.d<dim>.b4.q<base_bits>
e8.v1.d<dim>.b8.q<base_bits>.r<residual_bits>
```

`spec` is 1; `dim` is a positive multiple of the block; `base_bits` and
`residual_bits` are 2..8. All 56 dim-64 lanes produce identical strings from
`LaneSpec.lane_id()` and `laneId()` (`web/public/js/lane-codec.mjs`).

### 1.7 Canonical JSON

Python uses `json.dumps(v, sort_keys=True, separators=(",", ":"))`; Node uses a
recursive serializer with sorted `Object.keys`. The current receipt schema
contains only strings, integers, booleans, `null`, arrays, and short decimals,
so the two agree today (`docs/FORMAT.md` section 8). They diverge on values the
schema does not yet carry:

| value | Python | JavaScript |
| --- | --- | --- |
| `{"mse": 1.0}` | `{"mse":1.0}` | `{"mse":1}` |
| `{"x": 1e-7}` | `{"x":1e-07}` | `{"x":1e-7}` |
| `{"s": "café"}` | `{"s":"caf\u00e9"}` | `{"s":"café"}` |
| `{"n": NaN}` | `{"n":NaN}` (invalid JSON) | `{"n":null}` |

### 1.8 `MYCW1` WAL (Phase 5, host-owned)

```
magic "MYCW1\n"
frame: u32le body_length, body
body: op u8, then per op:
  1 put            key(u16le len + UTF-8) payload(u32le len + JSON) vector(u16le count + float32)
  2 put_many       u32le count, then count x (key, payload, vector)
  3 delete         key
  4 put_code       key, payload, code(u16le len + raw)
  5 put_many_code  u32le count, then count x (key, payload, code)
  6 delete_many    u32le count, then count x key
  7 batch          u32le count, then count x item
```

There is no per-frame checksum (`docs/FORMAT.md` section 6.2).

### 1.9 Endianness

Container lengths are explicit little-endian, packed bits are LSB-first, and
delta vectors use `"<f4"` / `writeFloatLE`. Two Python writers are not explicit:
`packed.py` writes the residual scale with `np.float32(x).tobytes()` and `wal.py`
writes vectors with `array.tobytes()`. Both are native byte order, so a
big-endian Python host would emit bytes that disagree with the spec. See F10.

---

## 2. Mutation matrix

Each row was applied to a real export and read by both readers
(`mycelium.portable.read_snapshot` / `PortableSnapshot` and
`MyceliumSnapshot.load`). "FC" = fails closed (raises), "READ" = accepted.

### 2.1 `MYCS3` container

| mutation | Python | Node | required | verdict |
| --- | --- | --- | --- | --- |
| magic byte 5 `3`->`4` | FC not a snapshot | FC | FC | ok |
| magic -> `MYCS2`, trailer kept | FC trailing bytes | FC trailing bytes | FC | ok |
| magic -> `MYCS2`, trailer dropped | **READ, no digest** | **READ, no digest** | FC per F2 discussion | **F2** |
| manifest_length +1 | FC truncated | FC (zlib eof) | FC | ok |
| manifest_length = 0xFFFFFFF0 | FC truncated | FC truncated | FC | ok |
| one compressed-manifest byte flipped | FC checksum | FC zlib | FC | ok |
| codes_length +1 | FC truncated | FC truncated | FC | ok |
| one code byte flipped | FC checksum | FC checksum | FC | ok |
| digest byte flipped | FC checksum | FC checksum | FC | ok |
| truncate 1 byte | FC truncated | FC truncated | FC | ok |
| append 1 byte | FC trailing | FC trailing | FC | ok |
| empty file / magic only | FC | FC | FC | ok |
| re-signed `dim=32` | FC (reshape) | **READ, dim 32** | FC | **F7** |
| re-signed `base_bits=7` | FC (IndexError) | **READ, wrong vectors** | FC | **F7** |

### 2.2 `MYCS2` / `MYCS1` (no digest by design)

| mutation | Python | Node | required | verdict |
| --- | --- | --- | --- | --- |
| code byte flip | READ, wrong vector | READ, wrong vector | undetectable without digest | expected |
| `dim` 64->32 | FC reshape | **READ dim=32** | FC | **F7** |
| `count` 16->8, codes kept | FC length | FC length | FC | ok |
| `codec` -> `packed-d4` | FC KeyError | FC missing params | FC | ok |
| `base_bits` 6->7 | FC IndexError | **READ, wrong vectors** | FC | **F7** |
| `base_scale` -> all 1.0 | READ, wrong vectors | READ, wrong vectors | undetectable without digest | expected |

### 2.3 `MYCD3` journal

| mutation | Python | Node | required | verdict |
| --- | --- | --- | --- | --- |
| op byte 1->3 | FC unknown op | FC | FC | ok |
| key_length flipped | FC checksum | FC checksum | FC | ok |
| dim flipped | FC checksum | FC checksum | FC | ok |
| CRC byte flipped | FC checksum | FC checksum | FC | ok |
| payload byte flipped | FC checksum | FC checksum | FC | ok |
| vector byte flipped | FC checksum | FC checksum | FC | ok |
| truncate last CRC byte | FC truncated | FC truncated | FC | ok |
| truncate mid-vector | FC truncated | FC truncated | FC | ok |
| append one garbage byte | FC truncated | FC truncated | FC | ok |
| torn append (record, no CRC) | FC truncated | FC truncated | recover tail | **F3** |
| torn append (partial header) | FC truncated | FC truncated | recover tail | **F3** |
| magic -> `MYCD4` | FC | FC | FC | ok |
| magic -> `MYCD1` (CRC body) | FC truncated | FC truncated | FC | ok |

A torn tail is correctly rejected, but there is no repair path, so one
interrupted append makes the whole journal, and therefore the whole snapshot,
unreadable. See F3.

### 2.4 `MYCW1` WAL

| mutation | observed | verdict |
| --- | --- | --- |
| vector float byte flipped | **accepted**, vector changed | **F6** |
| payload byte flipped (invalid JSON) | record dropped silently | data loss |
| frame length byte flipped | tail dropped | data loss |
| last byte truncated | tail dropped | intended |
| magic byte flipped, `repair=True` | file truncated to 0 bytes | destructive |

---

## 3. Existing receipts, tests, and fixtures to promote

`docs/FORMAT.md` section 10 already lists most of these. This audit confirms
they carry byte-level evidence and adds the last row.

| asset | what it pins |
| --- | --- |
| `labs/data/succession_node/fixture.json` + `single.mycs` + `shards/` | `file_sha256`, `codes_sha256`, `decoded_sha256`, keys/payloads hashes, Python top-k, shard `sha256`, `spec_hash`, lane fields. |
| `tests/succession_portable.test.mjs` | Node re-reads that set and compares hashes and top-k; truncation, checksum, and tampered-shard rejection. |
| `labs/data/lane_node_conformance.json`, `tests/test_lane_node_conformance.py` | 7+5 lane, 101-byte code, Node read parity. |
| `labs/reports/vant_75_parity.json`, `labs/reports/vant_shard_75_parity.json` | Python/Node parity receipts for the 7+5 lane. |
| `labs/data/python_delta_fixture.json`, `tests/test_portable_delta.py` | `MYCD3` round-trip, CRC rejection, truncation rejection. |
| `labs/data/browser_receipt_example.json`, `browser_receipt_verification.json`, `browser_receipt_legacy_example.json` | Canonical receipt id `d2ddc4cc0677e55895b74ff4797e3dbb` (JS only), verifier accept/reject. |
| `labs/data/shard_portable_report.json`, `labs/data/shard_report.json` | Shard manifest, lane agreement, per-shard checksums. |
| `tests/test_portable.py`, `tests/test_portable_shards.py`, `tests/test_succession_break.py` | `MYCS1`/`MYCS2`/`MYCS3` read/write, shard checksums, truncation and tamper rejection. |
| **new** `labs/data/codec_golden/packed_e8.json` | Exact `packed-residual-e8` code bytes and decoded float32 bytes for d64/d72/d24/d32, consumed by `tests/test_codec_golden.py` and `tests/codec_golden.test.mjs`. |

The new fixture is small (25 KB), deterministic (fixed seed), and covers dims
that are not multiples of 64, which no earlier vector did. The decoded values
are stored in Node's float32 order, matching the convention in
`experiments/succession_node_fixture.py`; `docs/FORMAT.md` section 9 compares E8
decode as float64, which is a different surface.

---

## 4. Findings

### F1 - `verified, pinned` - E8 residual offset for non-64 dims

**Hypothesis.** Node's residual offset could differ from Python's byte-aligned
one.

**Result.** The bug was real: `encodeVector` asserted `bit === baseNbytes * 8`
and then started the residual at `bit`, which rejected every dim that is not a
multiple of 64 and, if only the assertion were relaxed, would have packed the
residual at the wrong bit offset. Staging already carries the fix: it advances
`bit` to `baseNbytes * 8` before the residual, matching Python and
`docs/FORMAT.md` section 4.2. This branch does not change the encoder; it pins
the behaviour.

**Coverage added.** A parity sweep over dims {8,16,24,32,40,48,56,64,72,128} x
bits {(6,5),(7,3),(2,2),(8,8)} x 12 vectors reported **384 of 480 mismatches**
against the old code and **0 of 480** against the fixed code. The new golden
fixture pins d64, d72, d24, and d32 in both runtimes, and a Node-written d72
snapshot now loads in Python with the appended key as the nearest hit. Before
this fixture, no test exercised any dim except 64.

### F2 - `design consequence` (medium) - `MYCS3` downgrade to `MYCS2` strips integrity

**Hypothesis.** The digest excludes the magic, so the version is unauthenticated.

**Observed.** Taking a valid `MYCS3`, rewriting magic byte 4 `3`->`2` and
dropping the 32-byte trailer produces a file both readers accept as `MYCS2`. A
code byte flip in the downgraded file is then accepted and changes the decoded
vector (`v0[0]` 0.00235 -> 0.0762). No reader reports a downgrade.

**Why it happens.** `docs/FORMAT.md` section 3.5 requires a `MYCS3` reader to
accept `MYCS1` and `MYCS2`, and section 1 states that checksums detect
corruption, not authorship. The downgrade is therefore within the current spec.
The consequence is still worth stating: "checksummed `MYCS3`" is not a property
of the bytes a reader receives, because any party who can write the file can
strip the digest.

**Recommendation (not applied).** For `MYCS4`, bind the magic/version into the
digest, or require an explicit compatibility flag to read `MYCS1`/`MYCS2`. Both
change reader behaviour, so they belong to a format decision, not this audit.

### F3 - `gap` (medium) - torn `MYCD3` tail is unrecoverable

`read_delta` and `readDelta` raise on any partial trailing record. A crash
between the record body and its CRC, or between two records, permanently poisons
the journal: `PortableSnapshot`/`MyceliumSnapshot.load` then fail, so the intact
base `MYCS3` is unreadable too. Unlike `wal.read_records`, there is no repair
option that truncates to the last complete, CRC-valid record.

**Recommendation.** Add a `repair`/`truncate_tail` mode that truncates at the
last good record boundary, mirroring the WAL. This is not in
`docs/FORMAT.md` section 11.

### F4 - `tracked` (medium) - canonical JSON is not cross-language for floats or non-ASCII

This is `docs/FORMAT.md` section 11.7. The audit adds the concrete divergence
table in section 1.7. `spec_hash` is Python-only and receipt ids are JS-only, so
nothing currently compares them. A perfect-recall receipt (`recall_at_10 ==
1.0`) or a non-ASCII label would hash differently in the two runtimes.

**Recommendation.** Pin the canonical form with a shared edge-value fixture:
`1.0`, `1e-7`, `-0`, non-ASCII keys and values, empty containers, and nested
arrays. `docs/FORMAT.md` section 8 already says not to add a float to a
canonical receipt without a cross-language test; this fixture would enforce it.

### F5 - `gap` (low) - lane-id parsers disagree on canonicality

`LaneSpec.from_lane_id` accepts and normalizes non-canonical ids
(`d4.v1.d64.b4.q6.r0`, leading zeros, uppercase kernel), so
`from_lane_id(x).lane_id() != x` is possible. JS `parseLaneId` rejects anything
that is not byte-identical to canonical and rejects any residual part on d4. A
Python-normalized id can therefore be rejected at the edge.

**Recommendation.** Make Python reject non-canonical ids, or expose an explicit
`normalize` flag, and share one conformance table. Not in
`docs/FORMAT.md` section 11.

### F6 - `tracked` (medium) - WAL frames have no checksum

This is `docs/FORMAT.md` section 11.4. The audit adds evidence: a one-bit flip
in a stored float is replayed as a different finite vector (0.0 -> 1.4e-45
observed) with no error, and a payload flip that still parses is applied
silently. `docs/FORMAT.md` section 6.2 already scopes WAL framing to Phase 5.

### F7 - `spec-vs-code` (medium) - readers do not validate manifest structure

`docs/FORMAT.md` section 3.2 requires the codec-specific fields to be "present
and consistent", but neither reader enforces it. There is no check that
`code_nbytes` matches `(codec, dim, bits)`, that `base_center` has `dim` entries,
or that `base_scale` has `n_blocks` entries. With a valid SHA-256 (a producer
bug, a migration, or a re-signed file) Node reads `dim=32` or `base_bits=7`
snapshots successfully and returns wrong vectors (`matrix[0]` 0.00235 -> 4.69).
Python raises, but incidentally, with a raw `IndexError`.

**Recommendation.** Validate the manifest against the codec before decoding and
raise a named `SnapshotFormatError`. This is cheap, does not change bytes, and
closes a spec-vs-code gap that is not in `docs/FORMAT.md` section 11.

### F8 - `tracked` (low) - no section directory (`MYCS4`) at audit time

`docs/FORMAT.md` sections 11.1-11.3 and `docs/FORMAT_PLAN.md` already cover this:
one monolithic compressed manifest, one contiguous code section, one whole-file
digest, so a ranged reader cannot fetch one code without the full manifest. No
new finding.

### F9 - `gap` (low) - duplicated parser in `read_manifest`

`read_manifest` reimplements the `read_snapshot` byte walk. A future layout
change can update one and not the other. It also reads the whole file to return
only the manifest. Not in `docs/FORMAT.md` section 11.

### F10 - `spec-vs-code` (low) - native-endian float32 in Python writers

`docs/FORMAT.md` section 1 requires float32 little-endian.
`packed.py` (`np.float32(scale).tobytes()`) and `wal.py`
(`array.tobytes()`) use native byte order, while `delta.py` and Node use
explicit little-endian. On a big-endian host Python would emit incompatible
bytes.

**Recommendation.** Use `"<f4"` / `.astype("<f4")` in both writers. Not in
`docs/FORMAT.md` section 11.

---

## 5. Gaps: no current test proves the contract

1. **Header byte offsets.** `tests/test_portable.py` recomputes offsets from the
   file, so a layout change that keeps writer and reader in sync passes. No test
   asserts the literal `6 / +4 / +M / +4 / +C / +32` layout.
2. **Digest scope.** No test proves the digest covers or excludes the magic, and
   no downgrade test exists (F2).
3. **Canonical JSON.** No cross-language test of `spec_hash`, receipt id, or any
   canonicalized value with a float or non-ASCII text (F4).
4. **Non-64 dims.** Closed for the encoder and decoder by
   `tests/test_codec_golden.py` and `tests/codec_golden.test.mjs` (F1). Still
   open for the `MYCS3` container and the shard reader.
5. **Torn `MYCD3` tail.** Tests cover a flipped CRC and a truncation, but not a
   crash between body and CRC, and not recovery (F3).
6. **Manifest structural consistency.** No test mutates `dim`, `base_bits`, or
   `code_nbytes` while keeping a valid digest (F7).
7. **WAL frame integrity.** No test flips a vector or payload bit (F6).
8. **Lane-id canonicality.** No test compares the Python and JS parsers (F5).
9. **Mixed-version matrix.** `MYCS3` magic with a `MYCS1` body, `MYCD3` magic
   with a `MYCD2` body, and similar combinations are untested.
10. **Section directory.** No `MYCS4` layout or range-read test existed at
    audit time (F8). T96 later adds `mycelium/portable4.py`,
    `tests/test_portable4.py`, and `tests/portable4_node.test.mjs`.
11. **Endianness.** No test forces `"<f4"` or runs on a big-endian host (F10).

---

## 6. Recommended next step

Promote the fixtures in section 3 into one `tests/format_conformance` entry
point that runs the same vectors through Python, Node, and the browser codec and
asserts: exact header offsets, digest scope, manifest structural validity,
canonical JSON bytes, and lane-id canonicality. Resolve F7 (structural
validation) and F3 (delta repair) before `MYCS4`, because both change reader
behaviour at the format boundary without changing bytes.

## 7. Reproduction

The probes are throwaway scripts under `/tmp`; they are not committed. To
regenerate the golden vectors and re-run the contract:

```bash
python -m experiments.codec_golden
python -m pytest tests/test_codec_golden.py -q
node --test tests/codec_golden.test.mjs
python -m pytest -q
node --test tests/*.test.mjs
```
