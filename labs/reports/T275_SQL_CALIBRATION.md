# T275-SQL-60JF7: measured search calibration on the SQL vector path

T274 wired a `SearchCalibration` into `Engine`, the wire server, `serve-http`,
and `sql.embedded`, but the only receipt in the tree was a hand-written
fixture. This task commits a measured receipt and proves the whole chain with
it.

## The receipt

`labs/data/sql_calibration_t275_60jf7.json` is the unedited output of

```bash
python -m experiments.search_perf --corpus synthetic --count 20000 --dim 64 \
  --queries 100 --index e8ivf --recall-target 0.99 \
  --out labs/data/sql_calibration_t275_60jf7.json
```

The corpus is 20,000 x 64D clustered synthetic vectors (32 clusters, noise
0.35, seed 20261214, corpus hash `97b7485d...`), built into one compact `e8ivf`
store with `nlist` 32. The harness swept 71 plans and chose fixed `nprobe` 2
with 100 candidates at recall 1.0, p50 0.318 ms, p99 0.412 ms, 2,999 QPS. Build
0.765 s, warm 0.359 s, snapshot 1.9 MB, RSS 140.3 MB, native codec unavailable
on this host.

The receipt is a `mycelium-search-perf@1` document, so `Engine(calibration=...)`
reads it with `SearchCalibration.from_receipt` and validates `index` and
`corpus.dim` against a database before use.

## What the tests prove

`tests/test_sql_calibration.py` (9 tests) runs the committed receipt and a
small 8D fixture through every surface:

- `test_committed_receipt_plans_a_sql_store` builds a 64D `e8ivf` store and runs
  `EXPLAIN ANALYZE SELECT ... ORDER BY embedding <-> $1 LIMIT 5` with a 0.99
  recall budget. The reported plan is exactly the receipt's `chosen` row:
  `nprobe` 2, 100 candidates, estimated recall 1.0, no fallback.
- `test_engine_ignores_a_receipt_for_another_dimension` loads the same receipt
  against an 8D store. The engine keeps the calibration object, `calibration_for`
  returns `None`, and the query runs on the index defaults instead of failing.
- `test_engine_applies_the_plan_and_keeps_it_across_a_fork` checks the plan on an
  engine and on `engine.fork()`, which is what a wire connection uses.
- `test_filtered_search_keeps_the_index_defaults` shows a payload-key path
  (`WHERE bucket = 'b1'`) reporting no `nprobe`, because a candidate cap cannot
  be honored once the search is restricted to keys.
- `test_wire_server_build_engine_applies_the_calibration` calls the CLI's own
  `build_engine(..., calibration=path)`.
- `test_sql_cli_accepts_the_calibration_flag` parses `--calibration` through the
  new `build_parser()`.
- `test_pgwire_serves_the_calibrated_plan` connects with `pg8000`, turns
  autocommit on, and reads the calibrated plan out of `EXPLAIN ANALYZE` over a
  real socket.
- `test_http_query_uses_the_engine_calibration` posts to `/v1/query` on a
  `HttpApiServer(db, engine=Engine(db, catalog, calibration=...))`.
- `test_embedded_connector_applies_the_calibration` opens `sql.embedded` with a
  receipt.

## The finding: a transaction is an exact scan

The first wire test failed with `index: "flat"`, `estimated_recall: 1.0`, and
`fallback: "transaction_scan"`. pg8000, like most DBAPI drivers, opens a
transaction before the first statement. A transaction reads its staged rows
through `Transaction.search_with_budget`, which is an exact overlay scan, so no
probe plan applies and the calibration is correctly bypassed.

That is the right behavior, not a bug, but it is worth stating: a client with
the default autocommit off sees exact scans until it commits, and a calibrated
plan only shows up once the connection is out of a transaction. The pgwire test
now covers both shapes: autocommit reports `nprobe` 2, and an explicit `BEGIN`
reports `fallback: "transaction_scan"` with recall 1.0. `docs/SQL.md` documents
it next to the flag.

## Changes

- `mycelium_ext/connectors/sql/__main__.py`: `build_parser()` is separate from
  `main()` so the flag surface is testable without starting a server.
- `labs/data/sql_calibration_t275_60jf7.json`: the measured receipt.
- `tests/test_sql_calibration.py`: 9 tests.
- `docs/SQL.md`: the receipt, its reproduce command, and the transaction limit.

## Limits

- The receipt describes one 20k x 64D clustered synthetic corpus. It is a
  measured example, not a claim about another corpus, another dimension, or
  another `nlist`. A real deployment must regenerate it with
  `experiments/search_perf.py` on its own data.
- Recall is reported, not enforced. `estimated_recall` comes from the receipt
  row; the executor does not recompute it against ground truth at query time.
- Adaptive plans are not selectable from the SQL surfaces; `choose()` uses fixed
  rows only.

## Reproduce

```bash
python -m experiments.search_perf --corpus synthetic --count 20000 --dim 64 \
  --queries 100 --index e8ivf --recall-target 0.99 \
  --out labs/data/sql_calibration_t275_60jf7.json
python -m pytest tests/test_sql_calibration.py -q
```
