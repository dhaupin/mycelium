"""Composite primary-key probe benchmark.

The executor reads a fully constrained primary key by storage key. This
measures the probe against the scan it replaces by forcing the probe off for
the same statement, so both columns come from one build.

Run:
    python -m experiments.sql_key_probe
    python -m experiments.sql_key_probe --rows 36000 --out labs/data/sql_key_probe_t280.json
"""

from __future__ import annotations

import argparse
import json
import os
import random
import tempfile
import time

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

REGIONS = 10


def _timed(run, repeats=3):
    best = None
    rows = 0
    for _ in range(repeats):
        started = time.perf_counter()
        result = run()
        elapsed = (time.perf_counter() - started) * 1000.0
        best = elapsed if best is None else min(best, elapsed)
        rows = len(result.rows)
    return round(best, 3), rows


def _timed_pair(run_probe, run_scan, repeats=3):
    """Time both variants alternately so neither side pays the warm-up."""
    probe = None
    scan = None
    probe_rows = 0
    scan_rows = 0
    for _ in range(repeats):
        for which, run in (("probe", run_probe), ("scan", run_scan)):
            started = time.perf_counter()
            result = run()
            elapsed = (time.perf_counter() - started) * 1000.0
            if which == "probe":
                probe = elapsed if probe is None else min(probe, elapsed)
                probe_rows = len(result.rows)
            else:
                scan = elapsed if scan is None else min(scan, elapsed)
                scan_rows = len(result.rows)
    return round(probe, 3), probe_rows, round(scan, 3), scan_rows


