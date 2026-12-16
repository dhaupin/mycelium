# E1 packed-e8 portable snapshot - break hunt

```text
AGENT: mycelium-break-hunter
BRANCH: hunter/e1-base-snapshot-20261211
PR: https://github.com/dhaupin/mycelium/pull/24
SURFACE: portable snapshot manifest and compact codec width
HYPOTHESIS: a manifest that declares a code width different from the codec's
            real width is trusted, so codes are sliced and decoded at the wrong
            stride without an error.
OBSERVED: a packed-e8 `MYCS3` with `code_nbytes=1` and a valid SHA-256 loads
            without error and returns wrong vectors (max abs error 5.55 on a
            64D, 8-vector snapshot). The same fail-open exists in the local
            `.npz` compact loader with short code rows (max abs error 6.20).
CLASS: silent-corruption
SEVERITY: high
FIX/TEST: `mycelium/store/codecs.py` rejects a declared `code_nbytes` that
            disagrees with the codec; `mycelium/store/kv.py` rejects short or
            padded `.npz` code rows and a mismatched `compact.nbytes`.
            Regression tests in `tests/test_packed_e8.py`.
NEXT: apply the same width cross-check to the Node reader
            (`integrations/vant/lib/mycelium-snapshot.js`) and the generated
            browser codec copy; both still trust `code_nbytes`.
```

**Task:** adversarially test standalone packed-e8 portable snapshots for data
loss, silent corruption, crashes, and fail-open behavior.
**Branch:** `hunter/e1-base-snapshot-20261211`, based on `staging`.
**Date:** 2026-12-11.
**Sources read:** `docs/DB.md`, `docs/PACKAGE.md`, `docs/FORMAT.md`,
`mycelium/portable.py`, `mycelium/portable_reader.py`,
`mycelium/store/codecs.py`, `mycelium/store/kv.py`,
`mycelium/store/packed.py`, `mycelium/store/delta.py`,
`integrations/vant/lib/mycelium-snapshot.js`, `shared/codec-core.js`.

**Environment:** Linux 6.8.0-1055-gke x86_64, Python 3.13.15, numpy 2.5.5,
Node v24.22.3. Probe corpus: 8 vectors x 64D, compact `packed-e8` at 6 bits,
exported to `MYCS3`. A clean file is 1384 bytes; the tampered file below is
999 bytes. All work used `/tmp/e8hunt/`; no repository data was modified.

> **Status update (2026-12-16):** several follow-ups from this hunt are now
> closed. The shared JS codec (`shared/codec-core.js`, and therefore the
> generated browser copy) rejects a manifest `code_nbytes` or `n_blocks`
> mismatch (`tests/codec_shared.test.mjs`, `tests/packed_e8_write.test.mjs`), so
> the Node/browser part of gap 1 and gap 2 are fixed. Gap 3 is now defined
> behavior: replay is last-write-wins, a repeated key replaces the row, and the
> duplicate counts are reported (`tests/test_portable_delta.py`). The attack
> matrix and measurements below remain the 2026-12-11 record.

---

## 1. Attack matrix

`MYCS3` framing and checksum were built with `mycelium.portable.read_snapshot`
so every tampered file carried a **valid** SHA-256. This separates a malformed
*manifest* from a damaged *file*: the checksum is not a schema check.

| # | Mutation | Result |
| --- | --- | --- |
| 1 | `code_nbytes=1`, codes re-sliced to `count*1`, valid digest | **loaded, wrong vectors** (fail-open) |
| 2 | `code_nbytes=98`, codes zero-padded, valid digest | loaded; decoded equal because high bits are ignored (still accepts a malformed width) |
| 3 | `code_nbytes=-1` | rejected: `codes length mismatch` |
| 4 | `bits` in {0,1,9,16} | rejected: `bits must be between 2 and 8` |
| 5 | `dim=60` (not a multiple of 8) | rejected: `dim must be a multiple of 8` |
| 6 | `center` truncated to `n_blocks` entries | rejected: reshape error |
| 7 | `n_blocks=4` while `dim=64` | **loaded** (manifest `n_blocks` ignored; derived from `dim`) |
| 8 | `count` one larger than `len(keys)` | rejected: `count mismatch` |
| 9 | one flipped digest byte | rejected: `checksum mismatch` |
| 10 | 40 trailing bytes removed | rejected: `truncated` |
| 11 | `.npz` compact with 1-byte code rows | **loaded, wrong vectors** (fail-open) |
| 12 | `.npz` compact with `compact.nbytes=1` | **loaded, wrong vectors** (fail-open, same root cause) |
| 13 | empty packed-e8 store exported | loaded, `count=0`, `code_nbytes=49` |
| 14 | base-E8 import via `load_portable().to_store()` | exact, `nearest` top-1 correct |
| 15 | delta sidecar on a packed-e8 base (put + delete) | Python applies it correctly |
| 16 | delta put of an existing key | count grows and the key appears twice (both runtimes) |

Rows 1, 2, 11, and 12 are the same defect: a declared code width is trusted
instead of being cross-checked against the width implied by the codec
parameters. Rows 4-6, 8-10 fail closed as intended.

---

