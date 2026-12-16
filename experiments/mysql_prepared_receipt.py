"""Run MySQL prepared-statement and metadata cases and write a receipt.

    python -m experiments.mysql_prepared_receipt
    python -m experiments.mysql_prepared_receipt --json

The receipt uses MySQL Connector/Python, whose ``prepared=True`` cursor sends
``COM_STMT_PREPARE`` and ``COM_STMT_EXECUTE`` over the wire. The receipt is
evidence for the protocol door, not the SQL grammar corpus.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import mysql.connector

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.sql.mysql_wire_server import MySqlServer, SERVER_VERSION

ROOT = Path(__file__).resolve().parents[1]
RECEIPT_PATH = ROOT / "labs/data/mysql_prepared_receipt.json"
FORMAT = "mycelium-mysql-prepared@1"


def _fixture(path: Path) -> MyceliumDB:
    db = MyceliumDB.open(
        path,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10})
    db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta", "price": 20})
    db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma", "price": 30})
    return db


def _run_cases(connection) -> list[dict]:
    results = []

    def record(case_id: str, fn) -> None:
        try:
            value = fn()
        except Exception as error:  # noqa: BLE001 - receipt records the failure
            results.append(
                {
                    "id": case_id,
                    "passed": False,
                    "error": f"{type(error).__name__}: {error}",
                }
            )
            return
        results.append({"id": case_id, "passed": True, "value": value})

    prepared = connection.cursor(prepared=True)
    text = connection.cursor()

    def prepared_select():
        prepared.execute(
            "SELECT id, title, price FROM documents "
            "WHERE tenant = %s ORDER BY price DESC",
            ("t1",),
        )
        return {
            "columns": [column[0] for column in prepared.description],
            "rows": [list(row) for row in prepared.fetchall()],
        }

    def prepared_write():
        prepared.execute(
            "INSERT INTO documents (id, embedding, title, price) "
            "VALUES (%s, %s, %s, %s)",
            ("d", "[0,0,0,1]", "delta", 40),
        )
        prepared.execute(
            "UPDATE documents SET title = %s, price = %s WHERE id = %s",
            ("delta2", 41, "d"),
        )
        prepared.execute(
            "SELECT id, title, price FROM documents WHERE id = %s", ("d",)
        )
        selected = [list(row) for row in prepared.fetchall()]
        prepared.execute("DELETE FROM documents WHERE id = %s", ("d",))
        return selected

    def show_variables():
        text.execute("SHOW VARIABLES LIKE 'version%'")
        return [list(row) for row in text.fetchall()]

    def show_columns():
        text.execute("SHOW COLUMNS FROM documents")
        return [list(row) for row in text.fetchall()]

    def system_variables():
        text.execute(
            "SELECT @@version_comment, DATABASE(), USER(), "
            "COUNT(*) FROM information_schema.schemata"
        )
        return [list(row) for row in text.fetchall()]

    def information_schema_schemata():
        text.execute("SELECT * FROM information_schema.schemata")
        return {
            "columns": [column[0] for column in text.description],
            "rows": [list(row) for row in text.fetchall()],
        }

    record("prepared-select", prepared_select)
    record("prepared-write", prepared_write)
    record("show-variables", show_variables)
    record("show-columns", show_columns)
    record("system-variables", system_variables)
    record("information-schema-schemata", information_schema_schemata)
    prepared.close()
    text.close()
    return results


async def _run(path: Path) -> dict:
    db = _fixture(path)
    server = await MySqlServer(
        Engine(db, Catalog.from_store(db), dialect="mysql"), "127.0.0.1", 0
    ).start()
    try:
        def client():
            connection = mysql.connector.connect(
                host="127.0.0.1",
                port=server.port,
                user="mycelium",
                password="",
                database="mycelium",
                autocommit=True,
                use_pure=True,
                ssl_disabled=True,
            )
            try:
                return _run_cases(connection)
            finally:
                connection.close()

        results = await asyncio.to_thread(client)
    finally:
        await server.close()
        db.close()
    passed = sum(1 for result in results if result["passed"])
    return {
        "format": FORMAT,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "server_version": SERVER_VERSION,
        "client": "mysql-connector-python",
        "client_version": mysql.connector.__version__,
        "wire": "mysql",
        "dialect": "mysql",
        "cases": {
            "total": len(results),
            "passed": passed,
            "failed": len(results) - passed,
        },
        "results": results,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=RECEIPT_PATH)
    parser.add_argument("--no-write", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="mycelium-mysql-prepared-") as temp:
        receipt = asyncio.run(_run(Path(temp) / "wire.npz"))
    if not args.no_write:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    if args.json:
        print(json.dumps(receipt, indent=2, sort_keys=True))
    else:
        print(
            f"mysql prepared: {receipt['cases']['passed']}/{receipt['cases']['total']} "
            f"passed, {receipt['cases']['failed']} failed"
        )
    return 0 if receipt["cases"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
