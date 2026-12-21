"""SQL and HTTP read a portable snapshot in place.

A sidecar consumer holds a MYCS3/MYCS4 artifact, not a writable store, so the
engine has to answer from `open_portable` and every write has to fail closed.
"""

import json
import subprocess
import sys
import urllib.error
import urllib.request

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.http_api import HttpApiServer
from mycelium_ext.connectors.sql.__main__ import build_engine

ROWS = 40


@pytest.fixture()
def portable(tmp_path):
    source = MyceliumDB.open(
        tmp_path / "source.npz",
        dim=4,
        compact=True,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{number:03d}" for number in range(ROWS)]
    source.put_many(
        keys,
        [[1, 0, 0, 0]] * ROWS,
        [{"n": number % 5, "s": f"g{number % 3}"} for number in range(ROWS)],
    )
    source.build_payload_index()
    target = tmp_path / "portable.myc"
    source.export_portable(target)
    source.close()
    db = MyceliumDB.open_portable(target)
    try:
        yield db, target
    finally:
        db.close()


def test_a_portable_handle_reads_codes(portable):
    db, _ = portable
    assert db.readonly
    assert db.portable
    assert db.stats()["scanned"] == "codes"


@pytest.mark.parametrize(
    "sql",
    (
        "SELECT id, n FROM documents ORDER BY n LIMIT 3",
        "SELECT id, n FROM documents ORDER BY n DESC, id DESC LIMIT 3",
        "SELECT id, n FROM documents WHERE n >= 2 ORDER BY n LIMIT 3",
        "SELECT DISTINCT s FROM documents ORDER BY s",
        "SELECT count(*) FROM documents WHERE n = 2",
    ),
)
def test_the_index_paths_answer_from_the_snapshot(portable, sql):
    db, _ = portable
    catalog = Catalog.from_store(db)
    engine = Engine(db, catalog)
    served = [tuple(row) for row in engine.execute(sql).rows]

    engine._order_index_rows = lambda *args, **kwargs: None
    engine._fast_distinct_values = lambda *args, **kwargs: None
    expected = [tuple(row) for row in engine.execute(sql).rows]

    assert served == expected


def test_a_portable_snapshot_refuses_writes(portable):
    db, _ = portable
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    with pytest.raises(SQLError) as error:
        engine.execute("INSERT INTO documents (id, n) VALUES ('new', 1)")
    assert error.value.code == "25006"


def test_the_sql_runner_opens_a_portable_path(portable):
    _, target = portable
    engine = build_engine(
        target, "documents", "id", "embedding", portable=True, readonly=True
    )
    try:
        assert engine.db.portable
        assert [tuple(row) for row in engine.execute(
            "SELECT id, n FROM documents ORDER BY n LIMIT 2"
        ).rows] == [("k000", 0), ("k005", 0)]
    finally:
        engine.db.close()


def call(api, method, path, body=None):
    request = urllib.request.Request(
        f"http://127.0.0.1:{api.port}/v1/query" if path == "query"
        else f"http://127.0.0.1:{api.port}{path}",
        data=None if body is None else json.dumps(body).encode("utf-8"),
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        response = urllib.request.urlopen(request)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())
    return response.status, json.loads(response.read())


def test_the_http_door_serves_a_portable_snapshot(portable):
    db, _ = portable
    api = HttpApiServer(db)
    api.start()
    try:
        status, health = call(api, "GET", "/health")
        assert status == 200
        assert health["portable"] is True
        assert health["readonly"] is True
        assert health["count"] == ROWS

        status, body = call(
            api,
            "POST",
            "query",
            {"sql": "SELECT id, n FROM documents WHERE n >= 3 ORDER BY n LIMIT 2"},
        )
        assert status == 200, body
        assert [tuple(row) for row in body["rows"]] == [("k003", 3), ("k008", 3)]

        status, body = call(
            api,
            "POST",
            "query",
            {"sql": "INSERT INTO documents (id, n) VALUES ('new', 1)"},
        )
        assert status == 403, body
        assert body["error"]["code"] == "42501"
    finally:
        api.stop()


def test_the_cli_refuses_incompatible_portable_options(portable):
    _, target = portable
    for extra in (["--workers", "2"], ["--warm-index"]):
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "mycelium",
                "serve-http",
                "--portable",
                *extra,
                str(target),
                "--port",
                "0",
            ],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 2, proc.stderr
        assert "--portable" in proc.stderr


def test_the_cli_serves_a_portable_snapshot(portable):
    _, target = portable
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "mycelium",
            "serve-http",
            "--portable",
            str(target),
            "--host",
            "127.0.0.1",
            "--port",
            "0",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        line = ""
        for _ in range(120):
            line = server.stderr.readline()
            if "http://" in line:
                break
            if server.poll() is not None:
                break
        port = line.split("http://")[1].split()[0].rsplit(":", 1)[1]
        health = json.loads(
            urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5).read()
        )
        assert health["portable"] is True
        assert health["readonly"] is True
        assert health["count"] == ROWS
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/query",
            data=json.dumps(
                {"sql": "SELECT id, n FROM documents ORDER BY n LIMIT 2"}
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        body = json.loads(urllib.request.urlopen(request, timeout=5).read())
        assert [tuple(row) for row in body["rows"]] == [("k000", 0), ("k005", 0)]
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
