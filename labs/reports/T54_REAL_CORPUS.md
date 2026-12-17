# T54 real-corpus succession

**Status:** proven on two public corpora, 2026-12-09
**Branch:** `scout/succession-real-20261209`
**Evidence:** `labs/data/succession_real_report.json`
**Code:** `experiments/succession_real.py`, reusing `mycelium.store.succession`

The synthetic proof (`experiments.succession_proof`) uses seeded Gaussian
vectors. This run asks the same question on real embeddings: does a corpus
survive exact -> D4 -> E8 -> chained -> 4 shards -> portable without losing
keys or payloads, and does the least-volatile policy still choose a safe
successor?

Short answer: yes on both corpora. The interesting part is that the *quality*
of the lossy candidates is corpus-dependent, and the policy rejects a different
candidate on each corpus.

## Datasets

| Corpus | Source | Rows used | Dim | Preprocessing |
| --- | --- | ---: | ---: | --- |
| `digits` | `sklearn.datasets.load_digits` (bundled, no network) | 1500 corpus / 100 queries / 64 extra | 64 | per-coordinate standardization fitted on the corpus split |
| `20newsgroups-lsa` | `sklearn.datasets.fetch_20newsgroups` train split (11314 docs) | 1500 corpus / 60 queries / 40 extra | 64 | TF-IDF (10226 terms, `min_df=2`) + `TruncatedSVD(64)` fitted on the corpus split, then L2-normalized |

Both corpora use seed `7`, a single seeded permutation, and 64 dimensions so
D4 and E8 apply. The news run uses 1500 of 11314 documents; the TF-IDF
vocabulary and SVD basis are fitted on those 1500 documents only, and queries
and mutation records are projected into that space. Explained variance of the
64 LSA components is 0.136.

20 Newsgroups is an optional download. The committed report was produced from
the local scikit-learn cache (`~/scikit_learn_data`), so the run itself made no
network request. On a fresh machine either run
`python -m experiments.succession_real --fetch-news` once (about 13 MB) or run
`--datasets digits`.

## Commands

```bash
python -m experiments.succession_real
python -m experiments.succession_real --datasets digits --digits-count 200
python -m pytest -q tests/test_succession.py
python -m pytest -q
python -m experiments.succession_proof
```

The run takes about 14 s here (Python 3.13.15, NumPy 2.5.5, scikit-learn 1.9.1).
It writes `labs/data/succession_real_report.json` and a disposable working tree
under `labs/data/succession_real/` (gitignored, not committed).

## Results: digits (1500 records, 100 held-out queries)

| Step | Generation | MSE | Relative MSE | Max abs error | Recall@10 | Bytes | B/vector |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | `exact-flat` | 0 | 0 | 0 | 1.0000 | 108111 | 72.07 |
| 1 | `d4-6` | 3.181487 | 0.05216 | 0.98885 | 0.8250 | 52464 | 34.98 |
| 2 | `e8-6-5` | 0.009954 | 0.000163 | 0.03213 | 0.9850 | 115365 | 76.91 |
| 3 | `e8-6-5-chained` | 3.187828 | 0.05226 | 1.01239 | 0.8250 | 82235 | 54.82 |
| 4 | `e8-4-shard` | 0.016036 | 0.000263 | 0.05970 | 0.9860 | 140292 | 93.53 |
| 5 | `portable-e8` | 0.009954 | 0.000163 | 0.03213 | 0.9850 | 153891 | 102.59 |
| 6 | `portable-e8-sharded` | 0.016036 | 0.000263 | 0.05970 | 0.9860 | 159750 | 106.50 |

Relative MSE is the per-record squared error divided by the mean squared norm of
the corpus vectors (61.0 for this split); relative max error divides by the peak
absolute coordinate (38.7). Both are scale-free.

## Results: 20 Newsgroups LSA (1500 records, 60 held-out queries)

| Step | Generation | MSE | Relative MSE | Max abs error | Recall@10 | Bytes | B/vector |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | `exact-flat` | 0 | 0 | 0 | 1.0000 | 463179 | 308.79 |
| 1 | `d4-6` | 0.0020256 | 0.002093 | 0.02517 | 0.9500 | 180170 | 120.11 |
| 2 | `e8-6-5` | 0.0000047 | 0.0000049 | 0.000772 | 0.9983 | 249316 | 166.21 |
| 3 | `e8-6-5-chained` | 0.0020318 | 0.002099 | 0.02505 | 0.9500 | 232371 | 154.91 |
| 4 | `e8-4-shard` | 0.0000094 | 0.0000097 | 0.001301 | 0.8817 | 258184 | 172.12 |
| 5 | `portable-e8` | 0.0000047 | 0.0000049 | 0.000772 | 0.9983 | 211194 | 140.80 |
| 6 | `portable-e8-sharded` | 0.0000094 | 0.0000097 | 0.001301 | 0.8817 | 220930 | 147.29 |

Corpus mean squared norm is 0.968 and the peak absolute coordinate is 0.876.
Bytes include the JSON payload, not the vector code alone; the exact store is
therefore dominated by payload text, while the portable file compresses the
manifest and codes.

Recall@10 breaks distance ties by key on both the expected and decoded sides,
so an unchanged corpus scores 1.0 by construction. On a corpus with
near-duplicate records, a tiny refit can still move a record across the top-10
boundary when several records tie there; that is a real rank change under this
rule, not a reconstruction failure.

## Integrity evidence

Every generation passed the library's own checks, and the report records the
hashes explicitly:

