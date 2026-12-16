import json
import urllib.error
import urllib.request

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.http_api import HttpApiServer


def make_db(tmp_path):
    path = tmp_path / "postgrest.npz"
    db = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    db.put(
        "a",
        [1, 0, 0, 0],
        {"tenant": "t1", "title": "alpha", "price": 10, "tag": "x", "active": True},
    )
    db.put(
        "b",
        [0, 1, 0, 0],
        {"tenant": "t1", "title": "beta", "price": 20, "tag": None, "active": False},
    )
    db.put(
        "c",
        [0, 0, 1, 0],
        {"tenant": "t2", "title": "gamma", "price": 30, "tag": "y", "active": True},
    )
    return db


def call(api, path):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{api.port}{path}") as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


@pytest.fixture()
def api(tmp_path):
    db = make_db(tmp_path)
    server = HttpApiServer(db)
    server.start()
    try:
        yield server
    finally:
        server.stop()
        db.close()


def test_select_order_limit_and_offset(api):
    status, body = call(
        api, "/rest/v1/documents?select=id,title&order=price.desc&limit=2"
    )
    assert status == 200
    assert body == [{"id": "c", "title": "gamma"}, {"id": "b", "title": "beta"}]

    status, body = call(api, "/rest/v1/documents?select=id&order=id&offset=1")
    assert status == 200
    assert body == [{"id": "b"}, {"id": "c"}]


def test_equality_comparison_in_and_like_filters(api):
    status, body = call(api, "/rest/v1/documents?tenant=eq.t1&select=id&order=id")
    assert status == 200
    assert body == [{"id": "a"}, {"id": "b"}]

    status, body = call(api, "/rest/v1/documents?price=gte.20&select=id&order=price")
    assert status == 200
    assert body == [{"id": "b"}, {"id": "c"}]

    status, body = call(api, "/rest/v1/documents?id=in.(a,c)&select=id&order=id")
    assert status == 200
    assert body == [{"id": "a"}, {"id": "c"}]

    status, body = call(api, "/rest/v1/documents?title=like.al%25&select=id")
    assert status == 200
    assert body == [{"id": "a"}]

    status, body = call(
        api, "/rest/v1/documents?price=gte.10&price=lte.20&select=id&order=id"
    )
    assert status == 200
    assert body == [{"id": "a"}, {"id": "b"}]


def test_not_is_and_boolean_filters(api):
    status, body = call(api, "/rest/v1/documents?tenant=not.eq.t1&select=id")
    assert status == 200
    assert body == [{"id": "c"}]

    status, body = call(api, "/rest/v1/documents?id=not.in.(a,b)&select=id")
    assert status == 200
    assert body == [{"id": "c"}]

    status, body = call(api, "/rest/v1/documents?tag=is.null&select=id")
    assert status == 200
    assert body == [{"id": "b"}]

    status, body = call(api, "/rest/v1/documents?active=is.true&select=id&order=id")
    assert status == 200
    assert body == [{"id": "a"}, {"id": "c"}]

    status, body = call(api, "/rest/v1/documents?active=is.false&select=id")
    assert status == 200
    assert body == [{"id": "b"}]


def test_default_select_returns_all_columns(api):
    status, body = call(api, "/rest/v1/documents?limit=1")
    assert status == 200
    assert len(body) == 1
    assert set(body[0]) == {
        "id",
        "embedding",
        "tenant",
        "title",
        "price",
        "tag",
        "active",
    }


def test_errors_use_postgrest_shape(api):
    status, body = call(api, "/rest/v1/missing")
    assert status == 404
    assert body["code"] == "42P01"
    assert body["details"] is None
    assert body["hint"] is None

    status, body = call(api, "/rest/v1/documents?select=missing")
    assert status == 400
    assert body["code"] == "PGRST100"
    assert "unknown column" in body["message"]

    status, body = call(api, "/rest/v1/documents?price=wat.10")
    assert status == 400
    assert "unsupported filter operator" in body["message"]

    status, body = call(api, "/rest/v1/documents?limit=1001")
    assert status == 400
    assert "at most 1000" in body["message"]

    status, body = call(api, "/rest/v1/documents?order=price.sideways")
    assert status == 400
    assert "invalid order" in body["message"]


def test_mysql_dialect_uses_backticks_and_question_marks(tmp_path):
    db = make_db(tmp_path)
    engine = Engine(db, Catalog.from_store(db), dialect="mysql")
    api = HttpApiServer(db, engine=engine)
    api.start()
    try:
        status, body = call(
            api, "/rest/v1/documents?tenant=eq.t1&select=id&order=id&limit=1"
        )
        assert status == 200
        assert body == [{"id": "a"}]
    finally:
        api.stop()
        db.close()
