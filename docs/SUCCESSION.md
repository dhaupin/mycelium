---
permalink: succession
layout: default
title: "Storage succession"
description: "Status: proven locally (T54) and on two real corpora (T54b), 2026-12-09 Scope: one local writer, local readers, no network or distributed claims."
---

# Storage succession

**Status:** proven locally (T54) and on two real corpora (T54b), 2026-12-09
**Scope:** one local writer, local readers, no network or distributed claims.

Storage succession means the corpus survives the storage mechanism. A codec,
snapshot format, shard count, or index can change while keys and payloads remain
the same, old data remains readable, rollback remains possible, and new writes
still work after the change.

## What is proven

`python -m experiments.succession_proof` builds one deterministic corpus and
runs these transitions:

| Step | Generation | Count | Vector MSE | Max abs error | Recall@10 | Bytes | B/vector |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | `exact-flat` | 128 | 0.00000000 | 0.000000 | 1.0000 | 32827 | 256.46 |
| 1 | `d4-6` | 128 | 0.07358362 | 0.109698 | 0.9500 | 9299 | 72.65 |
| 2 | `e8-6-5` | 128 | 0.00012031 | 0.003045 | 0.9875 | 15134 | 118.23 |
| 3 | `e8-6-5-chained` | 128 | 0.07377803 | 0.110738 | 0.9500 | 14289 | 111.63 |
| 4 | `e8-4-shard` | 128 | 0.00022399 | 0.007408 | 0.9875 | 21442 | 167.52 |
| 5 | `portable-e8` | 128 | 0.00012031 | 0.003045 | 0.9875 | 14072 | 109.94 |

Byte counts are from the committed run. The snapshot metadata includes a
timestamp, so a fresh run can differ by a few compressed bytes; the keys,
payloads, errors, and recall are stable for the fixed seed.

The exact generation is the baseline. D4 is deliberately lossy. E8 is built
directly from exact and is near-lossless on this corpus. The chained row proves
that a second lossy transition does not silently corrupt keys or payloads; it
does carry the first loss forward, which is why the policy below prefers the
fewest changes. The sharded row proves that deterministic key routing and a
four-file layout preserve the logical corpus. The portable row proves the
checksummed `MYCS3` path preserves the decoded vectors.

The report also proves:

- **rollback:** reopening the untouched exact generation returns the original
  keys, payloads, vectors, and a zero reconstruction error;
- **empty corpus:** an empty exact generation and an empty exact -> E8
  migration both reopen with zero records and zero error;
- **post-succession mutation:** after E8 migration, 16 new records are added and
  8 old records are deleted; the reopened store has 136 records, the expected
  keys, and recall 1.0 on the query set;
- **tamper rejection:** a truncated snapshot and a portable file with one
  flipped checksum byte both fail to load;
- **sharded portable output:** four `MYCS3` shard files plus a manifest are
  written, and `ShardedDB.load_portable` re-reads and verifies the manifest,
  checksums, lane spec, lane visibility, counts, and key routing;
- **read-only reads:** verifying or exporting a generation does not rewrite it,
  so rollback is a pointer change and read-only media can serve a generation;
- **edge corpora:** empty and one-record corpora survive every generation,
  including a four-shard generation where three shards are empty.

`tests/test_succession_break.py` adds the adversarial half: payload drift,
missing/extra/duplicate keys, dimension and declaration mismatches, corrupt
shard manifests, portable truncation and trailing bytes, rollback byte
stability, delete/re-add, and duplicate-key updates. `tests/test_portable_shards.py`
does the same for the portable shard manifest. See
`labs/reports/T54_BREAK_HUNT.md`.

## Real-corpus follow-up

`python -m experiments.succession_real` repeats the same transitions on
sklearn's bundled `load_digits` (1500 records, 64 dimensions) and on a 20
Newsgroups TF-IDF + LSA corpus (1500 records, 64 dimensions). Both runs report
`status: proven` in `labs/data/succession_real_report.json`; the full writeup is
`labs/reports/T54_REAL_CORPUS.md`.

Headline results:

