# Text holdout for the Hadamard lane transform

Status: decision recorded. Hadamard stays opt-in, not a default lane.

## Corpus

The text holdout is the repository's own prose: 51 Markdown files, 1,071
deduplicated chunks, 64D LSA embeddings. The embedding is TF-IDF over word
unigrams and bigrams, then a truncated SVD, L2-normalized. Queries are the
first 40 words of held-out chunks, so they are shorter and noisier than the
training chunks.

This is LSA, not MiniLM or BGE. It is real text, but it is not a neural
embedding. The result is a screening decision, not a claim about transformer
embeddings.

## Result

Three seeds, three lanes, identity vs. Hadamard. Full report:
`labs/data/lane_transform_gate.json`.

| Lane | Identity recall | Hadamard recall | Delta | MSE delta |
| --- | ---: | ---: | ---: | ---: |
| `d4.v1.d64.b4.q6` | 0.9793 | 0.9811 | +0.0018 | -0.00048 |
| `e8.v1.d64.b8.q6.r5` | 0.9997 | 0.9990 | -0.0007 | -0.00000 |
| `e8.v1.d64.b8.q7.r5` | 0.9997 | 0.9994 | -0.0002 | -0.00000 |

Code width is equal in every pair. The text corpus sits at the recall ceiling
for the E8 lanes, so there is no headroom for a transform to win. D4 gains a
small amount of recall and a larger relative MSE reduction, but 0.18 points is
below the 0.5-point promotion threshold.

## Decision

Hadamard remains an opt-in lane transform. It is not a default for E8 or D4.

Reasons:

- the E8 default lane is already at 99.97% recall on this text holdout;
- D4's +0.18 point recall gain is below the promotion threshold;
- the transform still has a real win on digits and the outlier corpus, so it
  stays available for lanes that need it.

Next evidence needed: a neural text embedding fixture (MiniLM or BGE). If a
transformer holdout shows a gain at the same byte width, revisit the default.
Until then, the lane id tag `t1-hadamard-s<seed>` is the honest way to opt in.

## Reproduce

```bash
python -m experiments.lane_transform_gate
python -m pytest -q tests/test_text_corpus.py
```

The gate now covers digits, a deterministic outlier corpus, and text LSA. The
`passed` flag is corpus-wide; the text rows are the decision evidence here.
