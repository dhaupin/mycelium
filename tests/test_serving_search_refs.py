"""Serving doors read search payloads without cloning at public boundaries."""

import importlib.util
import json
import sys
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.http_api import HttpApiServer


def _open_db(tmp_path, name="serving.npz", count=40):
    db = MyceliumDB.open(
        tmp_path / name,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:03d}" for index in range(count)]
    vectors = [
        [
            float(index % 5),
            float((index // 5) % 3),
            float((index % 7) - 3) / 4.0,
            float(((index * 3) % 11) - 5) / 5.0,
        ]
        for index in range(count)
    ]
    payloads = [
        {
            "n": index,
            "bucket": f"b{index % 5}",
            "text": f"doc-{index}",
            "meta": {"tags": [f"t{index}"]},
            "values": [index, index + 1],
        }
        for index in range(count)
    ]
    db.put_many(keys, vectors, payloads)
    db.flush()
    return db, keys, vectors, payloads


def _stored_payload(db, key):
    return db.store._payloads[db.store._key_to_id[key]]


def _matches(matches):
    return [
        (match.key, float(match.distance), match.payload)
        for match in matches
    ]


def _http_call(api, method, path, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{api.port}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        response = urllib.request.urlopen(request)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())
    return response.status, json.loads(response.read())


def _refuse(*args, **kwargs):
    raise AssertionError("serving door used a public copy boundary")


def test_internal_batch_refs_match_public_outputs_and_ownership(tmp_path):
    db, keys, _, _ = _open_db(tmp_path)
    try:
        queries = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]]
        cases = [
            {},
            {"where": {"bucket": "b1"}},
            {
                "where": {
                    "$or": [
                        {"bucket": "b2"},
                        {"n": {"$gte": 35}},
                    ]
                }
            },
        ]
        for kwargs in cases:
            public = db.search_batch(queries, k=4, **kwargs)
            internal = db._search_batch_refs(queries, k=4, **kwargs)
            assert [
                _matches(rows) for rows in internal
            ] == [
                _matches(rows) for rows in public
            ]
            for rows in internal:
                for match in rows:
                    assert match.payload is _stored_payload(db, match.key)
            for rows in public:
                for match in rows:
                    assert match.payload is not _stored_payload(db, match.key)
            public[0][0].payload["meta"]["tags"].append("changed")
            public[0][0].payload["values"].append(999)
            key = public[0][0].key
            number = int(key[1:])
            assert _stored_payload(db, key)["meta"] == {"tags": [f"t{number}"]}
            assert _stored_payload(db, key)["values"] == [number, number + 1]
            # The filtered cases must not mutate the index either.
            assert all(
                match.payload["bucket"] == "b1"
                for rows in internal
                for match in rows
                if kwargs.get("where") == {"bucket": "b1"}
            )

        public_full = db.store.nearest_batch(queries, k=4)
        internal_full = db.store._nearest_batch_refs(queries, k=4)
        assert [_matches(rows) for rows in internal_full] == [
            _matches(rows) for rows in public_full
        ]
        assert all(
            match.payload is _stored_payload(db, match.key)
            for rows in internal_full
            for match in rows
        )

        key_subset = [keys[3], keys[1], keys[1], keys[9], "missing"]
        public_keys = db.store.nearest_batch_keys(queries, 4, key_subset)
        internal_keys = db.store._nearest_batch_keys_refs(
            queries, 4, key_subset
        )
        assert [_matches(rows) for rows in internal_keys] == [
            _matches(rows) for rows in public_keys
        ]
        unique_keys = [keys[3], keys[1], keys[9]]
        assert [
            _matches(rows)
            for rows in db.store._nearest_batch_keys_refs(
                queries, 4, unique_keys, unique_keys=True
            )
        ] == [
            _matches(rows)
            for rows in db.store.nearest_batch_keys(queries, 4, unique_keys)
        ]
        assert all(
            match.key in {keys[1], keys[3], keys[9]}
            for rows in public_keys
            for match in rows
        )
        assert all(
            match.payload is _stored_payload(db, match.key)
            for rows in internal_keys
            for match in rows
        )
        public_keys[0][0].payload["meta"]["tags"].append("changed")
        assert _stored_payload(db, public_keys[0][0].key)["meta"] == {
            "tags": [f"t{int(public_keys[0][0].key[1:])}"]
        }
    finally:
        db.close()


