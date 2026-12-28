# T461-OPS-63WPQ: claim cleanup, owner PR rule, and full-suite receipt

Task: `T461-OPS-63WPQ`. Date: 2026-12-28.

## What changed

- Applied the owner PR rule in `AGENTS.md`: an agent merges its own PR once CI
  is green and does not wait for the owner.
- Audited the noisy engine timing rows against their paired receipt ranges.
  Overlapping rows are dropped from speedup claims in reports, `TASKS.md`, and
  the integration reports; raw samples stay in `labs/data/` as historical
  evidence. The guard test is `tests/test_engine_claim_cleanup_t461.py`, and the
  machine-readable audit is
  `labs/data/engine_claim_cleanup_t461_63wpq.json`.
- A paired CPU-time (`time.process_time`) T455 rerun did not remove the shared
  host noise (first-read candidate samples included a 63.277 ms outlier), so
  the T455 timing claims were dropped and the lazy-view structural test
  `tests/test_payload_index_ordered_t455.py` is the receipt instead of a ratio.

## Dropped claims

| claim | report | receipt ranges | reason |
| --- | --- | --- | --- |
| T455 first-read ratios (2.10x, 1.35x, 2.42x) and overlapping write rows | T455 | 8.870-20.035 vs 4.067-12.781; 3.696-11.236 vs 4.700-9.350 | ranges overlap; lazy-view test proves pending deltas stay unmaterialized |
| T453 SQL `txn_100` 2.17x, 20-txn 1.40x, combined 1.28x | T453 | 9.417-16.050 vs 3.904-9.673; 216.991-327.445 vs 132.036-270.743; 229.158-334.825 vs 150.671-298.643 | ranges overlap |
| T454 integrated T451 1.64x and 1.23x | T454 | 40,002-58,712 vs 34,352-95,691; 69,365-88,931 vs 87,849-113,667 | ranges overlap |
| T451 individual 1.22x/1.06x and integrated 1.64x/1.23x | T451 | 43,380.9-63,322.5 vs 56,371.0-66,039.0; 69,365-88,931 vs 87,849-113,667 | ranges overlap; profile/test evidence is the receipt |
| T452 stage 1.18x, batch-total/rows-s 1.36x, `txn_100` 1.14x/1.25x | T452 | 1,019-1,198 vs 716-1,194; 1,026-1,552 vs 798-1,108; 64,423-97,436 vs 90,243-125,289; 7.56-19.69 vs 7.84-15.74 | ranges overlap |
| T458 residual control 0.94x | T458 | 109.319-140.064 vs 102.262-151.859 | ranges overlap; unchanged fallback control |
| T459 wide SQL `n < 500` 2.11x | T459 | 316.277-585.288 vs 150.815-359.112 | ranges overlap |
| T460 direct `range_n` 2.72x and SQL scan/count ratios | T460 | 10.578-29.991 vs 4.628-12.166; all SQL scan/count rows overlap | edge overlap and host noise; digests only |
| integrated transaction range delete 1.17x | T458-T460 integrated | 178.635-247.560 vs 144.202-185.020 | ranges overlap |
| T461 filtered transaction scan rows | T461 | 2.4112-10.5882 vs 1.4083-6.6005 | ranges overlap; unfiltered rows remain claimed |
| T458/T459/T460 integration noise columns | T458-T460 integrated | same rows above | no speedup numbers left in the noise cells |

Dropped claim ids: `T455-first-read-prefix`, `T453-txn-sql-noise`,
`T454-integrated-t451`, `T451-timing-ranges`, `T452-timing-ranges`,
`T458-residual-control`, `T459-wide-sql`, `T460-sql-count-noise`,
`integrated-noise`, `T461-filtered-noise`.

The retained non-overlapping claims (T455 direct write, T453 direct, T454 point
read, T452 clean lanes, T458 five pushdown shapes, T459 five direct + two SQL
shapes, T460 five direct shapes, T461 two unfiltered shapes, T462 three clean
shapes, T463 four clean shapes, and the integrated equality/range wins) are
checked by the guard test.

## Audited receipts