def _build(directory, rows, dim=2, seed=7):
    rng = random.Random(seed)
    db = MyceliumDB.open(
        os.path.join(directory, "probe.npz"),
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    engine.execute(
        "CREATE TABLE parts (sku TEXT, region TEXT, name TEXT, embedding BLOB, "
        "PRIMARY KEY (sku, region))"
    )
    table = engine.catalog.table("parts")
    keys = []
    vectors = []
    payloads = []
    for index in range(rows):
        sku = f"s{index // REGIONS:06d}"
        region = f"r{index % REGIONS}"
        keys.append(
            engine._storage_key(
                table, engine._key_from_values(table, (sku, region))
            )
        )
        vectors.append([rng.random() for _ in range(dim)])
        payloads.append({"name": f"name{index}"})
    db.put_many(keys, vectors, payloads)
    return db, engine


def _build_single(directory, rows, dim=2, seed=11):
    rng = random.Random(seed)
    db = MyceliumDB.open(
        os.path.join(directory, "single.npz"),
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:06d}" for index in range(rows)]
    db.put_many(
        keys,
        [[rng.random() for _ in range(dim)] for _ in range(rows)],
        [{"n": index} for index in range(rows)],
    )
    engine = Engine(
        db, Catalog.from_store(db, table="docs", key="id", vector="embedding")
    )
    return db, engine


def run(
    rows: int = 36_000,
    dim: int = 2,
    seed: int = 7,
    repeats: int = 3,
    single_rows: int = 12_000,
):
    directory = tempfile.mkdtemp(prefix="mycelium-sql-key-probe-")
    db, engine = _build(directory, rows, dim, seed)
    single_db, single_engine = _build_single(directory, single_rows, dim)
    try:
        skus = rows // REGIONS
        half = max(1, skus // 2)
        cases = [
            (
                "pk_eq",
                "SELECT name FROM parts WHERE sku = 's000010' AND region = 'r3'",
            ),
            (
                "pk_eq_reversed",
                "SELECT name FROM parts WHERE 'r3' = region AND 's000010' = sku",
            ),
            (
                "pk_in_trailing",
                "SELECT name FROM parts WHERE sku = 's000010' "
                "AND region IN ('r1', 'r3', 'r9')",
            ),
            (
                "pk_in_leading",
                "SELECT name FROM parts WHERE sku IN ('s000001', 's000010', "
                "'s000100') AND region = 'r3'",
            ),
            (
                "pk_in_both",
                "SELECT name FROM parts WHERE sku IN ('s000001', 's000010', "
                "'s000100') AND region IN ('r1', 'r3')",
            ),
            (
                "pk_prefix_eq",
                "SELECT name FROM parts WHERE sku = 's000500'",
            ),
            (
                "pk_prefix_in",
                "SELECT name FROM parts WHERE sku IN ('s000500', 's000700')",
            ),
            (
                "pk_prefix_extra",
                "SELECT name FROM parts WHERE sku = 's000500' "
                "AND name = 'name5003'",
            ),
            (
                "pk_partial_scan",
                f"SELECT count(*) FROM parts WHERE sku < 's{half:06d}'",
            ),
            (
                "pk_trailing_scan",
                "SELECT count(*) FROM parts WHERE region = 'r3'",
            ),
            (
                "pk_prefix_dense",
                "SELECT count(*) FROM parts WHERE sku IN ("
                + ", ".join(f"'s{index:06d}'" for index in range(skus))
                + ")",
            ),
        ]
        original = engine._primary_key_rows

        def forced_scan(*args, **kwargs):
            return None

        results = []

        def probe_run(sql):
            engine._primary_key_rows = original
            return engine.execute(sql)

        def scan_run(sql):
            engine._primary_key_rows = forced_scan
            return engine.execute(sql)

        for name, sql in cases:
            probe_ms, probe_rows, scan_ms, scan_rows = _timed_pair(
                lambda s=sql: probe_run(s), lambda s=sql: scan_run(s), repeats
            )
            engine._primary_key_rows = original
            if probe_rows != scan_rows:
                raise SystemExit(
                    f"{name}: probe returned {probe_rows} rows, scan {scan_rows}"
                )
            results.append(
                {
                    "name": name,
                    "sql": sql,
                    "rows": probe_rows,
                    "probe_ms": probe_ms,
                    "scan_ms": scan_ms,
                    "speedup": round(scan_ms / probe_ms, 2) if probe_ms else None,
                }
            )
        single_original = single_engine._primary_key_rows

        def single_forced_scan(*args, **kwargs):
            return None

        listing = ", ".join(f"'k{index:06d}'" for index in range(0, single_rows - 1_000))
        single_cases = [
            ("single_eq", "SELECT n FROM docs WHERE id = 'k000500'"),
            (
                "single_in_11k",
                f"SELECT n FROM docs WHERE id IN ({listing}) AND n = 500",
            ),
        ]
        def single_probe_run(sql):
            single_engine._primary_key_rows = single_original
            return single_engine.execute(sql)

        def single_scan_run(sql):
            single_engine._primary_key_rows = single_forced_scan
            return single_engine.execute(sql)

        for name, sql in single_cases:
            probe_ms, probe_rows, scan_ms, scan_rows = _timed_pair(
                lambda s=sql: single_probe_run(s),
                lambda s=sql: single_scan_run(s),
                repeats,
            )
            single_engine._primary_key_rows = single_original
            if probe_rows != scan_rows:
                raise SystemExit(
                    f"{name}: probe returned {probe_rows} rows, scan {scan_rows}"
                )
            results.append(
                {
                    "name": name,
                    "sql": sql[:200],
                    "rows": probe_rows,
                    "probe_ms": probe_ms,
                    "scan_ms": scan_ms,
                    "speedup": round(scan_ms / probe_ms, 2) if probe_ms else None,
                }
            )
        glob_original = engine._primary_key_rows

        def glob_forced_scan(*args, **kwargs):
            return None

        def glob_probe_run(sql):
            engine._primary_key_rows = glob_original
            return engine.execute(sql)

        def glob_scan_run(sql):
            engine._primary_key_rows = glob_forced_scan
            return engine.execute(sql)

        glob_cases = [
            (
                "glob_prefix_narrow",
                "SELECT name FROM parts WHERE sku GLOB 's000500*'",
            ),
            (
                "glob_prefix_wide",
                "SELECT count(*) FROM parts WHERE sku GLOB 's001*'",
            ),
            (
                "glob_exact",
                "SELECT name FROM parts WHERE sku GLOB 's000500'",
            ),
            (
                "glob_class_scan",
                "SELECT count(*) FROM parts WHERE sku GLOB 's000[5]00'",
            ),
            (
                "glob_cover_scan",
                "SELECT count(*) FROM parts WHERE sku GLOB 's*'",
            ),
            (
                "glob_trailing_scan",
                "SELECT count(*) FROM parts WHERE region GLOB 'r*'",
            ),
        ]
        for name, sql in glob_cases:
            probe_ms, probe_rows, scan_ms, scan_rows = _timed_pair(
                lambda s=sql: glob_probe_run(s),
                lambda s=sql: glob_scan_run(s),
                repeats,
            )
            engine._primary_key_rows = glob_original
            if probe_rows != scan_rows:
                raise SystemExit(
                    f"{name}: probe returned {probe_rows} rows, scan {scan_rows}"
                )
            results.append(
                {
                    "name": name,
                    "sql": sql,
                    "rows": probe_rows,
                    "probe_ms": probe_ms,
                    "scan_ms": scan_ms,
                    "speedup": round(scan_ms / probe_ms, 2) if probe_ms else None,
                }
            )

        like_engine = Engine(db, Catalog.from_store(db), dialect="postgres")
        like_original = like_engine._primary_key_rows

        def like_forced_scan(*args, **kwargs):
            return None

        def like_probe_run(sql):
            like_engine._primary_key_rows = like_original
            return like_engine.execute(sql)

        def like_scan_run(sql):
            like_engine._primary_key_rows = like_forced_scan
            return like_engine.execute(sql)

        like_cases = [
            (
                "like_prefix_narrow",
                "SELECT name FROM parts WHERE sku LIKE 's000500%'",
            ),
            (
                "like_prefix_wide",
                "SELECT count(*) FROM parts WHERE sku LIKE 's001%'",
            ),
            (
                "like_exact",
                "SELECT name FROM parts WHERE sku LIKE 's000500'",
            ),
            (
                "like_wildcard_scan",
                "SELECT count(*) FROM parts WHERE sku LIKE '%500%'",
            ),
            (
                "like_cover_scan",
                "SELECT count(*) FROM parts WHERE sku LIKE 's%'",
            ),
            (
                "like_trailing_scan",
                "SELECT count(*) FROM parts WHERE region LIKE 'r%'",
            ),
        ]
        for name, sql in like_cases:
            probe_ms, probe_rows, scan_ms, scan_rows = _timed_pair(
                lambda s=sql: like_probe_run(s),
                lambda s=sql: like_scan_run(s),
                repeats,
            )
            like_engine._primary_key_rows = like_original
            if probe_rows != scan_rows:
                raise SystemExit(
                    f"{name}: probe returned {probe_rows} rows, scan {scan_rows}"
                )
            results.append(
                {
                    "name": name,
                    "sql": sql,
                    "rows": probe_rows,
                    "probe_ms": probe_ms,
                    "scan_ms": scan_ms,
                    "speedup": round(scan_ms / probe_ms, 2) if probe_ms else None,
                }
            )

        single_glob_engine = Engine(
            single_db,
            Catalog.from_store(
                single_db, table="docs", key="id", vector="embedding"
            ),
            dialect="sqlite",
        )
        single_glob_original = single_glob_engine._primary_key_rows

        def single_glob_forced_scan(*args, **kwargs):
            return None

        def single_glob_probe_run(sql):
            single_glob_engine._primary_key_rows = single_glob_original
            return single_glob_engine.execute(sql)

        def single_glob_scan_run(sql):
            single_glob_engine._primary_key_rows = single_glob_forced_scan
            return single_glob_engine.execute(sql)

        single_glob_cases = [
            (
                "single_glob_prefix",
                "SELECT count(*) FROM docs WHERE id GLOB 'k0005*'",
            ),
            (
                "single_glob_exact",
                "SELECT n FROM docs WHERE id GLOB 'k000500'",
            ),
            (
                "single_glob_cover_scan",
                "SELECT count(*) FROM docs WHERE id GLOB 'k*'",
            ),
        ]
        for name, sql in single_glob_cases:
            probe_ms, probe_rows, scan_ms, scan_rows = _timed_pair(
                lambda s=sql: single_glob_probe_run(s),
                lambda s=sql: single_glob_scan_run(s),
                repeats,
            )
            single_glob_engine._primary_key_rows = single_glob_original
            if probe_rows != scan_rows:
                raise SystemExit(
                    f"{name}: probe returned {probe_rows} rows, scan {scan_rows}"
                )
            results.append(
                {
                    "name": name,
                    "sql": sql[:200],
                    "rows": probe_rows,
                    "probe_ms": probe_ms,
                    "scan_ms": scan_ms,
                    "speedup": round(scan_ms / probe_ms, 2) if probe_ms else None,
                }
            )

        single_like_engine = Engine(
            single_db,
            Catalog.from_store(
                single_db, table="docs", key="id", vector="embedding"
            ),
            dialect="postgres",
        )
        single_like_original = single_like_engine._primary_key_rows

        def single_like_forced_scan(*args, **kwargs):
            return None

        def single_like_probe_run(sql):
            single_like_engine._primary_key_rows = single_like_original
            return single_like_engine.execute(sql)

        def single_like_scan_run(sql):
            single_like_engine._primary_key_rows = single_like_forced_scan
            return single_like_engine.execute(sql)

        single_like_cases = [
            (
                "single_like_prefix",
                "SELECT count(*) FROM docs WHERE id LIKE 'k0005%'",
            ),
            (
                "single_like_exact",
                "SELECT n FROM docs WHERE id LIKE 'k000500'",
            ),
            (
                "single_like_cover_scan",
                "SELECT count(*) FROM docs WHERE id LIKE 'k%'",
            ),
        ]
        for name, sql in single_like_cases:
            probe_ms, probe_rows, scan_ms, scan_rows = _timed_pair(
                lambda s=sql: single_like_probe_run(s),
                lambda s=sql: single_like_scan_run(s),
                repeats,
            )
            single_like_engine._primary_key_rows = single_like_original
            if probe_rows != scan_rows:
                raise SystemExit(
                    f"{name}: probe returned {probe_rows} rows, scan {scan_rows}"
                )
            results.append(
                {
                    "name": name,
                    "sql": sql[:200],
                    "rows": probe_rows,
                    "probe_ms": probe_ms,
                    "scan_ms": scan_ms,
                    "speedup": round(scan_ms / probe_ms, 2) if probe_ms else None,
                }
            )
        single_range_engine = Engine(
            single_db,
            Catalog.from_store(
                single_db, table="docs", key="id", vector="embedding"
            ),
            dialect="postgres",
        )
        single_range_original = single_range_engine._primary_key_rows
        single_count_original = single_range_engine._key_range_count
        single_payload_original = single_range_engine._exact_payload_count

        def single_range_forced_scan(*args, **kwargs):
            return None

        def single_range_probe_run(sql):
            single_range_engine._primary_key_rows = single_range_original
            single_range_engine._key_range_count = single_count_original
            single_range_engine._exact_payload_count = single_payload_original
            return single_range_engine.execute(sql)

        def single_range_scan_run(sql):
            single_range_engine._primary_key_rows = single_range_forced_scan
            single_range_engine._key_range_count = single_range_forced_scan
            single_range_engine._exact_payload_count = single_range_forced_scan
            return single_range_engine.execute(sql)

        def key_at(fraction: float) -> str:
            return f"k{int(single_rows * fraction):06d}"

        eighth = key_at(11 / 12)
        low = key_at(1 / 12)
        window = key_at(5 / 12)
        window_end = f"k{int(single_rows * 5 / 12) + 100:06d}"
        single_range_cases = [
            (
                "single_range_lower",
                f"SELECT count(*) FROM docs WHERE id > '{eighth}'",
            ),
            (
                "single_range_upper",
                f"SELECT count(*) FROM docs WHERE id < '{low}'",
            ),
            (
                "single_range_between",
                f"SELECT count(*) FROM docs WHERE id BETWEEN '{window}' "
                f"AND '{window_end}'",
            ),
            (
                "single_range_page",
                f"SELECT n FROM docs WHERE id >= '{window}' "
                f"AND id < '{window_end}'",
            ),
            (
                "single_page_wide",
                f"SELECT id FROM docs WHERE id > '{key_at(1 / 100)}' "
                "ORDER BY id LIMIT 100",
            ),
            (
                "single_page_offset",
                f"SELECT id FROM docs WHERE id > '{key_at(1 / 100)}' "
                "ORDER BY id LIMIT 10 OFFSET 500",
            ),
            (
                "single_page_desc",
                f"SELECT id FROM docs WHERE id > '{key_at(1 / 100)}' "
                "ORDER BY id DESC LIMIT 10",
            ),
            (
                "single_range_quarter",
                f"SELECT count(*) FROM docs WHERE id > '{key_at(3 / 4)}'",
            ),
            (
                "single_range_half",
                f"SELECT count(*) FROM docs WHERE id > '{key_at(1 / 2)}'",
            ),
            (
                "single_range_cover_scan",
                "SELECT count(*) FROM docs WHERE id >= ''",
            ),
            (
                "single_count_payload",
                "SELECT count(*) FROM docs WHERE n > 500",
            ),
            (
                "single_count_payload_in",
                "SELECT count(*) FROM docs WHERE n IN (1, 2, 3)",
            ),
            (
                "single_count_residual",
                f"SELECT count(*) FROM docs WHERE id > '{key_at(1 / 2)}' "
                "AND n > 500",
            ),
            (
                "single_count_residual_wide",
                "SELECT count(*) FROM docs WHERE id >= '' AND n > 500",
            ),
            (
                "single_count_residual_between",
                f"SELECT count(*) FROM docs WHERE id BETWEEN '{window}' "
                f"AND '{window_end}' AND n > 500",
            ),
            (
                "single_page_residual",
                f"SELECT id FROM docs WHERE id > '{key_at(1 / 100)}' "
                "AND n > 500 ORDER BY id LIMIT 10",
            ),
            (
                "single_page_residual_offset",
                f"SELECT id FROM docs WHERE id > '{key_at(1 / 100)}' "
                "AND n > 500 ORDER BY id LIMIT 10 OFFSET 100",
            ),
            (
                "single_page_residual_desc",
                f"SELECT id FROM docs WHERE id < '{key_at(3 / 4)}' "
                "AND n > 500 ORDER BY id DESC LIMIT 10",
            ),
        ]
        for name, sql in single_range_cases:
            probe_ms, probe_rows, scan_ms, scan_rows = _timed_pair(
                lambda s=sql: single_range_probe_run(s),
                lambda s=sql: single_range_scan_run(s),
                repeats,
            )
            single_range_engine._primary_key_rows = single_range_original
            if probe_rows != scan_rows:
                raise SystemExit(
                    f"{name}: probe returned {probe_rows} rows, scan {scan_rows}"
                )
            results.append(
                {
                    "name": name,
                    "sql": sql[:200],
                    "rows": probe_rows,
                    "probe_ms": probe_ms,
                    "scan_ms": scan_ms,
                    "speedup": round(scan_ms / probe_ms, 2) if probe_ms else None,
                }
            )

        composite_range_engine = Engine(
            db, Catalog.from_store(db), dialect="postgres"
        )
        composite_range_original = composite_range_engine._primary_key_rows

        def composite_range_forced_scan(*args, **kwargs):
            return None

        def composite_range_probe_run(sql):
            composite_range_engine._primary_key_rows = composite_range_original
            return composite_range_engine.execute(sql)

        def composite_range_scan_run(sql):
            composite_range_engine._primary_key_rows = (
                composite_range_forced_scan
            )
            return composite_range_engine.execute(sql)

        composite_range_cases = [
            (
                "pk_range_scan",
                "SELECT count(*) FROM parts WHERE sku > 's03000'",
            ),
        ]
        for name, sql in composite_range_cases:
            probe_ms, probe_rows, scan_ms, scan_rows = _timed_pair(
                lambda s=sql: composite_range_probe_run(s),
                lambda s=sql: composite_range_scan_run(s),
                repeats,
            )
            composite_range_engine._primary_key_rows = (
                composite_range_original
            )
            if probe_rows != scan_rows:
                raise SystemExit(
                    f"{name}: probe returned {probe_rows} rows, scan {scan_rows}"
                )
            results.append(
                {
                    "name": name,
                    "sql": sql[:200],
                    "rows": probe_rows,
                    "probe_ms": probe_ms,
                    "scan_ms": scan_ms,
                    "speedup": round(scan_ms / probe_ms, 2) if probe_ms else None,
                }
            )

        return {
            "format": "mycelium-sql-key-probe@1",
            "dialect": "sqlite",
            "like_dialect": "postgres",
            "glob_dialect": "sqlite",
            "rows": rows,
            "regions": REGIONS,
            "single_rows": single_rows,
            "dim": dim,
            "repeats": repeats,
            "cases": results,
        }
    finally:
        db.close()
        single_db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=36_000)
    parser.add_argument("--single-rows", type=int, default=12_000)
    parser.add_argument("--dim", type=int, default=2)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    receipt = run(
        args.rows, args.dim, args.seed, args.repeats, args.single_rows
    )
    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    if args.json:
        print(text)
    else:
        print(
            f"mycelium SQL key probe: {receipt['rows']} rows, "
            f"{receipt['regions']} regions"
        )
        for item in receipt["cases"]:
            print(
                f"  {item['name']:<18} probe {item['probe_ms']:>8.2f} ms  "
                f"scan {item['scan_ms']:>8.2f} ms  x{item['speedup']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