def test_http_search_and_batch_use_internal_refs(tmp_path, monkeypatch):
    db, _, _, _ = _open_db(tmp_path)
    api = HttpApiServer(db)
    api.start()
    try:
        query = [1.0, 0.0, 0.0, 0.0]
        baseline_status, baseline = _http_call(
            api,
            "POST",
            "/v1/collections/documents/search",
            {
                "vector": query,
                "k": 3,
                "where": {"bucket": "b1"},
                "budget": {"max_candidates": 20},
            },
        )
        assert baseline_status == 200
        batch_status, baseline_batch = _http_call(
            api,
            "POST",
            "/v1/collections/documents/search-batch",
            {
                "vectors": [query, [0.0, 1.0, 0.0, 0.0]],
                "k": 3,
                "where": {"bucket": "b1"},
            },
        )
        assert batch_status == 200

        monkeypatch.setattr(db, "search_with_budget", _refuse)
        monkeypatch.setattr(db, "search_batch", _refuse)
        monkeypatch.setattr(db.store, "nearest", _refuse)
        monkeypatch.setattr(db.store, "nearest_batch", _refuse)
        monkeypatch.setattr(db.store, "nearest_batch_keys", _refuse)

        status, after = _http_call(
            api,
            "POST",
            "/v1/collections/documents/search",
            {
                "vector": query,
                "k": 3,
                "where": {"bucket": "b1"},
                "budget": {"max_candidates": 20},
            },
        )
        assert status == 200
        assert after["matches"] == baseline["matches"]
        for key in (
            "lane",
            "index",
            "source",
            "candidates",
            "nprobe",
            "shards",
            "bytes_read",
            "bytes_estimated",
            "recall_target",
            "estimated_recall",
            "recall_target_met",
            "budget_met",
            "fallback",
        ):
            assert after["explain"][key] == baseline["explain"][key]

        status, after_batch = _http_call(
            api,
            "POST",
            "/v1/collections/documents/search-batch",
            {
                "vectors": [query, [0.0, 1.0, 0.0, 0.0]],
                "k": 3,
                "where": {"bucket": "b1"},
            },
        )
        assert status == 200
        assert after_batch == baseline_batch
        assert all(
            row["payload"]["meta"]["tags"]
            for hits in after_batch["results"]
            for row in hits
        )
    finally:
        api.stop()
        db.close()


def test_http_scoped_search_uses_internal_scan_and_refs(tmp_path, monkeypatch):
    db, _, _, _ = _open_db(tmp_path)
    catalog = Catalog.from_store(db)
    documents = catalog.tables["documents"]
    catalog.add(replace(documents, name="other", prefix="other\x1f"))
    api = HttpApiServer(db, engine=Engine(db, catalog))
    api.start()
    try:
        query = [1.0, 0.0, 0.0, 0.0]
        search_body = {
            "vector": query,
            "k": 3,
            "where": {"bucket": "b1"},
            "budget": {"max_candidates": 20},
        }
        batch_body = {
            "vectors": [query, [0.0, 1.0, 0.0, 0.0]],
            "k": 3,
            "where": {"bucket": "b1"},
        }
        status, baseline = _http_call(
            api, "POST", "/v1/collections/documents/search", search_body
        )
        assert status == 200
        status, baseline_batch = _http_call(
            api, "POST", "/v1/collections/documents/search-batch", batch_body
        )
        assert status == 200

        monkeypatch.setattr(db, "scan", _refuse)
        monkeypatch.setattr(db, "search_with_budget", _refuse)
        monkeypatch.setattr(db, "search_batch", _refuse)
        monkeypatch.setattr(db.store, "nearest", _refuse)
        monkeypatch.setattr(db.store, "nearest_batch", _refuse)
        monkeypatch.setattr(db.store, "nearest_batch_keys", _refuse)

        status, after = _http_call(
            api, "POST", "/v1/collections/documents/search", search_body
        )
        assert status == 200
        assert after["matches"] == baseline["matches"]
        status, after_batch = _http_call(
            api, "POST", "/v1/collections/documents/search-batch", batch_body
        )
        assert status == 200
        assert after_batch == baseline_batch
    finally:
        api.stop()
        db.close()


def _load_sidecar_backend():
    path = (
        Path(__file__).resolve().parents[1]
        / "integrations"
        / "vant"
        / "srv"
        / "mycelium-sidecar"
        / "backends.py"
    )
    name = "_mycelium_serving_sidecar_backends"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_sidecar_search_paths_use_internal_refs(tmp_path, monkeypatch):
    module = _load_sidecar_backend()
    backend = module.MyceliumBackend(tmp_path / "sidecar.npz", dim=4, compact=False)
    try:
        items = [
            {
                "id": f"doc-{index:02d}",
                "vector": [float(index % 5), float((index // 5) % 3), 0.25, -0.5],
                "text": "match" if index % 4 == 0 else "other",
                "metadata": {"bucket": f"b{index % 3}"},
            }
            for index in range(24)
        ]
        backend.index(items)
        query = [1.0, 0.0, 0.25, -0.5]
        queries = [query, [0.0, 1.0, 0.25, -0.5]]
        expected = backend.search(
            query, top_k=4, where={"text": "match"}, explain=True
        )
        expected_batch = backend.search_batch(
            queries, top_k=4, where={"text": "match"}, explain=True
        )
        expected_unfiltered = backend.search(query, top_k=4)
        expected_unfiltered_batch = backend.search_batch(queries, top_k=4)

        store = backend.store
        monkeypatch.setattr(store, "nearest", _refuse)
        monkeypatch.setattr(store, "nearest_batch", _refuse)
        monkeypatch.setattr(store, "nearest_batch_keys", _refuse)
        monkeypatch.setattr(store, "payload_for_key", _refuse)

        assert (
            backend.search(query, top_k=4, where={"text": "match"}, explain=True)
            == expected
        )
        assert (
            backend.search_batch(
                queries, top_k=4, where={"text": "match"}, explain=True
            )
            == expected_batch
        )
        assert backend.search(query, top_k=4) == expected_unfiltered
        assert (
            backend.search_batch(queries, top_k=4)
            == expected_unfiltered_batch
        )
    finally:
        backend.close()
