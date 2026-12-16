# T42b: larger held-out evidence on a second real corpus

Date: 2026-12-09
Status: evidence gate passed; promotion remains **non-binding**
Harness: `python -m experiments.lane_second_corpus`

## Corpus

The preferred text corpus (20 Newsgroups) and Olivetti faces both returned
HTTP 403 in this environment. The harness uses sklearn's bundled digits data:
a real 64D image-pixel corpus with 1,797 documents. The split is 1,197 fit /
600 held-out queries, disjoint, across seeds 7, 11, and 23.

This is a **second real corpus and a larger holdout** than T39's 300 queries,
not cross-domain text evidence. The caveat is carried in the JSON and below.

## Result

All 56 lanes passed on all three seeds: **168 evaluations, 0 failed, 24 lanes
appeared on a per-seed Pareto frontier**.

| lane | B/code | mean MSE | mean recall@10 | vs default |
| --- | ---: | ---: | ---: | --- |
| `e8.v1.d64.b8.q6.r5` (default) | 93 | 0.01125298 | 98.8556% | - |
| `e8.v1.d64.b8.q7.r5` | 101 | 0.00264390 | 99.4556% | +8 B, -76.5% MSE, +0.60 pt |
| `d4.v1.d64.b4.q8` | 64 | 0.17252303 | 95.0889% | -3.77 pt |

7+5 improved recall at every seed (98.75 → 99.42, 99.00 → 99.50, 98.82 →
99.45). It is a bytes-for-accuracy trade, not dominance. D4 8-bit remains
smaller and less accurate. The default stays `e8.v1.d64.b8.q6.r5`.

## Protocol sensitivity

A parallel raw-pixel run (the closed PR #5 harness) measured 99.82% default vs
99.84% candidate (+0.02 pt) with lower absolute MSE. The standardized digits
preprocessing used here is canonical because the T39 fallback standardizes
pixels; the raw run is a useful sensitivity check, not a second gate. Both runs
keep the default and show that the recall gain is preprocessing-sensitive.

## Gate decision

- Second real corpus / larger holdout: **cleared** (digits, 1,197 / 600)
- Protocol sensitivity: documented; raw-pixel recall delta is only +0.02 pt
- Node 7+5 conformance: cleared by T42a
- Real role votes with COI: **not collected**; T225 later records a
  single-maintainer decision to keep 6+5 (no community roster or ballot)
- Migration note: draft exists at `docs/MIGRATION.md`; promotion is not
  authorized
- Binding promotion: **not authorized**

## Artifacts

- `labs/data/lane_second_corpus.json`
- `labs/data/lane_second_corpus_scores.jsonl`
- `experiments/lane_second_corpus.py`
- `tests/test_lane_second_corpus.py`

## Caveat

Digits is image-pixel modality. These numbers do not prove a text-domain gain.
A text corpus remains desirable when the 20 Newsgroups download is available.