## 2. Finding: code width is trusted, so a malformed manifest silently corrupts

### 2.1 Portable `MYCS3` (high)

`PortableSnapshot.__init__` read `manifest["code_nbytes"]` and used it both for
the length check and for slicing:

```python
self.code_nbytes = int(manifest.get("code_nbytes", self.codec.nbytes))
...
if len(codes) != self.count * self.code_nbytes:
    raise ValueError("portable snapshot codes length mismatch")
self.codes = [codes[i*self.code_nbytes:(i+1)*self.code_nbytes] ...]
```

`codec_from_metadata` derived the real width from `dim`/`bits` but never
compared it to the declared value. A manifest with `code_nbytes=1` and one
byte per record therefore passed the length check and decoded every code from
a single byte. `PackedE8Codec.decode` reads `int.from_bytes(code, "little")`,
which does not reject a short code, so the result is a plausible-looking but
wrong vector with no exception. The same is true for a padded width: extra
high bits are ignored.

Because the SHA-256 covers the manifest and the codes, a producer bug or a
version mismatch can ship this shape with a **valid** checksum. The checksum
proves the bytes are intact, not that the manifest describes the codes.

**Impact:** silent wrong vectors, wrong top-k, and a corrupted re-export. No
crash and no error surface, so a caller cannot detect it.

### 2.2 Local compact `.npz` (high, same root cause)

`MyceliumKV.load` did `compact_codes = [bytes(row) for row in codes]` without
checking `codes.shape[1] == codec.nbytes`, and ignored the stored
`compact.nbytes`. A crafted or buggy `.npz` with 1-byte rows loaded and decoded
to wrong vectors.

---

## 3. Fix

Minimal, reader-side validation of the one invariant that both loaders missed:
the declared code width must equal the width the codec actually encodes.

- `mycelium/store/codecs.py` - `codec_from_metadata` now rejects a manifest
  whose `code_nbytes` disagrees with `codec.nbytes`:
  `packed-e8 manifest declares code_nbytes=1 but encodes 49`. This covers every
  manifest reader that builds a codec from metadata, including
  `PortableSnapshot`.
- `mycelium/store/kv.py` - `MyceliumKV.load` rejects a stored
  `compact.nbytes` that disagrees with the codec, and rejects code rows whose
  width is not `codec.nbytes`. A 1-D `codes` array is rejected the same way.

No writer, format byte, or safety check was weakened. A correct snapshot still
loads unchanged; the golden fixtures assert `codec.nbytes ==
manifest["code_nbytes"]`, so the new check matches the frozen format contract in
`docs/FORMAT.md` section 1 ("a reader must reject ... a count/length
mismatch").

---

## 4. Regression tests

`tests/test_packed_e8.py`:

- `test_portable_rejects_code_nbytes_mismatch` - writes a packed-e8 `MYCS3`
  with `code_nbytes=1`, re-sliced codes, and a recomputed digest; asserts
  `load_portable` raises `ValueError` mentioning `code_nbytes`.
- `test_snapshot_load_rejects_code_width_mismatch` - writes a compact `.npz`
  whose `codes` array has one column; asserts `MyceliumKV.load` raises
  `ValueError` mentioning `codes width`.

Both tests fail on the unpatched `staging` tree (`DID NOT RAISE ValueError`)
and pass with the fix.

---

## 5. Non-findings (expected or already fail-closed)

- Out-of-range `bits`, non-multiple-of-8 `dim`, and a wrong-length `center`
  are rejected by the codec constructors or `reshape`.
- `count`/`len(keys)` mismatch, a checksum flip, and truncation are rejected.
- An empty packed-e8 store exports a neutral base (`count=0`,
  `code_nbytes=49`) and reloads.
- A base-E8 snapshot imported through `load_portable().to_store()` preserves
  the vectors exactly and ranks the correct top-1.
- A delta sidecar on a packed-e8 base applies correctly in Python: deletes
  remove base keys and puts add new ones.
- `auto_flush=False` deferral is a deliberate path, not a defect.

## 6. Gaps and follow-ups

1. **Node and browser readers share the fail-open.** `MyceliumSnapshot` reads
   `manifest.code_nbytes` and `e8BaseCodecFromManifest` uses it as `nbytes`, so
   a `code_nbytes=1` packed-e8 snapshot loads in Node with wrong vectors
   (verified: no NaN, just wrong values). The browser copy
   (`web/dist/js/codec-core.js`) is generated from `shared/codec-core.js` and
   was out of scope for this branch. Fix both in one coordinated change and
   regenerate the web copy.
2. **Manifest `n_blocks` is ignored.** A manifest with `n_blocks=4` for a 64D
   codec loads because the reader recomputes `n_blocks` from `dim`. This is
   harmless today but `docs/FORMAT.md` says a reader must reject a
   count/length mismatch; consider validating it alongside `code_nbytes`.
3. **Delta put of an existing key duplicates the record.** Both Python and
   Node append the put instead of replacing the base row, so `count` grows and
   `nearest` can return the same key twice. The runtimes agree, so this is an
   existing contract gap rather than a packed-e8 regression. It should be
   decided explicitly (overwrite vs append) and documented.
