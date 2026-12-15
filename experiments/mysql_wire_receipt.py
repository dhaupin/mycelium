"""Run the MySQL wire conformance cases and write a receipt.

    python -m experiments.mysql_wire_receipt
    python -m experiments.mysql_wire_receipt --json

The receipt is evidence for the protocol door, not the SQL grammar corpus.
It uses the real PyMySQL client against a temporary local database.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pymysql
from pymysql.err import MySQLError

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.sql.mysql_wire_server import MySqlServer, SERVER_VERSION

ROOT = Path(__file__).resolve().parents[1]
RECEIPT_PATH = ROOT / "labs/data/mysql_wire_receipt.json"
FORMAT = "mycelium-mysql-wire@1"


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


def _error_detail(error: MySQLError) -> dict:
    return {
        "code": error.args[0],
        "sqlstate": error.args[2] if len(error.args) > 2 else None,
    }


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

    cursor = connection.cursor()

    def version():
        cursor.execute("SELECT VERSION()")
        return [list(row) for row in cursor.fetchall()]

    def select_backticks():
        cursor.execute(
            "SELECT `id`, `title` FROM `documents` "
            "WHERE `tenant` = %s ORDER BY `price` DESC",
            ("t1",),
        )
        return {
            "columns": [column[0] for column in cursor.description],
            "rows": [list(row) for row in cursor.fetchall()],
        }

    def limit_comma():
        cursor.execute("SELECT id FROM documents ORDER BY id LIMIT 1, 2")
        return [list(row) for row in cursor.fetchall()]

    def show_tables():
        cursor.execute("SHOW TABLES")
        return [list(row) for row in cursor.fetchall()]

    def multi_statement():
        cursor.execute("SELECT 1; SELECT 2")
        first = [list(row) for row in cursor.fetchall()]
        more = cursor.nextset()
        second = [list(row) for row in cursor.fetchall()]
        return {"first": first, "more": more, "second": second}

    def writes():
        cursor.execute(
            "INSERT INTO documents (id, embedding, title) VALUES (%s, %s, %s)",
            ("d", "[0,0,0,1]", "delta"),
        )
        cursor.execute(
            "UPDATE documents SET title = %s WHERE id = %s", ("delta2", "d")
        )
        cursor.execute("SELECT id, title FROM documents WHERE id = %s", ("d",))
        selected = [list(row) for row in cursor.fetchall()]
        cursor.execute("DELETE FROM documents WHERE id = %s", ("d",))
        return selected

    def transaction():
        connection.begin()
        cursor.execute(
            "INSERT INTO documents (id, embedding, title) VALUES (%s, %s, %s)",
            ("e", "[0,0,1,0]", "epsilon"),
        )
        connection.rollback()
        cursor.execute("SELECT count(*) FROM documents WHERE id = 'e'")
        return [list(row) for row in cursor.fetchall()]

    def error_case():
        try:
            cursor.execute("SELECT missing FROM documents")
        except MySQLError as error:
            return _error_detail(error)
        raise AssertionError("expected an unknown-column error")

    def returning_rejected():
        try:
            cursor.execute(
                "INSERT INTO documents (id, embedding) VALUES ('f', '[0,0,0,1]') "
                "RETURNING id"
            )
        except MySQLError as error:
            return _error_detail(error)
        raise AssertionError("expected RETURNING to be rejected")

    record("version", version)
    record("select-backticks", select_backticks)
    record("limit-comma", limit_comma)
    record("show-tables", show_tables)
    record("multi-statement", multi_statement)
    record("writes", writes)
    record("transaction-rollback", transaction)
    record("error-unknown-column", error_case)
    record("returning-rejected", returning_rejected)
    return results


async def _run(path: Path) -> dict:
    db = _fixture(path)
    server = await MySqlServer(
        Engine(db, Catalog.from_store(db), dialect="mysql"), "127.0.0.1", 0
    ).start()
    try:
        def client():
            connection = pymysql.connect(
                host="127.0.0.1",
                port=server.port,
                user="mycelium",
                password="",
                database="mycelium",
                autocommit=True,
                client_flag=pymysql.constants.CLIENT.MULTI_STATEMENTS,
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
        "client": "pymysql",
        "client_version": pymysql.__version__,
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
    with tempfile.TemporaryDirectory(prefix="mycelium-mysql-wire-") as temp:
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
            f"mysql wire: {receipt['cases']['passed']}/{receipt['cases']['total']} passed, "
            f"{receipt['cases']['failed']} failed"
        )
    return 0 if receipt["cases"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
