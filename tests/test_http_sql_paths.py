"""The index-backed SQL paths answer the same rows over the HTTP API.

A consumer reaches the engine through a connector, not through `Engine.execute`,
so these cases check `/v1/query` rather than the executor alone.
"""

import json
import urllib.request

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.http_api import HttpApiServer

ROWS = 60


def build(tmp_path):
    path = tmp_path / "wire.npz"
    db = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    keys = [f"k{number:03d}" for number in range(ROWS)]
    payloads = [
        {"n": number % 5, "tenant": f"t{number % 3}", "title": f"s{number % 7}"}
        for number in range(ROWS)
    ]
    db.put_many(keys, [[1, 0, 0, 0]] * ROWS, payloads)
    db.build_payload_index()
    return db


def call(api, path, body):
    request = urllib.request.Request(
        f"http://127.0.0.1:{api.port}{path}",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        response = urllib.request.urlopen(request)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())
    return response.status, json.loads(response.read())


STATEMENTS = (
    "SELECT id, n FROM documents WHERE n >= 2 ORDER BY n LIMIT 3",
    "SELECT id, n FROM documents WHERE n > 1 AND n < 4 ORDER BY n DESC LIMIT 3",
    "SELECT id, n FROM documents ORDER BY n, id LIMIT 3",
    "SELECT id, n FROM documents ORDER BY n DESC, id DESC LIMIT 3",
    "SELECT id, n FROM documents ORDER BY n LIMIT 3",
    "SELECT DISTINCT title FROM documents ORDER BY title",
    "SELECT DISTINCT tenant FROM documents ORDER BY tenant LIMIT 2",
)


@pytest.fixture()
def wire(tmp_path):
    db = build(tmp_path)
    api = HttpApiServer(db)
    api.start()
    try:
        yield api, db
    finally:
        api.stop()
        db.close()


@pytest.mark.parametrize("sql", STATEMENTS)
def test_the_http_query_answers_the_row_path(wire, sql):
    api, db = wire
    status, body = call(api, "/v1/query", {"sql": sql})
    assert status == 200, body
    served = [tuple(row) for row in body["rows"]]

    catalog = Catalog.from_store(db)
    engine = Engine(db, catalog)
    engine._order_index_rows = lambda *args, **kwargs: None
    engine._fast_distinct_values = lambda *args, **kwargs: None
    expected = [tuple(row) for row in engine.execute(sql).rows]

    assert served == expected


def test_the_http_page_reads_only_its_rows(wire):
    api, db = wire
    reads = []
    original_refs = db._get_many_refs
    original_payloads = db._payload_refs

    def traced_refs(keys):
        reads.append(list(keys))
        return original_refs(keys)

    def traced_payloads(keys):
        reads.append(list(keys))
        return original_payloads(keys)

    db._get_many_refs = traced_refs
    db._payload_refs = traced_payloads
    try:
        status, body = call(
            api,
            "/v1/query",
            {"sql": "SELECT id, n FROM documents WHERE n >= 3 ORDER BY n LIMIT 2"},
        )
    finally:
        db._get_many_refs = original_refs
        db._payload_refs = original_payloads
    assert status == 200, body
    assert len(body["rows"]) == 2
    assert any(len(batch) == 2 for batch in reads)
