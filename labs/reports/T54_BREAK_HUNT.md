# T54 succession break hunt: silent acceptance, write-on-read, and sparse generations

Date: 2026-12-09
Base: `staging` @ `eb4b1fa`
Merged: `staging` @ `0540367` (PR #14, independent Node verifier)
Branch: `hunter/succession-break-20261209`
Environment: Linux 6.8.0-1055-gke (x86_64), CPython 3.13.15, numpy 2.5.5,
scipy 1.18.1, Node v24.22.3
Scope: one bounded adversarial run on the T54 succession surface
(`mycelium/store/succession.py`, `mycelium/store/sharding.py`,
`mycelium/portable.py`, `mycelium/db.py`). Every artifact lived under
`/tmp` or pytest `tmp_path`; the repository was not used as scratch space.

## Reconciliation with staging

This branch started at `eb4b1fa`. While it ran, staging merged PR #14, which
independently fixed four overlapping issues: empty flat-corpus verification and
migration, portable trailing bytes in both Python and Node, the recall distance
tie, and a metadata-label check inside `verify_generation`. Those are kept and
covered by tests here, but they are not claimed as this branch's discovery.

What remains specific to this branch:

- duplicate key sets are rejected (staging still collapses them silently);
- empty and sparse shard generations export portably (staging still raises for
  a zero-code shard);
- `MYCS2` manifests with trailing bytes inside the declared length are rejected
  (staging's `zlib.decompress` ignores them);
- `read_generation` and `export_portable` validate the generation declaration,
  and `write_generation` rejects an unsupported format version (staging checks
  the label only in `verify_generation`);
- shard reads and exports are read-only, so verifying does not rewrite the
  source (staging still flushes on close);
- shard manifest entries are validated: contiguous ids, unique files, per-shard
  count, storage codec, and key routing (staging trusts them).

## Hypotheses (written before probing)

The proof exercises a healthy 128-record corpus on the happy path. I expected
the edges to fail in these ways:

1. `verify_generation` compares key *sets*, so duplicate keys in the expected
   corpus could be accepted and silently reported with a smaller count.
2. Empty and one-record corpora would divide by zero, take `max()` of an empty
   array, or produce empty shards that cannot be exported portably.
3. `Generation` metadata (`format_version`, `codec`, `compact`) is descriptive
   only; nothing compares it to what is actually on disk.
4. The portable reader checks a lower bound on length but not the upper bound,
   so trailing bytes after the checksum are accepted.
5. Reading a sharded generation calls `ShardedDB.close()`, which flushes, so a
   "read" rewrites the source and rollback is not a pointer change.
6. Shard manifest fields that are not covered by `spec_hash` (`storage`,
   per-shard `id`, duplicate file entries) are trusted.

## Repro

The new `tests/test_succession_break.py` is the reproducible harness:

```bash
python -m pytest -q tests/test_succession_break.py
```

The probes below are the reduced forms used to characterise the failures
before fixing them (all under `/tmp`).

```python
# 1. duplicate key set accepted
write_generation(p, EXACT, keys + [keys[0]], vstack([vec, vec[:1]]), pay + [pay[0]])
verify_generation(p, EXACT, keys + [keys[0]], vstack([vec, vec[:1]]), pay + [pay[0]])
# before: returns Evidence(count=8) for a 9-key input; after: ValueError

# 2. empty corpus (flat part fixed on staging; shard part still failed there)
write_generation(p, EXACT, [], np.empty((0, 16)), [])
verify_generation(p, EXACT, [], np.empty((0, 16)), [])
# before (eb4b1fa): ValueError broadcast (0,) (0,16)

# 3. one record, four shards, portable export
write_generation(p, SHARDED, ["only"], vec[:1], [{}])
export_portable(p, SHARDED, out, 16)
# before: ValueError "portable export needs a compact snapshot with codes"
# after: 4 MYCS3 shards, 1 record total

# 4. trailing bytes
portable.write_bytes(raw + b"JUNK"); MyceliumDB.open_portable(portable)
# before (eb4b1fa): accepted, 12 keys; after: ValueError "trailing bytes"

# 5. declaration ignored
read_generation(e8_path, D4, dim)            # before: accepted
read_generation(e8_path, E8, dim + 8)        # before: accepted
write_generation(p, Generation("v2", format_version=2), ...)  # before: accepted

# 6. read mutates
before = sha256_tree(shard_dir); read_generation(shard_dir, SHARDED, dim)
# before: all shard files and manifest rewritten; after: unchanged

# 7. shard manifest trust
manifest["shards"] = [copy of shards[0] for _ in range(4)]   # before: accepted
manifest["storage"]["compact_codec"] = "packed-d4"          # before: accepted
# after: ValueError "duplicate shard file" / "codec does not match manifest"
```

## Observed at the base commit

```text
duplicate expected keys verify: ACCEPTED -> 8
empty corpus verify: REJECTED ValueError: operands could not be broadcast together with shapes (0,) (0,16)
empty migrate exact->e8: REJECTED IndexError: tuple index out of range
one-record sharded portable: REJECTED ValueError: portable export needs a compact snapshot with codes
trailing bytes open_portable: ACCEPTED -> 12
read declared d4 on e8 store: ACCEPTED -> 8
read declared dim mismatch: ACCEPTED -> 8
format_version=2 write: ACCEPTED -> /tmp/.../fv.myc
sharded read count 12 bytes unchanged? False
 duplicate shard entries: ACCEPTED -> (16, ['k005', 'k005', ...])
storage codec tamper open: ACCEPTED -> 12
  then put+flush+reload: REJECTED ValueError cannot reshape array of size 2 into shape (4,)
exact tie recall 0.0     # an exact store scoring below 1.0
```

The storage-codec case is the worst one: the manifest value was passed as a
load override, so reads looked fine, but the next flush wrote codes under the
manifest's codec label and the following load could not decode them. That is a
latent silent-corruption path opened by editing one JSON field.

## Fixes

| # | File | Change | Where |
| --- | --- | --- | --- |
| 1 | `store/succession.py` | `_unique_keys` rejects duplicate keys in `write_generation`, `verify_generation`, `verify_portable` | branch |
| 2 | `store/succession.py` | count-0 handling in `verify_generation` / `verify_portable`; `migrate` reshapes an empty corpus to `(0, dim)` | staging #14, kept |
| 3 | `portable.py` | zero-code compact snapshots export a neutral codec, so empty and sparse shards are representable | branch |
| 4 | `portable.py` | exact length checks for `MYCS3`/`MYCS2`/`MYCS1`; strict zlib inflate rejects bytes after the declared manifest | file checks from staging #14; inner inflate from branch |
| 5 | `store/succession.py` | `_check_declared` compares `format_version`, `compact`, `index`, shard count, and (when compact) codec/base bits/residual bits against the store; `write_generation` rejects an unsupported format version | label check in verify from staging #14; read/export/write gates from branch |
| 6 | `store/sharding.py` | `readonly=True` for `ShardedDB`; succession reads and exports use it, so a read never flushes | branch |
| 7 | `store/sharding.py` | manifest entries must have contiguous ids and unique files; per-shard `count` must match; shards load from their own metadata and must match manifest `storage`; every key must hash to its shard; corrupt JSON is a `ValueError` | branch |
| 8 | `store/succession.py` | recall treats distance ties as correct instead of an arbitrary key order | staging #14, kept |

`mycelium/db.py::export_portable` now allows a read-only handle and skips the
flush, so exporting does not rewrite the snapshot. Mutation still raises
`PermissionError`.

## Boundaries that held (no bug)

| Probe | Result |
| --- | --- |
| Payload mutation in the expected corpus | rejected (`payloads changed`) |
| Payload mutation on disk | rejected |
| Missing / extra keys | rejected with the missing/extra key names |
| Dimension mismatch (flat and sharded) | rejected |
| Wrong shard count | rejected |
| Corrupt manifest JSON / schema / spec hash | rejected |
| Missing shard file | rejected |
| Altered shard checksum | rejected |
| Shard holding keys routed elsewhere | rejected (new check) |
| Portable checksum flip | rejected |
| Portable truncation (file and manifest length) | rejected |
| Legacy `MYCS1`/`MYCS2` trailing bytes | rejected |
| Rollback after chained `E8 -> D4 -> E8` | source bytes unchanged, original verifies |
| Rollback after post-migration mutation | source bytes unchanged, original count restored |
| Delete then re-add (compact) | one key, new payload, within the compact error budget |
| Duplicate keys in one `put_many` batch | last write wins, store stays a map |
| One-record corpus (flat, E8, 4 shards, portable) | verifies; 3 empty shards export |
| Empty corpus (flat, E8, 4 shards, portable, migration) | verifies with count 0 |

## Documented limitations (not silently weakened)

1. **Python has no reader for `mycelium-shard-portable@1`.** Python writes the
   portable shard manifest; Node validates its checksums and fanout
   (`tests/test_vant_shard_lane_guard.py`, `tests/succession_portable.test.mjs`).
   Python's sharded portable output is therefore write-only in this repo, and
   its manifest checksums are not enforced by a Python read path.
2. **Manifest `storage` index tuning is not validated.** Codec, bits, compact,
   and index are checked against each shard's own metadata. Extra keys such as
   `candidates` are search tuning, not stored data; editing them changes recall,
   not the corpus.
3. **Proof byte totals are nondeterministic by a few bytes per run.** Snapshots
   embed an `updated` timestamp and portable manifests embed `created`, so
   compressed sizes move by 1-4 bytes. Counts, hashes, MSE, and recall are
   deterministic. The docs table is one representative run.
4. **An empty non-compact generation cannot export portably.** Portable export
   requires compact codes; this is rejected with a clear error and was already
   true before the fix.
5. **Migration remains offline.** A crash mid-migration leaves a partial target;
   the untouched source is the rollback path. Already documented in
   `docs/SUCCESSION.md`.
6. **The portable checksum is not a signature.** A party that rewrites the
   manifest can recompute it. Already documented.
7. **Shard routing validation costs one SHA-256 per key on load.** This is the
   price of rejecting a shard file whose keys do not belong to its slot.

## Verification

```bash
python -m pytest -q                                  # 248 passed
python -m experiments.succession_proof               # proven, 13/13 checks
node --test tests/*.test.mjs                         # 50 pass, 0 fail
python -m experiments.sharded_db                     # reload count 492, recall 1.0
python -m examples.quickstart                        # ok
```

The new file adds 19 adversarial tests. **11 of the 19 fail on current
`staging` (`0540367`)**; the eight that pass are the cases staging's T54
verifier already covers (empty flat corpora, portable file truncation and
trailing bytes, distance ties) plus payload, rollback, and delete/update
behaviour. `tests/test_lane_real.py` needs the `experiments` extra
(`scikit-learn`), which was installed for this run.

## Next

- Add a Python reader for the portable shard manifest so its per-shard
  checksums are enforced on read, not only in Node.
- Consider removing timestamp fields from the reproducibility path, or freeze
  them in the proof, so the evidence file is byte-stable.
- Mirror the strict inner-manifest inflate check in the Node reader; Node now
  rejects trailing bytes at the file level but not inside a `MYCS2` manifest.
