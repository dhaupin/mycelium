# T266-PERF-M7WWC - Precision shelf on real corpora

Date: 2026-12-19
Branch: `hypha/0.4.0-overhaul`
Harness: `experiments/precision_shelf.py`
Receipt: `labs/data/precision_shelf_t266_m7wwc.json`

## Question

Where does extra decimal or bit precision stop buying meaningful top-k recall?
The "shelf" is the point where recall has flattened and more precision mostly
adds bytes. A second target is the smallest precision with zero missed top-10
results on the held-out queries, as a proxy for the near-exact regime.

## Reproduce

```bash
PYTHONPATH=. python3 experiments/precision_shelf.py
```

Full run: ~28 s on the 2-core runner. Focused helper tests:

```bash
python3 -m pytest -q tests/test_precision_shelf.py
```

## Method

- Corpora:
  - `20newsgroups_lsa64`: 20 Newsgroups LSA 64D, 3,000 fit / 1,000 queries,
    seed 7. Zero-norm rows are removed before the split (329 of 11,314; zero
    vectors have undefined ranking and create arbitrary ties). Corpus hash
    `d47d6e0c2c97...`.
  - `digits64`: sklearn digits, standardized 64D, 1,197 fit / 600 queries,
    seed 7. Corpus hash `fccc407a4a01...`.
  - `repo_text_lsa64`: repository Markdown TF-IDF + 64D SVD, 770 fit / 1,142
    queries, seed 7. Corpus hash `6ffaf1f40acb...`.
- Queries stay unquantized, matching the store search path. Truth and
  predictions use exact squared L2 and stable tie order by training index.
- Metrics: `recall_at_1`, set `recall_at_10`, ordered top-10 equality
  (`exact_order_rate`), rate of queries with no missed top-10 (`zero_miss`),
  mean absolute top-10 rank error, and reconstruction MSE.
- Sweeps: float16/bfloat16/float32; coordinate decimal rounding (0-8);
  squared-L2 score rounding (0-8); per-dimension min/max uniform scalar
  quantization (2-12 or 2-16 bits); existing packed D4/E8 (2-8 bits); existing
  residual E8 (base 4/6/8, residual 2-8); experimental high-bit residual E8
  (base 6 and 8, residual 9-16) built on `PackedE8Codec` with per-vector
  max-abs residual scale.

## Headline findings

### 1. The decimal shelf is real, but corpus-dependent

For coordinate rounding, "within 1e-3 of the family plateau" lands at **3-4
decimal places** on all three corpora. Zero missed top-10 queries need **4
digits (digits)** to **6 digits (20 Newsgroups)**:

| corpus | shelf (within 1e-3) | first zero-miss | shelf bytes (est.) | zero-miss bytes (est.) |
| --- | ---: | ---: | ---: | ---: |
| 20newsgroups | 4 decimals | 6 decimals | 110 B | 161 B |
| digits | 3 decimals | 4 decimals | 98 B | 123 B |
| repo text | 4 decimals | 5 decimals | 107 B | 136 B |

Fixed-point bytes are payload estimates from per-dimension ranges at 10^-d
(metadata not included). In this regime the shelf saves ~20-30% over the
zero-miss point, but the zero-miss point still reaches only ~1.6-2.1x
compression against float32 (256 B).

### 2. Score precision has its own shelf

Rounding only the squared-L2 scores shows the same cliff, shifted slightly
earlier on digits:

| corpus | recall@10 at 2 dec. | 3 dec. | 4 dec. | 5 dec. | 6 dec. | first zero-miss (top-1 + top-10) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 20newsgroups | 0.9799 | 0.9978 | 0.9998 | 1.0000 | 1.0000 | 6 dec. |
| digits | 0.9997 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 3 dec. |
| repo text | 0.9888 | 0.9987 | 1.0000 | 1.0000 | 1.0000 | 5 dec. |

At **4 decimal score precision**, recall@10 is already 0.9998-1.0000. Rank-1
is 0.999-1.000. Exact ordered top-10 is more sensitive: 6 decimals are needed
on 20newsgroups, while digits and text reach it at 4-5 decimals. This matches
the raw top-10 boundary margins: 20newsgroups has 76/1,000 queries with a
top-10 margin below `1e-3` and 4/1,000 below `1e-5`; digits has zero queries
below `1e-3`.

### 3. Residual E8 is the lever for near-exact recall

Existing 8-bit packed D4/E8 tops out well below near-exact (recall@10
0.959-0.994, zero-miss 0.62-0.94). Existing residual E8 is much stronger, and
the high-bit sweep reaches one-miss-free splits:

| codec (64D) | bytes | 20news r10 / zero-miss | digits r10 / zero-miss | text r10 / zero-miss |
| --- | ---: | ---: | ---: | ---: |
| packed-d4 8-bit | 64 | 0.9884 / 0.884 | 0.9592 / 0.622 | 0.9940 / 0.940 |
| packed-e8 8-bit | 65 | 0.9907 / 0.907 | 0.9628 / 0.653 | 0.9944 / 0.944 |
| residual q6r5 (default) | 93 | 0.9976 / 0.976 | 0.9912 / 0.912 | 0.9992 / 0.992 |
| residual q6r7 | 109 | 0.9991 / 0.991 | 0.9987 / 0.987 | 0.9999 / 0.999 |
| residual q8r8 | 133 | 0.9997 / 0.997 | 0.9995 / 0.995 | 1.0000 / 1.000 |
| high residual q6r9 | 125 | **1.0000 / 1.000** | 0.9992 / 0.992 | 0.9999 / 0.999 |
| high residual q6r10 | 133 | 0.9999 / 0.999 | **1.0000 / 1.000** | **1.0000 / 1.000** |
| high residual q6r14 | 165 | 1.0000 / 1.000 | 1.0000 / 1.000 | 1.0000 / 1.000 |

At **q6r10 (133 B)**, all three held-out splits have zero missed top-10
queries and recall@1 = 1.0 (1.92x smaller than float32). At **q6r14 (165 B)**,
all three also reach 100% exact ordered top-10 on these splits. q6r9 (125 B)
already reaches zero misses on 20newsgroups, but not on digits or text.

The shelf for the existing residual family is around **q6r5-q6r7 (93-109 B)**:
within `1e-3` of family plateau, but still 0.1-1.2% of queries miss at least one
true top-10 neighbor. The high-bit residual shelf is **q6r9 (125 B)** within
`1e-3`; the remaining 8 B to q6r10 is what buys zero-miss consistency across
corpora.

### 4. Scalar uniform quantization

Uniform scalar shelf (within `1e-3`): 10-11 bits (80-88 B). Zero-miss on
digits and text needs **14 bits (112 B)**; 20newsgroups is still 0.9999
recall@10 at 16 bits (128 B) and does not reach zero-miss on this 1,000-query
split. Scalar quantization is competitive around the shelf, but E8 residual
q6r10 (133 B) gives stronger top-10 fidelity than scalar 16-bit (128 B) on
20newsgroups.

### 5. Float16/bfloat16 are not near-exact

At 128 B, float16 reaches recall@10 0.9997-0.9998 but only 0.997-0.998
zero-miss; bfloat16 reaches 0.9979-0.9988 recall@10 with worse rank order.
High-bit E8 residual q6r9/q6r10 is both smaller (125-133 B) and more accurate
on these corpora.

### 6. Recall is not monotonic in precision

Small precision changes can move a boundary winner either way: on 20newsgroups
q6r9 gives zero-miss 1.000 while q6r10 gives 0.999, and q6r8 (`0.997`) beats
q6r6/q6r7 slightly on ordered top-10. MSE falls monotonically, but top-k
recall does not. Choose a lane by measured top-k and margin behavior, not MSE
alone, and leave headroom above the last observed miss.

## Caveats and limits

- These are fixed holdout splits. Zero misses on Q queries only supports an
  upper miss-rate bound near 3/Q at 95% confidence (about 3e-3 for 1,000
  queries), not a 1e-12 guarantee. Claiming "one miss in a trillion" needs
  either exact rerank with original vectors, tie-aware scoring on a much larger
  query campaign, or both.
- 20newsgroups has exact boundary ties on 2/1,000 queries after dropping zero
  rows; tie order is stable by training index. Digits and repo text have zero
  exact boundary ties on these splits.
- Decimal fixed-point byte counts are payload estimates from per-dimension
  ranges and omit fit metadata. Score rounding rows report 4 B (one float32
  score) and are about ranking precision, not vector storage.
- Timing fields are single-run indicative, not a controlled speed benchmark.
  `encode_ms` for the existing codecs uses the current Python batch path;
  high-bit residual encode/decode was prototyped locally in the harness.
- The high-bit residual sweep keeps the existing max-abs per-vector residual
  scale. Clipping at 99.9/99/95% quantiles was tested in an ad-hoc probe and
  made MSE and recall worse on 20newsgroups, so max-abs remains the baseline.
- No product quantization, IVF, or Hadamard rotation was included here; those
  are separate lanes. No universal claim is made beyond these three corpora.

## Next steps

1. Add an opt-in high-bit residual E8 codec family with 9-16 residual bits and
   deterministic `q6r9` / `q6r10` / `q6r14` presets, keeping existing codec
   bytes and default lane frozen.
2. Pair the high-bit codec with exact float32 rerank where the store has
   originals; portable code-only reads can then choose the near-exact preset.
3. Test rotations, robust base fit, and E8 residual lattice coding for the same
   byte budget; run a larger query campaign and an SIFT slice before promoting
   any lane above the default.
