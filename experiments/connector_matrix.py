"""Write the connector x adapter compatibility matrix.

    python -m experiments.connector_matrix
    python -m experiments.connector_matrix --check

The matrix is a registry receipt, not a network probe. Each supported pair
points at the tests or receipts that exercise it.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from mycelium_ext.adapters import ADAPTERS
from mycelium_ext.connectors import CONNECTORS, connector_matrix

SCHEMA_VERSION = 1
OUT = Path(__file__).resolve().parents[1] / "labs" / "data" / "connector_matrix.json"

EVIDENCE = {
    ("sql.pgwire", "sql.postgres"): [
        "python -m pytest -q tests/test_sql_pgwire.py",
        "python -m pytest -q tests/test_pgwire_pg8000.py",
    ],
    ("sql.mysql_wire", "sql.mysql"): [
        "python -m pytest -q tests/test_mysql_wire.py",
        "python -m pytest -q tests/test_mysql_connector.py",
        "python -m pytest -q tests/test_mysql_pymysql.py",
    ],
    ("sql.d1_http", "sql.sqlite"): [
        "python -m pytest -q tests/test_sqlite_http.py",
        "python -m experiments.sqlite_http_receipt",
    ],
    ("sql.embedded", "sql.sqlite"): [
        "python -m pytest -q tests/test_sql_embedded.py",
    ],
    ("http.api", "sql.postgres"): [
        "python -m pytest -q tests/test_http_api.py",
    ],
    ("http.api", "sql.mysql"): [
        "python -m pytest -q tests/test_http_api.py",
    ],
    ("http.api", "sql.sqlite"): [
        "python -m pytest -q tests/test_http_api.py tests/test_sqlite_http.py",
    ],
}


def build() -> dict:
    pairs = connector_matrix()
    for pair in pairs:
        pair["evidence"] = (
            EVIDENCE.get((pair["connector"], pair["adapter"]), [])
            if pair["status"] == "supported"
            else []
        )
    return {
        "schema": SCHEMA_VERSION,
        "connectors": [
            connector.spec.describe()
            for connector in sorted(CONNECTORS.values(), key=lambda item: item.id)
        ],
        "adapters": [
            adapter.describe()
            for adapter in sorted(ADAPTERS.values(), key=lambda item: item.id)
        ],
        "pairs": pairs,
        "counts": {
            "connectors": len(CONNECTORS),
            "adapters": len(ADAPTERS),
            "supported": sum(1 for pair in pairs if pair["status"] == "supported"),
            "not_supported": sum(
                1 for pair in pairs if pair["status"] == "not-supported"
            ),
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    payload = build()
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.check:
        if not OUT.exists() or OUT.read_text() != text:
            print(f"{OUT} is stale; run python -m experiments.connector_matrix")
            return 1
        print(f"{OUT} is current")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text)
    print(
        f"wrote {OUT}: {payload['counts']['supported']} supported, "
        f"{payload['counts']['not_supported']} not supported"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
