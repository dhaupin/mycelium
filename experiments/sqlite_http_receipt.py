"""Exercise the SQ4/SQ5 D1-style SQLite HTTP endpoints and write a receipt.

    python -m experiments.sqlite_http_receipt
    python -m experiments.sqlite_http_receipt --json
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from mycelium import MyceliumDB
from mycelium_ext.connectors.http_api import HttpApiServer

ROOT = Path(__file__).resolve().parents[1]
RECEIPT_PATH = ROOT / "labs/data/sqlite_http_receipt.json"
FORMAT = "mycelium-sqlite-http@1"


def _call(api, path: str, body):
    request = urllib.request.Request(
        f"http://127.0.0.1:{api.port}{path}",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def _record(checks, name, status, body, predicate, detail):
    ok = predicate(status, body)
    checks.append(
        {
            "name": name,
            "http": status,
            "status": "pass" if ok else "fail",
            "detail": detail,
        }
    )
    if not ok:
        raise AssertionError(f"{name}: {body!r}")


def run() -> dict:
    started = time.perf_counter()
    checks = []
    with tempfile.TemporaryDirectory(prefix="mycelium-d1-") as directory:
        path = Path(directory) / "d1.npz"
        db = MyceliumDB.open(
            path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
        )
        db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha"})
        db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta"})
        db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma"})
        api = HttpApiServer(db)
        api.start()
        try:
            status, body = _call(
                api,
                "/query",
                {
                    "sql": "SELECT id, title FROM documents "
                    "WHERE tenant = ? ORDER BY id",
                    "params": ["t1"],
                },
            )
            _record(
                checks,
                "query-select",
                status,
                body,
                lambda http, value: http == 200
                and value["result"][0]["results"]
                == [
                    {"id": "a", "title": "alpha"},
                    {"id": "b", "title": "beta"},
                ],
                "D1 query shape and parameter binding",
            )

            status, body = _call(
                api,
                "/execute",
                {
                    "sql": "INSERT INTO documents (id, embedding, title) "
                    "VALUES (?, ?, ?)",
                    "params": ["d", "[0,0,0,1]", "delta"],
                },
            )
            _record(
                checks,
                "execute-insert",
                status,
                body,
                lambda http, value: http == 200
                and value["result"][0]["meta"]["changes"] == 1
                and value["result"][0]["meta"]["last_row_id"] == "d"
                and value["result"][0]["meta"]["changed_db"] is True,
                "D1 execute write and meta",
            )

            status, body = _call(
                api,
                "/query",
                {"sql": "SELECT title FROM documents WHERE id = 'd'"},
            )
            _record(
                checks,
                "query-readback",
                status,
                body,
                lambda http, value: http == 200
                and value["result"][0]["results"] == [{"title": "delta"}],
                "D1 query readback",
            )

            status, body = _call(
                api,
                "/query",
                {"sql": "SELECT type, name FROM sqlite_master ORDER BY name"},
            )
            _record(
                checks,
                "query-sqlite-master",
                status,
                body,
                lambda http, value: http == 200
                and value["result"][0]["results"]
                == [
                    {"type": "table", "name": "documents"},
                    {"type": "index", "name": "documents_pkey"},
                ],
                "sqlite_master through D1",
            )

            status, body = _call(
                api, "/query", {"sql": "PRAGMA table_info(documents)"}
            )
            _record(
                checks,
                "query-pragma",
                status,
                body,
                lambda http, value: http == 200
                and [row["name"] for row in value["result"][0]["results"]]
                == ["id", "embedding", "tenant", "title"],
                "PRAGMA table_info through D1",
            )

            status, body = _call(
                api,
                "/query",
                [{"sql": "SELECT 1 AS one"}, {"sql": "SELECT 2 AS two"}],
            )
            _record(
                checks,
                "batch-query",
                status,
                body,
                lambda http, value: http == 200
                and value["success"] is True
                and [page["results"] for page in value["result"]]
                == [[{"one": 1}], [{"two": 2}]],
                "D1 batch result pages",
            )

            status, body = _call(
                api,
                "/execute",
                [
                    {
                        "sql": "INSERT INTO documents (id, embedding, title) "
                        "VALUES ('e', '[0,0,0,1]', 'epsilon')"
                    },
                    {"sql": "SELECT title FROM documents WHERE id = 'e'"},
                ],
            )
            _record(
                checks,
                "batch-write-read",
                status,
                body,
                lambda http, value: http == 200
                and value["result"][0]["meta"]["changes"] == 1
                and value["result"][1]["results"] == [{"title": "epsilon"}],
                "D1 batch write then read",
            )

            status, body = _call(
                api,
                "/execute",
                [
                    {
                        "sql": "INSERT INTO documents (id, embedding, title) "
                        "VALUES ('f', '[0,0,0,1]', 'zeta')"
                    },
                    {
                        "sql": "INSERT INTO documents (id, embedding, title) "
                        "VALUES ('a', '[1,0,0,0]', 'duplicate')"
                    },
                ],
            )
            _record(
                checks,
                "batch-atomic-rollback",
                status,
                body,
                lambda http, value: http == 400
                and value["success"] is False
                and value["result"] is None,
                "D1 batch rolls back every statement on failure",
            )
            status, body = _call(
                api,
                "/query",
                {"sql": "SELECT title FROM documents WHERE id = 'f'"},
            )
            _record(
                checks,
                "batch-rollback-readback",
                status,
                body,
                lambda http, value: http == 200
                and value["result"][0]["results"] == [],
                "failed D1 batch leaves no partial row",
            )

            status, body = _call(
                api,
                "/execute",
                [
                    {
                        "sql": "CREATE INDEX batch_idx ON documents (title)"
                    },
                    {"sql": "SELECT 1"},
                ],
            )
            _record(
                checks,
                "batch-ddl-rejected",
                status,
                body,
                lambda http, value: http == 400
                and value["success"] is False
                and value["errors"][0]["code"] == "22023"
                and "DDL is not supported" in value["errors"][0]["message"],
                "D1 batches reject DDL instead of claiming atomicity",
            )

            status, body = _call(
                api, "/query", {"sql": "SELECT * FROM missing"}
            )
            _record(
                checks,
                "unknown-table",
                status,
                body,
                lambda http, value: http == 400
                and value["success"] is False
                and value["errors"][0]["code"] == "42P01",
                "D1 error shape",
            )

            for sql in (
                "CREATE TABLE parents (id TEXT PRIMARY KEY, name TEXT)",
                "CREATE TABLE children (id TEXT PRIMARY KEY, "
                "parent TEXT REFERENCES parents(id) ON DELETE CASCADE, "
                "name TEXT)",
            ):
                status, body = _call(api, "/execute", {"sql": sql})
                assert status == 200 and body["success"] is True, body
            status, body = _call(
                api, "/execute", {"sql": "PRAGMA foreign_keys = ON"}
            )
            assert status == 200 and body["success"] is True, body
            status, body = _call(
                api, "/query", {"sql": "PRAGMA foreign_keys"}
            )
            assert body["result"][0]["results"] == [{"foreign_keys": 1}], body
            status, body = _call(
                api,
                "/execute",
                {"sql": "INSERT INTO parents (id, name) VALUES ('p', 'P')"},
            )
            assert status == 200 and body["success"] is True, body

            status, body = _call(
                api,
                "/execute",
                {
                    "sql": "INSERT INTO children (id, parent, name) "
                    "VALUES ('x', 'missing', 'X')"
                },
            )
            _record(
                checks,
                "foreign-key-reject",
                status,
                body,
                lambda http, value: http == 400
                and value["success"] is False
                and value["errors"][0]["code"] == "23503",
                "D1 rejects an orphan child row",
            )

            status, body = _call(
                api,
                "/execute",
                [
                    {
                        "sql": "INSERT INTO children (id, parent, name) "
                        "VALUES ('c', 'p', 'C')"
                    },
                    {
                        "sql": "INSERT INTO children (id, parent, name) "
                        "VALUES ('y', 'missing', 'Y')"
                    },
                ],
            )
            _record(
                checks,
                "foreign-key-batch",
                status,
                body,
                lambda http, value: http == 400
                and value["success"] is False
                and value["errors"][0]["code"] == "23503",
                "D1 batch inherits connection-local FK enforcement",
            )
            status, body = _call(
                api,
                "/query",
                {"sql": "SELECT id FROM children ORDER BY id"},
            )
            _record(
                checks,
                "foreign-key-rollback",
                status,
                body,
                lambda http, value: http == 200
                and value["result"][0]["results"] == [],
                "rejected D1 FK batch leaves no partial child row",
            )

            status, body = _call(
                api,
                "/execute",
                {
                    "sql": "INSERT INTO children (id, parent, name) "
                    "VALUES ('c', 'p', 'C')"
                },
            )
            assert status == 200 and body["success"] is True, body
            status, body = _call(
                api,
                "/execute",
                {"sql": "DELETE FROM parents WHERE id = 'p'"},
            )
            assert status == 200 and body["success"] is True, body
            assert body["result"][0]["meta"]["changes"] == 1, body
            status, body = _call(
                api,
                "/query",
                {"sql": "SELECT id FROM children ORDER BY id"},
            )
            _record(
                checks,
                "foreign-key-cascade",
                status,
                body,
                lambda http, value: http == 200
                and value["result"][0]["results"] == [],
                "parent delete cascades through D1",
            )
            status, body = _call(
                api,
                "/query",
                {"sql": "PRAGMA foreign_key_check"},
            )
            _record(
                checks,
                "foreign-key-check",
                status,
                body,
                lambda http, value: http == 200
                and value["result"][0]["results"] == [],
                "PRAGMA foreign_key_check is clean after D1 cascade",
            )
        finally:
            api.stop()
            db.close()
    elapsed = time.perf_counter() - started
    return {
        "format": FORMAT,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "endpoints": {"query": "/query", "execute": "/execute"},
        "checks": checks,
        "passed": sum(1 for check in checks if check["status"] == "pass"),
        "failed": sum(1 for check in checks if check["status"] == "fail"),
        "elapsed_ms": round(elapsed * 1000.0, 3),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=RECEIPT_PATH)
    parser.add_argument("--no-write", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    receipt = run()
    if not args.no_write:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    if args.json:
        print(json.dumps(receipt, indent=2, sort_keys=True))
    else:
        print(
            f"sqlite D1 HTTP: {receipt['passed']}/{len(receipt['checks'])} passed, "
            f"{receipt['failed']} failed"
        )
    return 0 if receipt["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
