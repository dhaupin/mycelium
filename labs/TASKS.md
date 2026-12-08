# TASKS

Last updated: 2026-12-08
Current focus: T5 (real embeddings) and T6 (packed codes).

Status values: `todo`, `in_progress`, `done`, `blocked`.

| ID | Task | Status | Notes |
| --- | --- | --- | --- |
| T1 | D4 quantizer: exact decoder, keys, 24-cell viewer | done | 0/300 decoder mismatches; 8.6% lower G than Z4 |
| T2 | Mobile support: burger nav, touch, collapsible HUD | done | deployed on CF Pages |
| T3 | D4 4D cell index with multi-probe + exact rerank | done | 99.7% recall@10 at 8.8% candidates |
| T4 | D4 product-quantized index for D=4m | done | 13.5x compression, 96.0% recall@10 |
| T5 | Real embeddings benchmark | done | 96.4% at 21.5% (4D); 97.1% at 3.75% (64D) |
| T6 | Packed fixed-width D4 codes | done | 48 bytes, 5.3x, MSE 0.0025, 96.9% |
| T7 | IVF coarse quantizer for high-D | done | 99.9% at 5.9% scanned (synth); 96.9% at 28% (real) |
| T8 | E8 (8D) vs D4 (4D) for product quantization | todo | E8 is denser in 8D |
| T9 | KV API + persistence | todo | put/get/delete/nearest, on-disk format |
| T10 | Validate the 3D/4D cut-and-project | todo | fork #2 |
| T11 | Duoprism sweeps / exceptional polytopes | todo | fork #3 |

## T5 - Real embeddings benchmark

Acceptance criteria:

- Load a real corpus and build dense embeddings without synthetic generators.
  First target: 20 Newsgroups, TF-IDF (20k features), TruncatedSVD to 64D.
- Report the 4D index on a PCA-4 projection (recall@10, candidates, latency).
- Report D4-PQ on 64D (recall@10, candidates, reconstruction MSE, compression).
- Hold out queries from the same distribution; record seed and parameters.
- Save `labs/data/d4_real_report.json` and add a site section.

Fallback if the download fails: `sklearn.datasets.load_digits` (64D) and
`fetch_olivetti_faces` (4096D), both real data. Say which one was used.

## T6 - Packed fixed-width codes

Acceptance criteria:

- `PackedD4Codec`: fit per-block center and scale, encode 4 coordinates at
  `bits` bits each, fixed bytes per vector, exact decode.
- Handle clipping and parity after clipping (keep the point in D4).
- Report bytes/vector and compression versus float32 and versus the
  variable-length integer keys.
- `PackedD4PQIndex` uses the codec, stores packed codes, and searches with ADC
  over decoded vectors plus exact rerank.
- Tests: pack/unpack, clipping, parity, round-trip error, compression ratio,
  and exact search with full candidates.

## Handoff checklist

- [x] `python -m pytest -q` passes (53 tests).
- [x] `python -m experiments.build_web` rebuilds `web/`.
- [x] `labs/data/d4_real_report.json` is committed.
- [x] `TASKS.md` statuses and "Next action" are current.
- [x] Push to `main`. CF Pages serves `web/` with pretty URLs (`.html` is
      stripped, links 308-redirect).

## Next action

T7 is done. Results are in `LAWS.md` (L6-L9), `labs/data/d4_real_report.json`,
and `experiments/out/d4_store_report.json`. Next: T8 (E8 vs D4 for 8D product
quantization), then T9 (KV API + persistence). Carry forward two lessons:
always fit per-block center/scale (L7), and encode residuals, not raw vectors,
inside an IVF cell (L9).

## Session log

- 2026-12-08: T3/T4 committed (`0458e0f`); T5/T6 implemented with real 20
  Newsgroups embeddings and fixed-width packed codes; 48 tests pass. Site
  rebuilt with a real-data section. Cloudflare deploy verified (`/d4`,
  `/d4-store`; `.html` is stripped by pretty URLs).
- 2026-12-08: T7 IVF coarse quantizer. First version encoded raw vectors and
  failed on separated blobs (20% recall); residual encoding fixed it. Synthetic
  IVF: 99.9% recall@10 at 5.9% scanned (4.3x). Real IVF: 96.9% at 28% scanned
  (2.1x faster than flat ADC). 53 tests pass.