- `labs/data/payload_index_ordered_t455_77fyf_vs_prefix.json`
- `labs/data/payload_index_ordered_t455_77fyf_vs_base.json`
- `labs/data/payload_index_ordered_t453_x9gnd.json`
- `labs/data/sql_point_read_t454_ck65x.json`
- `labs/data/sql_insert_fast_t451_s5fcq.json`
- `labs/data/sql_insert_fast_t451_s5fcq_integrated.json`
- `labs/data/txn_commit_t452_gcfv8.json`
- `labs/data/txn_commit_t452_gcfv8_integrated.json`
- `labs/data/sql_update_delete_pushdown_t458_fb6d3.json`
- `labs/data/transaction_scan_t459_3a8k7.json`
- `labs/data/filter_compile_t460_0pbfp.json`
- `labs/data/sql_engine_integrated_t458_t460.json`
- `labs/data/transaction_scan_limit_t461_4caaa.json`
- `labs/data/payload_count_t462_56d3a.json`
- `labs/data/sql_scan_limit_t463_y5d3c.json`

## New engine wins landing with this wave

- `T461-PERF-4CAAA`: unfiltered cached-order slices and bounded overlay merge;
  filtered candidate paths avoid full row-id sorts where bounded. Claimed
  non-overlapping wins: unfiltered limit 5 7.1837 -> 0.0132 ms (544.22x) and
  reverse limit 10 + vectors 8.2974 -> 0.0280 ms (296.34x). See
  `labs/reports/T461_PERF_4CAAA_TRANSACTION_SCAN_LIMIT.md`.
- `T462-PERF-56D3A`: compound equality+range/multi-field exact counts without
  key sets plus a revision-aware one-entry count cache; SQL COUNT equality
  0.1649 -> 0.0952 ms (1.73x). See
  `labs/reports/T462_PERF_56D3A_COMPOUND_COUNT.md`.
- `T463-PERF-Y5D3C`: early-stop scan for simple unpushed single-table
  `SELECT ... LIMIT/OFFSET`; residual range LIMIT 10 240.456 -> 6.429 ms
  (37.40x). See `labs/reports/T463_PERF_Y5D3C_SQL_SCAN_LIMIT.md`.

## Full test suites (0.5.1 prepared, no tag or publish)

The final tree merged `origin/staging` at `d7d9fed7` and ran the suites once.
A later docs/annotation merge at `a3e106b9` (docs trim, skip annotations, nav)
was verified with the changed test files (283 passed, 12 skipped), `npm run
build` (30/30 pages), and `tests/test_web_contract.py tests/test_colony_web.py
tests/test_engine_claim_cleanup_t461.py` (22 passed).

- Python (`PYTHONPATH="$PWD" ../.venv/bin/python -m pytest -q`): **4684 passed,
  84 skipped, 4 failed in 632.40 s**. The four failures were environment-only:
  `tests/test_forage.py::test_forage_signs_and_verifies` and two
  `tests/test_gistory_web.py` tests need the crypto extra (`cryptography` was
  absent from the venv), and
  `tests/test_web_contract.py::test_colony_view_and_local_haul_progress_ship_in_the_built_site`
  read a stale pre-merge `web/dist`. After `npm run build` (30/30 pages) and
  installing `cryptography` in the venv, the failing files reran clean:
  **16 passed**
  (`test_forage.py::test_forage_signs_and_verifies tests/test_gistory_web.py
  tests/test_web_contract.py`). No code tests failed.
- Node (`PYTHONPATH="$PWD:../.pydeps" node --test tests/*.test.mjs`): **377
  passed, 1 skipped** (WASM golden fixtures skipped because
  `MYCELIUM_WASM_DIR` is unset; the Rust/WASM job owns it).
- Sidecar (`integrations/vant/srv/mycelium-sidecar/test_mycelium_sidecar.py`):
  **36 tests OK**.
- Rust: `cargo` is not installed in this environment, so the Rust suite was
  not run.
- Release checks: `scripts/task_ids.py check` (353 rows, max T463),
  `scripts/check_release.py --tag v0.5.1`, `scripts/generate_releases.py
  --check`, `scripts/live_frame.py --check` (5 frames), `scripts/check_docs.py`
  (513 markdown files, 0 missing links, 0 drift), `npm run doctor` (52 gates,
  2 skipped, 0 fail), `npm run check` (42 gates, 12 skipped, PASS), and
  `npm run build` (30/30 pages, prestruct/SEO/HEAD/SHIPPED PASS) all passed.
  The changelog gate inside doctor read `[0.5.1]` with 24 open fragments.
- No tag or publish was performed; 0.5.1 stays prepared only.