- **Keys and payloads:** `keys_exact` and `payloads_exact` are true for all
  seven generations on both corpora. The library raises before recording
  evidence if a key set or payload changes.
- **Exact generation:** vector MSE 0, max error 0, and the decoded vector hash
  equals the source vector hash.
- **Rollback:** reopening the untouched exact generation returns the original
  keys, payloads, vectors, and a zero reconstruction error.
- **Post-migration mutation:** the E8 store is copied, 16 real held-out records
  are added, and 8 records are deleted. Both corpora reopen with 1508 records,
  exact keys and payloads, and recall 0.987 (digits) / 0.9983 (news).
- **Truncation:** a snapshot with its last 100 bytes removed fails to load
  (`BadZipFile` at the time; the T60 contract later normalizes unreadable
  snapshots to `ValueError`).
- **Tamper:** a portable `MYCS3` file with one flipped checksum byte is
  rejected (`portable snapshot checksum mismatch`).
- **Sharded portable:** four `MYCS3` shard files plus a manifest are written and
  read back individually. The merged key set and payloads are exact; shard
  counts are 359/375/371/395 (digits) and 376/376/365/383 (news).

## What the policy chose

The default `SuccessionPolicy(max_mse=1.0, min_recall=0.9, max_changes=3)`:

| Corpus | D4 | E8 | 4-shard | Selected |
| --- | --- | --- | --- | --- |
| digits | rejected: MSE above budget, recall below floor | eligible | eligible | `e8-6-5` |
| 20 Newsgroups | eligible | eligible | rejected: recall below floor | `e8-6-5` |

`e8-6-5` wins on the fewest changed fields (only `compact` changes from
`exact-flat`). The quality filter fires on a different candidate per corpus:
D4 is too lossy on standardized pixel data, while the 4-shard refit loses rank
stability on a corpus with near-duplicate documents.

## Findings against the synthetic proof

1. **Exactness is not synthetic-only.** Keys and payloads stayed byte-exact
   through every transition, rollback stayed byte-exact, and truncation/tamper
   rejection behaved the same as in the synthetic run.
2. **E8 is robust to real distributions.** Relative MSE was 1.6e-4 on digits and
   4.9e-6 on LSA, with recall 0.985 and 0.9983. The per-vector residual scale
   makes it insensitive to heavy-tailed pixel values.
3. **D4@6 is corpus-dependent.** On the synthetic Gaussian corpus D4 recorded
   MSE 0.0736 and recall 0.95. On standardized digit pixels it recorded relative
   MSE 0.052 (MSE 3.18) and recall 0.825, below the default floor. D4 fits one
   center/scale per 4D block over the whole corpus; digit pixels have large
   outliers (peak 38.7), so the quantization step is much coarser. This is a
   real limit, not a bug: the policy rejects D4 on that corpus. On LSA the same
   codec stays eligible (relative MSE 0.0021, recall 0.95).
4. **Sharding can lose rank stability without losing reconstruction.** On 20
   Newsgroups the 4-shard generation had relative MSE 9.7e-6 but recall 0.8817.
   Each shard refits the E8 codec on its own subset, and the corpus contains
   many near-duplicate posts, so tiny perturbations reshuffle tied records at
   the top-10 boundary. The policy rejects the shard on recall. On digits the
   same transition stayed eligible (recall 0.986). This is a ranking-stability
   result that the synthetic Gaussian corpus could not show.
5. **Chaining does not recover information.** D4 -> E8 carried the D4 error
   forward (relative MSE 0.052 on digits, 0.0021 on news) and did not improve
   recall. It also did not corrupt keys or payloads.

## Library change

The merged base already ranks both sides of the recall comparison with the same
stable key-order distance tie-break, so an exact generation scores 1.0. The only
library change on this branch makes that helper public as
`mycelium.store.succession.recall_at_k` (behavior unchanged, default `k=10`) so
the experiment can score the merged shard-portable output without importing a
private name. Tests cover the public helper (exact ties score 1.0, a moved
nearest record is a miss) and the full digits pipeline.

The tie rule matters for the news result: a threshold rule that accepts every
record at the k-th distance would count the near-duplicate boundary as correct
and score that generation near 0.998. The merged library uses the stable
key-order rule, so the committed report keeps 0.8817 and the policy rejects the
shard. Both numbers
describe the same reconstruction error; they differ only in how ties are
scored.

## Honest limitations

- One local writer and local readers. There is no multi-writer, distributed, or
  online-migration claim, and the source generation is kept intact, so rollback
  is a pointer change rather than a crash-safe online migration.
- D4 and E8 are fixed-width lossy codecs. Only the exact generation claims byte
  equality; the report gives MSE, max error, and recall for the rest.
- The 20 Newsgroups run needs the scikit-learn cache or a one-time download.
  A machine without it can still reproduce the digits half with
  `--datasets digits`.
- LSA preprocessing is fitted per corpus split, so this is not a claim about a
  production embedding pipeline or about generalization to unseen text.
- Recall@10 is sensitive to the tie rule and coarse on small corpora. The
  reported runs use 1500 records; a 120-record smoke run can move 8% of the
  score on one query. Treat recall on tiny corpora as a smoke signal, not a
  quality estimate.
- Snapshot byte counts vary by a few bytes between runs because each snapshot
  embeds a creation timestamp. Hashes, MSE, and recall are stable; the synthetic
  report has the same property.
- Payload bytes are included in the byte columns. These corpora use small JSON
  payloads, not large documents.
- No signatures or provenance: the manifest hash is content addressing, not a
  signature. No third-party or plugin codecs were exercised.
