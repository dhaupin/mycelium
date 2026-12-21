"""The SQL door and the /srv filter language agree on the shared fixture.

`srv/rust/tests/fixtures/corpus.mycs3` is the committed artifact the Rust
sidecar and the Python reader both assert (T318-SYN-R7HTM). This module pins the
same bytes to the SQL surface: a `WHERE` clause and the JSON filter language the
`/srv` `search` call takes must select the same keys.
"""

import json
import os
import urllib.request

import pytest

from mycelium import open_collection
from mycelium.filters import compile_where
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.http_api import HttpApiServer

FIXTURE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "srv",
    "rust",
    "tests",
    "fixtures",
    "corpus.mycs3",
)

# (SQL predicate, the equivalent JSON filter the /srv search takes)
FILTERS = (
    ("i = 3", {"i": 3}),
    ("i <> 3", {"i": {"$ne": 3}}),
    ("i > 4", {"i": {"$gt": 4}}),
    ("i >= 5", {"i": {"$gte": 5}}),
    ("i < 2", {"i": {"$lt": 2}}),
    ("i <= 1", {"i": {"$lte": 1}}),
    ("i IN (1, 6)", {"i": {"$in": [1, 6]}}),
    ("i > 4 AND i < 7", {"$and": [{"i": {"$gt": 4}}, {"i": {"$lt": 7}}]}),
    ("i = 1 OR i = 6", {"$or": [{"i": 1}, {"i": 6}]}),
)


@pytest.fixture()
def fixture():
    db = open_collection(FIXTURE)
    try:
        yield db
    finally:
        db.close()


def expected_keys(db, where):
    matches = compile_where(where)
    return [
        key
        for key in db.keys()
        if matches(db.get(key)[1])
    ]


def test_the_fixture_is_the_committed_artifact(fixture):
    with open(os.path.join(os.path.dirname(FIXTURE), "expected.json")) as handle:
        expected = json.load(handle)
    assert len(fixture) == expected["count"]
    assert fixture.dim == expected["dim"]
    assert fixture.portable


@pytest.mark.parametrize("predicate, where", FILTERS)
def test_sql_and_the_srv_filter_select_the_same_keys(fixture, predicate, where):
    engine = Engine(fixture, Catalog.from_store(fixture))
    rows = engine.execute(f"SELECT id FROM documents WHERE {predicate} ORDER BY id").rows
    assert [row[0] for row in rows] == expected_keys(fixture, where)


def test_the_index_paths_answer_on_the_shared_bytes(fixture):
    engine = Engine(fixture, Catalog.from_store(fixture))
    assert [tuple(row) for row in engine.execute(
        "SELECT id, i FROM documents ORDER BY i"
    ).rows] == [(f"v{number}", number) for number in range(8)]
    assert [row[0] for row in engine.execute(
        "SELECT DISTINCT i FROM documents ORDER BY i"
    ).rows] == list(range(8))
    assert [tuple(row) for row in engine.execute(
        "SELECT id, i FROM documents WHERE i >= 5 ORDER BY i LIMIT 2"
    ).rows] == [("v5", 5), ("v6", 6)]
    assert [tuple(row) for row in engine.execute(
        "SELECT id, i FROM documents ORDER BY i DESC, id DESC LIMIT 2"
    ).rows] == [("v7", 7), ("v6", 6)]


def test_the_http_door_answers_the_same_keys(fixture):
    api = HttpApiServer(fixture)
    api.start()
    try:
        body = json.dumps(
            {"sql": "SELECT id FROM documents WHERE i > 4 AND i < 7 ORDER BY id"}
        ).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{api.port}/v1/query",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        served = json.loads(urllib.request.urlopen(request, timeout=5).read())
    finally:
        api.stop()
    assert [row[0] for row in served["rows"]] == expected_keys(
        fixture, {"$and": [{"i": {"$gt": 4}}, {"i": {"$lt": 7}}]}
    )
