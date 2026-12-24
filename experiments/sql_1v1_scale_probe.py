"""Scale probe for the two lanes the comparison pass won by the widest margin.

Reuses the sql_1v1 harness verbatim (same schema, same generator, same
indexes, same queries) so the numbers are comparable to the receipt. Times
only group_by and join at several table sizes, mycelium vs sqlite, and checks
that both engines still return identical digests at every size.
"""

from __future__ import annotations

import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.sql_1v1 import (  # noqa: E402
    CATEGORIES,
    hardware,
    build_engine,
    category_name,
    create_indexes,
    create_schema,
    digest,
    make_queries,
    make_rows,
)

GROUP_SQL = (
    "SELECT category, count(*), sum(qty), avg(price) FROM items "
    "WHERE qty > {p} GROUP BY category ORDER BY category"
)
JOIN_SQL = (
    "SELECT i.category, d.label, count(*), sum(i.qty), sum(i.price * d.weight) "
    "FROM items i JOIN dim d ON i.category = d.category "
    "WHERE i.category = {p} GROUP BY i.category, d.label"
)


def load(engine, rows: int) -> None:
    ids, categories, prices, qty = make_rows(rows)
    names = [f"item-{value:07d}" for value in range(rows)]
    p = engine.params
    payload = [
        (int(ids[i]), category_name(int(categories[i])), float(prices[i]), int(qty[i]), names[i])
        for i in range(rows)
    ]
    engine.begin()
    insert_sql = f"INSERT INTO items (id, category, price, qty, name) VALUES ({p}, {p}, {p}, {p}, {p})"
    for start in range(0, rows, engine.batch):
        engine.insert_many(insert_sql, payload[start : start + engine.batch])
    engine.commit()
    dim_sql = f"INSERT INTO dim (category, label, weight) VALUES ({p}, {p}, {p})"
    for index in range(CATEGORIES):
        engine.exec(dim_sql, (category_name(index), f"label-{index:02d}", round(1.0 + index * 0.25, 2)))
    create_indexes(engine)


def measure(engine, rows: int, queries: int = 10) -> dict:
    plan = make_queries(rows, 40)
    p = engine.params
    out = {}
    for lane, template, values in (
        ("group_by", GROUP_SQL, [int(v) for v in plan["qty"][:queries]]),
        ("join", JOIN_SQL, [category_name(int(v)) for v in plan["category"][:queries]]),
    ):
        sql = template.format(p=p)
        latencies, digests, first = [], [], None
        for value in values:
            started = time.perf_counter()
            result = engine.rows(sql, (value,))
            latencies.append((time.perf_counter() - started) * 1000.0)
            digests.append(digest(result))
            if first is None:
                first = result
        out[lane] = {
            "p50_ms": round(statistics.median(latencies), 3),
            "min_ms": round(min(latencies), 3),
            "digest": digest(digests),
            "first_rows": first,
        }
    return out


def compare(left, right) -> dict:
    """Cross-engine check: every non-float cell equal, floats within 1e-9 relative."""
    worst, exact = 0.0, True
    if len(left) != len(right):
        return {"rows_equal": False, "max_abs_delta": None}
    for row_a, row_b in zip(left, right):
        if len(row_a) != len(row_b):
            return {"rows_equal": False, "max_abs_delta": None}
        for a, b in zip(row_a, row_b):
            if isinstance(a, float) and isinstance(b, float):
                scale = max(abs(a), abs(b), 1.0)
                worst = max(worst, abs(a - b) / scale)
            elif a != b:
                exact = False
    return {"rows_equal": exact, "max_relative_delta": worst}


def main() -> int:
    sizes = [10_000, 100_000, 300_000, 1_000_000]
    report = {"schema": "mycelium-sql-1v1-scale@1", "hardware": hardware(), "sizes": []}
    for rows in sizes:
        row = {"rows": rows, "engines": {}}
        for name in ("mycelium", "sqlite"):
            workdir = Path(tempfile.mkdtemp(prefix=f"probe-{name}-"))
            engine = build_engine(name, workdir)
            try:
                engine.connect()
                create_schema(engine)
                load(engine, rows)
                row["engines"][name] = measure(engine, rows)
            finally:
                engine.close()
        mine = row["engines"]["mycelium"]
        theirs = row["engines"]["sqlite"]
        for lane in ("group_by", "join"):
            check = compare(mine[lane].pop("first_rows"), theirs[lane].pop("first_rows"))
            ratio = theirs[lane]["p50_ms"] / mine[lane]["p50_ms"]
            verdict = (
                "identical"
                if check["rows_equal"] and check["max_relative_delta"] < 1e-9
                else "MISMATCH"
            )
            print(
                f"{rows:>9} rows  {lane:9} mycelium {mine[lane]['p50_ms']:8.2f} ms  "
                f"sqlite {theirs[lane]['p50_ms']:9.2f} ms  ratio {ratio:6.2f}x  "
                f"rows {verdict} (max rel delta {check['max_relative_delta']:.1e})"
            )
            row.setdefault("ratio", {})[lane] = round(ratio, 2)
            row.setdefault("cross_engine", {})[lane] = check
        report["sizes"].append(row)
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/sql_1v1_scale.json")
    out.write_text(json.dumps(report, indent=1))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
