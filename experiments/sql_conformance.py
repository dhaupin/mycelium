"""Cross-dialect SQL conformance and unsupported-feature manifests.

    python -m experiments.sql_conformance
    python -m experiments.sql_conformance --json
    python -m experiments.sql_conformance --write

The shared cases use only grammar and engine features that PostgreSQL, MySQL,
and SQLite are expected to agree on. Each case runs on the same fixture through
``experiments.sql_corpus.run_case``, so a dialect cannot quietly fork storage or
result semantics.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

from experiments.sql_corpus import run_case

ROOT = Path(__file__).resolve().parents[1]
DIALECTS = ("postgres", "mysql", "sqlite")
RECEIPT_PATH = ROOT / "labs/data/sql_conformance.json"
FORMAT = "mycelium-sql-conformance@1"

ROWS = [
    {
        "key": "a",
        "vector": [1, 0, 0, 0],
        "payload": {"tenant": "t1", "title": "alpha", "price": 10, "tag": "x"},
    },
    {
        "key": "b",
        "vector": [0, 1, 0, 0],
        "payload": {"tenant": "t1", "title": "beta", "price": 20, "tag": None},
    },
    {
        "key": "c",
        "vector": [0, 0, 1, 0],
        "payload": {"tenant": "t2", "title": "gamma", "price": 30, "tag": "y"},
    },
]

EXTRA_TABLES = [
    {
        "table": "tenants",
        "dim": 2,
        "key": "id",
        "vector": "embedding",
        "rows": [
            {
                "key": "t1",
                "vector": [1, 0],
                "payload": {"name": "Tenant One"},
            },
            {
                "key": "t2",
                "vector": [0, 1],
                "payload": {"name": "Tenant Two"},
            },
        ],
    }
]

SHARED_CASES = [
    {
        "id": "select-basic",
        "steps": [
            {
                "sql": "SELECT id, title FROM documents ORDER BY id",
                "expect": {
                    "tag": "SELECT 3",
                    "columns": ["id", "title"],
                    "rows": [["a", "alpha"], ["b", "beta"], ["c", "gamma"]],
                },
            }
        ],
    },
    {
        "id": "filter-and",
        "steps": [
            {
                "sql": "SELECT id FROM documents WHERE tenant = 't1' AND price >= 20 ORDER BY id",
                "expect": {"tag": "SELECT 1", "columns": ["id"], "rows": [["b"]]},
            }
        ],
    },
    {
        "id": "filter-in",
        "steps": [
            {
                "sql": "SELECT id FROM documents WHERE id IN ('a', 'c') ORDER BY id",
                "expect": {
                    "tag": "SELECT 2",
                    "columns": ["id"],
                    "rows": [["a"], ["c"]],
                },
            }
        ],
    },
    {
        "id": "filter-between",
        "steps": [
            {
                "sql": "SELECT id FROM documents WHERE price BETWEEN 15 AND 25 ORDER BY id",
                "expect": {"tag": "SELECT 1", "columns": ["id"], "rows": [["b"]]},
            }
        ],
    },
    {
        "id": "filter-is-null",
        "steps": [
            {
                "sql": "SELECT id FROM documents WHERE tag IS NULL ORDER BY id",
                "expect": {"tag": "SELECT 1", "columns": ["id"], "rows": [["b"]]},
            }
        ],
    },
    {
        "id": "filter-like",
        "steps": [
            {
                "sql": "SELECT id FROM documents WHERE title LIKE 'a%' ORDER BY id",
                "expect": {"tag": "SELECT 1", "columns": ["id"], "rows": [["a"]]},
            }
        ],
    },
    {
        "id": "distinct",
        "steps": [
            {
                "sql": "SELECT DISTINCT tenant FROM documents ORDER BY tenant",
                "expect": {
                    "tag": "SELECT 2",
                    "columns": ["tenant"],
                    "rows": [["t1"], ["t2"]],
                },
            }
        ],
    },
    {
        "id": "aggregate",
        "steps": [
            {
                "sql": "SELECT tenant, count(*) AS n, sum(price) AS total FROM documents GROUP BY tenant ORDER BY tenant",
                "expect": {
                    "tag": "SELECT 2",
                    "columns": ["tenant", "n", "total"],
                    "rows": [["t1", 2, 30], ["t2", 1, 30]],
                },
            }
        ],
    },
    {
        "id": "join",
        "steps": [
            {
                "sql": "SELECT d.id, t.name FROM documents d JOIN tenants t ON d.tenant = t.id ORDER BY d.id",
                "expect": {
                    "tag": "SELECT 3",
                    "columns": ["id", "name"],
                    "rows": [
                        ["a", "Tenant One"],
                        ["b", "Tenant One"],
                        ["c", "Tenant Two"],
                    ],
                },
            }
        ],
    },
    {
        "id": "cte",
        "steps": [
            {
                "sql": "WITH t AS (SELECT tenant, count(*) AS n FROM documents GROUP BY tenant) SELECT d.id, t.n FROM documents d JOIN t ON d.tenant = t.tenant ORDER BY d.id",
                "expect": {
                    "tag": "SELECT 3",
                    "columns": ["id", "n"],
                    "rows": [["a", 2], ["b", 2], ["c", 1]],
                },
            }
        ],
    },
    {
        "id": "vector-order",
        "steps": [
            {
                "sql": "SELECT id FROM documents ORDER BY embedding <-> '[1,0,0,0]' LIMIT 2",
                "expect": {
                    "tag": "SELECT 2",
                    "columns": ["id"],
                    "rows": [["a"], ["b"]],
                },
            }
        ],
    },
    {
        "id": "window",
        "steps": [
            {
                "sql": "SELECT id, row_number() OVER (PARTITION BY tenant ORDER BY price) AS rn FROM documents ORDER BY id",
                "expect": {
                    "tag": "SELECT 3",
                    "columns": ["id", "rn"],
                    "rows": [["a", 1], ["b", 2], ["c", 1]],
                },
            }
        ],
    },
    {
        "id": "case",
        "steps": [
            {
                "sql": "SELECT id, CASE WHEN price > 15 THEN 'high' ELSE 'low' END AS band FROM documents ORDER BY id",
                "expect": {
                    "tag": "SELECT 3",
                    "columns": ["id", "band"],
                    "rows": [["a", "low"], ["b", "high"], ["c", "high"]],
                },
            }
        ],
    },
    {
        "id": "count",
        "steps": [
            {
                "sql": "SELECT count(*) AS n FROM documents",
                "expect": {"tag": "SELECT 1", "columns": ["n"], "rows": [[3]]},
            }
        ],
    },
    {
        "id": "scalar-functions",
        "steps": [
            {
                "sql": (
                    "SELECT abs(-5) AS a, ceil(1.2) AS c, floor(1.8) AS f, "
                    "round(1.2345, 2) AS r, substr('abcdef', 2, 3) AS s, "
                    "trim('  x  ') AS t, replace('abcabc', 'b', 'X') AS p, "
                    "octet_length('é') AS o, concat_ws('-', 'a', NULL, 'b') AS w, "
                    "-7 % 2 AS m"
                ),
                "expect": {
                    "tag": "SELECT 1",
                    "columns": ["a", "c", "f", "r", "s", "t", "p", "o", "w", "m"],
                    "rows": [[5, 2, 1, 1.23, "bcd", "x", "aXcaXc", 2, "a-b", -1]],
                },
            }
        ],
    },
]


def shared_corpus(dialect: str) -> dict:
    return {
        "version": 1,
        "dialect": dialect,
        "dim": 4,
        "table": "documents",
        "key": "id",
        "vector": "embedding",
        "rows": ROWS,
        "extra_tables": EXTRA_TABLES,
        "cases": SHARED_CASES,
    }


def load_unsupported(dialect: str) -> dict:
    path = ROOT / "sql/corpus" / dialect / "unsupported.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1:
        raise ValueError(f"{path}: version must be 1")
    if data.get("dialect") != dialect:
        raise ValueError(f"{path}: dialect must be {dialect!r}")
    features = data.get("features")
    if not isinstance(features, list):
        raise ValueError(f"{path}: features must be a list")
    ids = set()
    for feature in features:
        feature_id = feature.get("id")
        if not isinstance(feature_id, str) or not feature_id:
            raise ValueError(f"{path}: feature ids must be non-empty strings")
        if feature_id in ids:
            raise ValueError(f"{path}: duplicate feature id: {feature_id}")
        ids.add(feature_id)
        if feature.get("status") not in {"later", "never"}:
            raise ValueError(f"{path}: feature {feature_id} needs later or never")
        if not isinstance(feature.get("reason"), str) or not feature["reason"]:
            raise ValueError(f"{path}: feature {feature_id} needs a reason")
    return data


def _explain(dialect: str) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"mycelium-sql-explain-{dialect}-") as temp:
        path = Path(temp) / "documents.npz"
        db = MyceliumDB.open(
            path,
            dim=4,
            compact=False,
            auto_flush=False,
            log=False,
            fsync=False,
        )
        try:
            for row in ROWS:
                db.put(row["key"], row["vector"], row["payload"])
            engine = Engine(db, Catalog.from_store(db), dialect=dialect)
            try:
                plans = {}
                for name, sql in (
                    (
                        "scan",
                        "EXPLAIN SELECT id FROM documents WHERE tenant = 't1' ORDER BY id",
                    ),
                    (
                        "vector",
                        "EXPLAIN SELECT id FROM documents ORDER BY embedding <-> '[1,0,0,0]' LIMIT 2",
                    ),
                ):
                    result = engine.execute(sql)
                    plans[name] = json.loads(result.rows[0][0])
                return plans
            finally:
                engine.close_transaction()
        finally:
            db.close()


def run() -> dict:
    dialects = {}
    for dialect in DIALECTS:
        corpus = shared_corpus(dialect)
        with tempfile.TemporaryDirectory(prefix=f"mycelium-sql-conformance-{dialect}-") as temp:
            workdir = Path(temp)
            results = [run_case(corpus, case, workdir) for case in SHARED_CASES]
        failures = [result for result in results if not result["ok"]]
        dialects[dialect] = {
            "cases": len(results),
            "passed": len(results) - len(failures),
            "failed": len(failures),
            "failures": failures,
            "explain": _explain(dialect),
        }
    unsupported = {}
    for dialect in DIALECTS:
        features = load_unsupported(dialect)["features"]
        unsupported[dialect] = {
            "total": len(features),
            "by_status": {
                status: sum(1 for feature in features if feature["status"] == status)
                for status in ("later", "never")
            },
        }
    return {
        "format": FORMAT,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cases": len(SHARED_CASES),
        "dialects": dialects,
        "unsupported": unsupported,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        receipt = run()
    except ValueError as error:
        print(f"error: {error}")
        return 2
    out = args.out or RECEIPT_PATH
    if args.write:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    if args.json:
        print(json.dumps(receipt, indent=2, sort_keys=True))
    else:
        for dialect in DIALECTS:
            counts = receipt["dialects"][dialect]
            print(
                f"{dialect}: {counts['passed']}/{counts['cases']} shared cases passed"
            )
            for failure in counts["failures"]:
                print(f"FAIL {dialect}/{failure['id']}: {failure['error']}")
        for dialect in DIALECTS:
            counts = receipt["unsupported"][dialect]
            print(
                f"{dialect} unsupported: {counts['total']} "
                f"({counts['by_status']['later']} later, "
                f"{counts['by_status']['never']} never)"
            )
    return 0 if all(
        receipt["dialects"][dialect]["failed"] == 0 for dialect in DIALECTS
    ) else 1


if __name__ == "__main__":
    raise SystemExit(main())