- keys, payloads, rollback, mutation, truncation, and tamper behaved exactly as
  in the synthetic proof;
- E8 stayed near-lossless (relative MSE 1.6e-4 on digits, 4.9e-6 on LSA) with
  recall 0.985 and 0.9983;
- D4@6 was corpus-dependent: relative MSE 0.052 and recall 0.825 on
  standardized digit pixels, so the default policy rejected it there on both
  MSE and recall; on LSA it stayed eligible (relative MSE 0.0021, recall 0.95);
- the 4-shard refit had relative MSE 2.6e-4 on digits and 9.7e-6 on LSA. It
  stayed eligible on digits (recall 0.986) but was rejected on 20 Newsgroups
  (recall 0.8817): near-duplicate posts tie at the top-10 boundary, and the
  stable key-order tie-break can pick a different tied record after a
  per-shard refit.

The policy selected `e8-6-5` on both corpora because it changes the fewest
fields. These are quality results about lossy candidates, not failures of the
succession invariants.

The merged base already breaks distance ties by stable key order on both sides
of the recall comparison, so an exact generation scores 1.0. The only library
change here makes that helper public as `recall_at_k` (behavior unchanged) so
the experiment can score the merged shard-portable output; tests cover the
public helper. The tie rule is visible in the news result: a threshold rule
that accepts every record at the k-th distance would score that shard near
0.998, while the stable key-order rule scores 0.8817 at the same
reconstruction error.

## Invariants

For every generation:

1. The key set is exactly the source key set.
2. Payloads are exactly equal, including nested values.
3. The record count matches.
4. The generation declares its codec, bits, shard count, and format version,
   and the declaration is checked against the snapshot on read.
5. The actual on-disk metadata is read back and compared with the generation
   label; a wrong codec, bit count, format version, or shard count fails.
6. A lossy generation reports vector MSE, maximum absolute error, and search
   recall instead of claiming byte equality.
7. The portable generation carries a checksum and is rejected if it changes;
   truncated files and trailing bytes are rejected.
8. A shard manifest must have contiguous, unique shard entries whose count,
   checksum, storage codec, lane visibility, and key routing match each shard
   file.

The exact generation is the only one that claims zero vector error. A compact
generation is allowed to be lossy; it is not allowed to lose a key, change a
payload, or silently accept a corrupt file.

## Least-volatile succession policy

`SuccessionPolicy` chooses a successor in this order:

1. fewest changed generation fields;
2. lowest vector MSE;
3. fewest bytes;
4. stable name as the final tie-break.

Candidates that exceed `max_mse`, fall below `min_recall`, or change more than
`max_changes` fields are rejected. With the default policy, the proof selects
`e8-6-5`: it changes only `compact` from `exact-flat`, while D4 also changes the
codec. This is the "least volatile" rule: do not change a second knob to save
bytes when a one-knob successor already clears the loss budget.

The policy is a filter, not an automatic default change. A human still chooses
the target and signs off.

## Reproduction

```bash
python -m experiments.succession_proof
python -m experiments.succession_real
python -m pytest -q tests/test_succession.py
```

The proof writes `labs/data/succession_report.json` and a disposable working
tree under `labs/data/succession/`. The real-corpus run writes
`labs/data/succession_real_report.json` and `labs/data/succession_real/`. The
reports are the evidence; the working trees are not committed. A machine
without the 20 Newsgroups cache can run `--datasets digits` or populate the
cache once with `--fetch-news`.

## What this does not prove

- multi-writer or distributed succession;
- crash safety during a migration (the source is kept untouched, so rollback is
  a pointer change, but the migration process itself is not online);
- arbitrary third-party codecs or plugins;
- real-embedding quality on a production corpus (two public corpora are now
  covered, but they are not a production embedding stream);
- cryptographic signatures or provenance. The manifest hash is content
  addressing, not a signature;
- identical trailing-byte strictness inside a compressed manifest: both readers
  reject trailing bytes at the file level, but Node does not yet reject bytes
  appended inside a `MYCS2` manifest.

These are deliberate boundaries, not hidden claims. The full break-hunt record
is in `labs/reports/T54_BREAK_HUNT.md`.
