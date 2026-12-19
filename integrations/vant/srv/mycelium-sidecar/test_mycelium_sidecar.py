"""Tests for the Mycelium sidecar.

Run from this directory: python3 test_mycelium_sidecar.py
"""

from __future__ import annotations

import concurrent.futures
import http.client
import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE.parents[3]))

from backends import MyceliumBackend
from server import ADMIN_ROUTES, READ_ROUTES, WRITE_ROUTES, make_server
from mycelium import DatabaseLockedError, MyceliumDB
from mycelium.store.wal import read_records


def _request(url, method="GET", body=None, token=None, timeout=5):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("X-Mycelium-Token", token)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, json.loads(response.read())


def _request_status(url, method="GET", body=None, token=None, timeout=5):
    """Like ``_request`` but returns 4xx/5xx bodies instead of raising."""
    try:
        return _request(url, method=method, body=body, token=token, timeout=timeout)
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


class _Server:
    def __init__(self, backend, token=None, **kwargs):
        self.backend = backend
        self.server = make_server(
            backend, "127.0.0.1", 0, token=token, **kwargs
        )
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class SidecarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.path = Path(cls.temporary.name) / "index.npz"
        cls.backend = MyceliumBackend(cls.path, dim=8, compact=True)
        cls.server = make_server(cls.backend, "127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True
        )
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.backend.close()
        cls.temporary.cleanup()

    def _reset(self):
        _request(self.base + "/reset", "POST", {})

    def _index_three(self):
        items = [
            {"id": "a", "vector": [1, 0, 0, 0, 0, 0, 0, 0], "text": "alpha"},
            {"id": "b", "vector": [0, 1, 0, 0, 0, 0, 0, 0], "text": "beta"},
            {"id": "c", "vector": [0, 0, 1, 0, 0, 0, 0, 0], "text": "gamma"},
        ]
        return _request(self.base + "/index", "POST", {"items": items})

    def test_health(self):
        status, body = _request(self.base + "/health")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["service"], "mycelium")
        self.assertEqual(body["contract"], 2)
        self.assertEqual(body["dim"], 8)
        self.assertEqual(body["store"], "open")
        self.assertTrue(body["locked"])
        self.assertFalse(body["readonly"])
        self.assertIn("snapshot_sha256", body)
        self.assertIn("wal_bytes", body)

    def test_health_and_search_refuse_a_deleted_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "damaged.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            server = _Server(backend)
            try:
                self.assertEqual(
                    _request(
                        server.base + "/index",
                        "POST",
                        {
                            "items": [
                                {
                                    "id": "a",
                                    "vector": [1] + [0] * 7,
                                    "text": "alpha",
                                }
                            ]
                        },
                    )[0],
                    200,
                )
                _request(server.base + "/flush", "POST", {})
                path.unlink()

                status, body = _request_status(server.base + "/health")
                self.assertEqual(status, 503)
                self.assertEqual(body["store"], "damaged")
                self.assertEqual(body["code"], "MYCELIUM_STORE_DAMAGED")

                status, body = _request_status(
                    server.base + "/search",
                    "POST",
                    {"vector": [1] + [0] * 7},
                )
                self.assertEqual(status, 503)
                self.assertEqual(body["code"], "MYCELIUM_STORE_DAMAGED")

                status, body = _request_status(
                    server.base + "/verify", "POST", {}
                )
                self.assertEqual(status, 200)
                self.assertFalse(body["ok"])
                self.assertEqual(body["code"], "MYCELIUM_STORE_DAMAGED")
            finally:
                server.stop()
                backend.close()

    def test_verify_reports_a_bit_flipped_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "bitflip.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            server = _Server(backend)
            try:
                _request(
                    server.base + "/index",
                    "POST",
                    {
                        "items": [
                            {
                                "id": "a",
                                "vector": [1] + [0] * 7,
                                "text": "alpha",
                            }
                        ]
                    },
                )
                _request(server.base + "/flush", "POST", {})
                data = bytearray(path.read_bytes())
                data[len(data) // 2] ^= 0xFF
                path.write_bytes(data)

                status, body = _request_status(
                    server.base + "/verify", "POST", {}
                )
                self.assertEqual(status, 200)
                self.assertFalse(body["ok"])
                self.assertIn(
                    body["code"],
                    {
                        "MYCELIUM_SNAPSHOT_CORRUPT",
                        "MYCELIUM_SNAPSHOT_MISMATCH",
                    },
                )
            finally:
                server.stop()
                backend.close()

    def test_backup_copies_a_consistent_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "backup-source.npz"
            target = Path(temporary) / "copy.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            server = _Server(backend)
            try:
                _request(
                    server.base + "/index",
                    "POST",
                    {
                        "items": [
                            {
                                "id": "a",
                                "vector": [1] + [0] * 7,
                                "text": "alpha",
                            }
                        ]
                    },
                )
                status, body = _request(
                    server.base + "/backup",
                    "POST",
                    {"path": str(target)},
                )
                self.assertEqual(status, 200)
                self.assertTrue(body["ok"])
                self.assertEqual(body["count"], 1)
                self.assertTrue(target.is_file())
                with MyceliumDB.open(target, readonly=True) as copied:
                    self.assertEqual(copied.keys(), ["a"])
            finally:
                server.stop()
                backend.close()

    def test_get_get_many_scan_and_count(self):
        self._reset()
        self._index_three()

        status, body = _request(
            self.base + "/get", "POST", {"id": "a"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["found"])
        self.assertEqual(body["key"], "a")
        self.assertEqual(body["payload"]["text"], "alpha")
        self.assertEqual(body["vector"], [1, 0, 0, 0, 0, 0, 0, 0])

        status, body = _request(
            self.base + "/get", "POST", {"id": "missing"}
        )
        self.assertEqual(status, 200)
        self.assertFalse(body["found"])
        self.assertIsNone(body["payload"])

        status, body = _request(
            self.base + "/get-many",
            "POST",
            {"ids": ["c", "missing", "a", "c"]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            [item["key"] for item in body["items"]],
            ["c", "missing", "a", "c"],
        )
        self.assertEqual(
            [item["found"] for item in body["items"]],
            [True, False, True, True],
        )

        status, body = _request(
            self.base + "/scan", "POST", {"limit": 2}
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["key"] for item in body["items"]], ["a", "b"])
        self.assertEqual(body["next_after"], "b")
        self.assertTrue(body["has_more"])

        status, body = _request(
            self.base + "/scan", "POST", {"after": "b"}
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["key"] for item in body["items"]], ["c"])
        self.assertFalse(body["has_more"])

        status, body = _request(
            self.base + "/scan",
            "POST",
            {"where": {"text": "beta"}, "include_vectors": True},
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["key"] for item in body["items"]], ["b"])
        self.assertEqual(body["items"][0]["vector"][1], 1)

        status, body = _request(self.base + "/count", "POST", {})
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 3)

        status, body = _request(
            self.base + "/count", "POST", {"prefix": "a"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 1)

        status, body = _request(
            self.base + "/count", "POST", {"where": {"text": "alpha"}}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 1)

    def test_collections_keep_their_own_width(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "collections.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            server = _Server(backend)
            try:
                status, body = _request(
                    server.base + "/index",
                    "POST",
                    {
                        "collection": "wide",
                        "items": [
                            {
                                "id": "wide-1",
                                "vector": [1.0] * 16,
                                "text": "wide",
                            }
                        ],
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["dim"], 16)

                status, body = _request(
                    server.base + "/put",
                    "POST",
                    {
                        "collection": "tiny",
                        "id": "tiny-1",
                        "vector": [1.0] * 4,
                        "text": "tiny",
                    },
                )
                self.assertEqual(status, 200)

                status, body = _request(
                    server.base + "/search",
                    "POST",
                    {
                        "collection": "wide",
                        "vector": [1.0] * 16,
                        "top_k": 5,
                    },
                )
                self.assertEqual(
                    [hit["id"] for hit in body["results"]], ["wide-1"]
                )

                status, body = _request(
                    server.base + "/search",
                    "POST",
                    {
                        "collection": "tiny",
                        "vector": [1.0] * 4,
                        "top_k": 5,
                    },
                )
                self.assertEqual(
                    [hit["id"] for hit in body["results"]], ["tiny-1"]
                )

                status, body = _request_status(
                    server.base + "/put",
                    "POST",
                    {
                        "collection": "wide",
                        "id": "bad",
                        "vector": [1.0] * 4,
                    },
                )
                self.assertEqual(status, 400)
                self.assertEqual(body["code"], "vector_invalid")

                status, body = _request(server.base + "/health")
                collections = {
                    item["name"]: item for item in body["collections"]
                }
                self.assertEqual(collections["wide"]["dim"], 16)
                self.assertEqual(collections["tiny"]["dim"], 4)
                self.assertEqual(collections["wide"]["count"], 1)

                status, body = _request(
                    server.base + "/flush", "POST", {}
                )
                self.assertEqual(status, 200)

                target = Path(temporary) / "all.zip"
                status, body = _request(
                    server.base + "/backup", "POST", {"path": str(target)}
                )
                self.assertEqual(status, 200)
                with zipfile.ZipFile(target) as archive:
                    names = archive.namelist()
                self.assertIn("collections.npz", names)
                self.assertIn("collections.wide.npz", names)
                self.assertIn("collections.tiny.npz", names)

                status, body = _request(
                    server.base + "/verify", "POST", {}
                )
                self.assertEqual(status, 200)
                self.assertTrue(body["ok"])
                self.assertEqual(
                    {item["name"] for item in body["collections"]},
                    {"default", "wide", "tiny"},
                )
            finally:
                server.stop()
                backend.close()

            reopened = MyceliumBackend(path, dim=8, compact=True)
            try:
                names = {item["name"] for item in reopened.stats()["collections"]}
                self.assertEqual(names, {"default", "wide", "tiny"})
            finally:
                reopened.close()

    def test_write_surface_and_compare_and_set(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "writes.npz"
            backend = MyceliumBackend(path, dim=8, compact=False)
            server = _Server(backend)
            vector = [1, 0, 0, 0, 0, 0, 0, 0]
            try:
                status, body = _request(
                    server.base + "/put",
                    "POST",
                    {"id": "a", "vector": vector, "text": "alpha"},
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["count"], 1)

                status, body = _request(
                    server.base + "/write-batch",
                    "POST",
                    {
                        "ops": [
                            {
                                "op": "put",
                                "id": "b",
                                "vector": vector,
                                "text": "beta",
                            },
                            {"op": "delete", "id": "a"},
                        ]
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["written"], 1)
                self.assertEqual(body["deleted"], 1)
                self.assertEqual(body["count"], 1)

                batch_frames = [
                    record
                    for record in read_records(backend.store.log_path)
                    if record.get("op") == "batch"
                ]
                self.assertEqual(len(batch_frames), 1)

                status, body = _request(
                    server.base + "/compare-and-set",
                    "POST",
                    {
                        "id": "b",
                        "vector": vector,
                        "text": "base",
                        "expected": {"text": "beta", "metadata": {}},
                    },
                )
                self.assertEqual(status, 200)
                self.assertTrue(body["applied"])
                self.assertEqual(body["current"]["text"], "base")

                def cas(text):
                    return _request(
                        server.base + "/compare-and-set",
                        "POST",
                        {
                            "id": "b",
                            "vector": vector,
                            "text": text,
                            "expected": {"text": "base", "metadata": {}},
                        },
                    )

                with concurrent.futures.ThreadPoolExecutor(
                    max_workers=2
                ) as pool:
                    results = list(pool.map(cas, ["one", "two"]))
                self.assertEqual(
                    sum(1 for status, body in results if body["applied"]), 1
                )

                status, body = _request(
                    server.base + "/compare-and-set",
                    "POST",
                    {
                        "id": "new",
                        "vector": vector,
                        "text": "new",
                        "expected": "<absent>",
                    },
                )
                self.assertTrue(body["applied"])
                status, body = _request(
                    server.base + "/compare-and-set",
                    "POST",
                    {
                        "id": "new",
                        "vector": vector,
                        "text": "again",
                        "expected": "<absent>",
                    },
                )
                self.assertFalse(body["applied"])
                self.assertEqual(body["current"]["text"], "new")

                status, body = _request(
                    server.base + "/update",
                    "POST",
                    {"id": "new", "merge_payload": {"text": "updated"}},
                )
                self.assertEqual(status, 200)
                self.assertTrue(body["ok"])

                status, body = _request(
                    server.base + "/put",
                    "POST",
                    {"id": "p-1", "vector": vector, "text": "one"},
                )
                _request(
                    server.base + "/put",
                    "POST",
                    {"id": "p-2", "vector": vector, "text": "two"},
                )
                status, body = _request(
                    server.base + "/delete-prefix", "POST", {"prefix": "p-"}
                )
                self.assertEqual(body["deleted"], 2)
            finally:
                server.stop()
                backend.close()

    def test_scoped_token_roles(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "roles.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            server = _Server(
                backend,
                tokens=[
                    {"token": "read-token", "role": "read"},
                    {"token": "write-token", "role": "write"},
                    {"token": "admin-token", "role": "admin"},
                ],
            )
            item = {
                "items": [
                    {
                        "id": "a",
                        "vector": [1, 0, 0, 0, 0, 0, 0, 0],
                        "text": "alpha",
                    }
                ]
            }
            try:
                status, body = _request(
                    server.base + "/health", token="read-token"
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["auth"], "token")
                self.assertEqual(body["role"], "read")

                status, body = _request(server.base + "/health")
                self.assertEqual(status, 200)
                self.assertEqual(body["auth"], "token")
                self.assertIsNone(body["role"])

                status, body = _request(
                    server.base + "/search",
                    "POST",
                    {"vector": [1, 0, 0, 0, 0, 0, 0, 0]},
                    token="read-token",
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["results"], [])

                status, body = _request_status(
                    server.base + "/index",
                    "POST",
                    item,
                    token="read-token",
                )
                self.assertEqual(status, 403)
                self.assertEqual(body["code"], "MYCELIUM_FORBIDDEN")

                status, body = _request_status(
                    server.base + "/reset",
                    "POST",
                    {},
                    token="read-token",
                )
                self.assertEqual(status, 403)

                status, _ = _request(
                    server.base + "/index",
                    "POST",
                    item,
                    token="write-token",
                )
                self.assertEqual(status, 200)
                status, body = _request_status(
                    server.base + "/reset",
                    "POST",
                    {},
                    token="write-token",
                )
                self.assertEqual(status, 403)

                status, _ = _request(
                    server.base + "/reset",
                    "POST",
                    {},
                    token="admin-token",
                )
                self.assertEqual(status, 200)

                status, body = _request_status(
                    server.base + "/search",
                    "POST",
                    {"vector": [1, 0, 0, 0, 0, 0, 0, 0]},
                    token="wrong-token",
                )
                self.assertEqual(status, 401)
            finally:
                server.stop()
                backend.close()

    def test_every_route_enforces_its_minimum_role(self):
        """Each route refuses the role below it, and no read route refuses read.

        The spot checks above prove the three roles exist; this proves they are
        applied to every route in the sets, so a route added later cannot ship
        with the wrong floor.
        """
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "matrix.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            server = _Server(
                backend,
                tokens=[
                    {"token": "read-token", "role": "read"},
                    {"token": "write-token", "role": "write"},
                ],
            )
            try:
                for route in sorted(WRITE_ROUTES - READ_ROUTES):
                    status, body = _request_status(
                        server.base + route, "POST", {}, token="read-token"
                    )
                    self.assertEqual(
                        (status, body.get("code")),
                        (403, "MYCELIUM_FORBIDDEN"),
                        f"a read token reached {route}",
                    )
                for route in sorted(ADMIN_ROUTES - WRITE_ROUTES):
                    status, body = _request_status(
                        server.base + route, "POST", {}, token="write-token"
                    )
                    self.assertEqual(
                        (status, body.get("code")),
                        (403, "MYCELIUM_FORBIDDEN"),
                        f"a write token reached {route}",
                    )
                for route in sorted(READ_ROUTES):
                    status, _ = _request_status(
                        server.base + route, "POST", {}, token="read-token"
                    )
                    self.assertNotIn(
                        status, (401, 403), f"a read token was refused {route}"
                    )
            finally:
                server.stop()
                backend.close()

    def test_ivf_index_and_search_counters(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "ivf.npz"
            backend = MyceliumBackend(
                path,
                dim=8,
                compact=False,
                index="ivf",
                nprobe=2,
            )
            server = _Server(backend)
            try:
                items = [
                    {
                        "id": f"ivf-{index:03d}",
                        "vector": [
                            float((index % 7) == axis)
                            for axis in range(8)
                        ],
                        "text": f"ivf {index}",
                    }
                    for index in range(64)
                ]
                status, body = _request(
                    server.base + "/index", "POST", {"items": items}
                )
                self.assertEqual(status, 200)

                status, body = _request(server.base + "/health")
                self.assertEqual(status, 200)
                self.assertEqual(body["index"], "ivf")
                self.assertEqual(body["nprobe"], 2)

                status, body = _request(
                    server.base + "/search",
                    "POST",
                    {"vector": [1, 0, 0, 0, 0, 0, 0, 0], "top_k": 5},
                )
                self.assertEqual(status, 200)
                self.assertGreater(body["searched"], 0)
                self.assertGreater(body["candidates"], 0)
                for result in body["results"]:
                    self.assertAlmostEqual(
                        result["score"],
                        1 - result["distance"],
                        places=6,
                    )
            finally:
                server.stop()
                backend.close()

    def test_search_filters_and_plan(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "filtered.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            server = _Server(backend)
            try:
                items = [
                    {
                        "id": f"other-{index:02d}",
                        "vector": [1, 0, 0, 0, 0, 0, 0, 0],
                        "text": "other",
                    }
                    for index in range(40)
                ]
                items.extend(
                    {
                        "id": f"match-{index:02d}",
                        "vector": [0.1, 0, 0, 0, 0, 0, 0, 0],
                        "text": "match",
                    }
                    for index in range(3)
                )
                status, _ = _request(
                    server.base + "/index", "POST", {"items": items}
                )
                self.assertEqual(status, 200)

                status, body = _request(
                    server.base + "/search",
                    "POST",
                    {
                        "vector": [1, 0, 0, 0, 0, 0, 0, 0],
                        "top_k": 3,
                        "where": {"text": "match"},
                        "explain": True,
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(
                    [result["id"] for result in body["results"]],
                    ["match-00", "match-01", "match-02"],
                )
                self.assertEqual(body["plan"]["candidate_count"], 3)

                status, body = _request(
                    server.base + "/search",
                    "POST",
                    {
                        "vector": [1, 0, 0, 0, 0, 0, 0, 0],
                        "top_k": 2,
                        "prefix": "match-",
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(
                    [result["id"] for result in body["results"]],
                    ["match-00", "match-01"],
                )

                status, body = _request_status(
                    server.base + "/search",
                    "POST",
                    {
                        "vector": [1, 0, 0, 0, 0, 0, 0, 0],
                        "where": {"$bad": 1},
                    },
                )
                self.assertEqual(status, 400)
                self.assertEqual(body["code"], "where_invalid")

                _request(server.base + "/flush", "POST", {})
            finally:
                server.stop()
                backend.close()

            with MyceliumDB.open(path, readonly=True) as db:
                matches = db.search(
                    [1, 0, 0, 0, 0, 0, 0, 0],
                    k=3,
                    where={"text": "match"},
                )
                self.assertEqual(
                    [match.key for match in matches],
                    ["match-00", "match-01", "match-02"],
                )

    def test_search_explain_without_filter(self):
        self._reset()
        self._index_three()
        status, body = _request(
            self.base + "/search",
            "POST",
            {
                "vector": [1, 0, 0, 0, 0, 0, 0, 0],
                "top_k": 2,
                "explain": True,
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual([hit["id"] for hit in body["results"]], ["a", "b"])
        self.assertIsInstance(body["candidates"], int)
        self.assertIsInstance(body["searched"], int)
        self.assertEqual(body["plan"]["mode"], "scan")
        self.assertFalse(body["plan"]["indexed"])
        self.assertIsInstance(body["plan"]["candidate_count"], int)

    def test_search_batch_and_collection_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "batch.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            server = _Server(backend)
            vector_a = [1, 0, 0, 0, 0, 0, 0, 0]
            vector_b = [0, 1, 0, 0, 0, 0, 0, 0]
            try:
                _request(
                    server.base + "/index",
                    "POST",
                    {
                        "collection": "notes",
                        "items": [
                            {"id": "a", "vector": vector_a, "text": "alpha"},
                            {"id": "b", "vector": vector_b, "text": "beta"},
                        ],
                    },
                )
                _request(
                    server.base + "/index",
                    "POST",
                    {
                        "collection": "other",
                        "items": [
                            {"id": "c", "vector": vector_a, "text": "gamma"},
                        ],
                    },
                )

                status, body = _request(
                    server.base + "/search-batch",
                    "POST",
                    {
                        "collection": "notes",
                        "vectors": [vector_a, vector_b],
                        "top_k": 2,
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["top_k"], 2)
                self.assertEqual(
                    [[hit["id"] for hit in hits] for hits in body["results"]],
                    [["a", "b"], ["b", "a"]],
                )
                self.assertEqual(body["candidates"], [2, 2])
                self.assertEqual(body["searched"], [2, 2])

                status, body = _request(
                    server.base + "/search-batch",
                    "POST",
                    {
                        "collection": "notes",
                        "vectors": [vector_a, vector_b],
                        "where": {"text": "beta"},
                        "top_k": 2,
                        "explain": True,
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(
                    [[hit["id"] for hit in hits] for hits in body["results"]],
                    [["b"], ["b"]],
                )
                self.assertEqual(len(body["plans"]), 2)
                self.assertEqual(body["plans"][0]["candidate_count"], 1)
                self.assertTrue(body["plans"][0]["indexed"])

                status, body = _request(
                    server.base + "/search",
                    "POST",
                    {
                        "collection": "notes",
                        "vector": vector_a,
                        "top_k": 5,
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["candidates"], 2)
                self.assertEqual(body["searched"], 2)

                status, body = _request(
                    server.base + "/search",
                    "POST",
                    {
                        "collection": "other",
                        "vector": vector_a,
                        "top_k": 5,
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["candidates"], 1)
                self.assertEqual(body["searched"], 1)

                status, body = _request(
                    server.base + "/search",
                    "POST",
                    {
                        "collection": "notes",
                        "vector": vector_a,
                        "explain": True,
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["plan"]["candidate_count"], 2)

                status, body = _request_status(
                    server.base + "/search-batch", "POST", {}
                )
                self.assertEqual((status, body["code"]), (400, "vectors_required"))
                status, body = _request_status(
                    server.base + "/search-batch",
                    "POST",
                    {"vectors": [vector_a, "bad"]},
                )
                self.assertEqual((status, body["code"]), (400, "vector_required"))
                status, body = _request_status(
                    server.base + "/search-batch",
                    "POST",
                    {"vectors": [vector_a], "top_k": 0},
                )
                self.assertEqual((status, body["code"]), (400, "top_k_invalid"))
                status, body = _request_status(
                    server.base + "/search-batch",
                    "POST",
                    {"vectors": [vector_a] * 65},
                )
                self.assertEqual((status, body["code"]), (400, "vectors_invalid"))
                status, body = _request_status(
                    server.base + "/search-batch",
                    "POST",
                    {"collection": "missing", "vectors": [vector_a]},
                )
                self.assertEqual(status, 404)
                self.assertEqual(body["code"], "collection_not_found")
            finally:
                server.stop()
                backend.close()

    def test_delete_many_and_reload(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "delete-many.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            server = _Server(backend)
            try:
                items = [
                    {
                        "id": f"doc-{index:03d}",
                        "vector": [1, 0, 0, 0, 0, 0, 0, 0],
                        "text": f"doc {index}",
                    }
                    for index in range(100)
                ]
                status, _ = _request(
                    server.base + "/index", "POST", {"items": items}
                )
                self.assertEqual(status, 200)

                status, body = _request(
                    server.base + "/delete-many",
                    "POST",
                    {"ids": [item["id"] for item in items] + ["absent"]},
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["deleted"], 100)
                self.assertEqual(body["missing"], ["absent"])

                status, body = _request(
                    server.base + "/count", "POST", {}
                )
                self.assertEqual(body["count"], 0)

                status, body = _request(
                    server.base + "/search",
                    "POST",
                    {"vector": [1, 0, 0, 0, 0, 0, 0, 0], "top_k": 5},
                )
                self.assertEqual(body["results"], [])

                status, body = _request(
                    server.base + "/scan", "POST", {"limit": 10}
                )
                self.assertEqual(body["items"], [])

                _request(server.base + "/flush", "POST", {})
            finally:
                server.stop()
                backend.close()

            reopened = MyceliumBackend(path, dim=8, compact=True)
            try:
                self.assertEqual(len(reopened.store), 0)
                self.assertTrue(reopened.verify()["ok"])
            finally:
                reopened.close()

    def test_delete_where_and_range(self):
        self._reset()
        self._index_three()

        status, body = _request(
            self.base + "/delete-where", "POST", {"prefix": "a"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["deleted"], 1)

        status, body = _request_status(
            self.base + "/delete-where", "POST", {}
        )
        self.assertEqual(status, 400)
        self.assertEqual(body["code"], "filter_required")

        status, body = _request(
            self.base + "/delete-range", "POST", {"start": "b", "end": "c"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["deleted"], 1)

        status, body = _request_status(
            self.base + "/delete-range", "POST", {}
        )
        self.assertEqual(status, 400)
        self.assertEqual(body["code"], "range_required")

        status, body = _request(self.base + "/count", "POST", {})
        self.assertEqual(body["count"], 1)

    def test_index_search_flush_delete(self):
        self._reset()
        status, body = self._index_three()
        self.assertEqual(status, 200)
        self.assertEqual(body["indexed"], 3)
        self.assertEqual(body["count"], 3)
        self.assertTrue(body["compact"])

        status, body = _request(
            self.base + "/search",
            "POST",
            {"vector": [1, 0, 0, 0, 0, 0, 0, 0], "top_k": 2},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["top_k"], 2)
        self.assertEqual(body["results"][0]["id"], "a")
        self.assertGreater(body["results"][0]["score"], 0.99)
        self.assertAlmostEqual(
            body["results"][0]["score"],
            1 - body["results"][0]["distance"],
            places=6,
        )

        status, body = _request(self.base + "/flush", "POST", {})
        self.assertEqual(status, 200)
        self.assertGreater(body["snapshot_mb"], 0)

        status, body = _request(self.base + "/verify", "POST", {})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertIn("sha256", body["snapshot"])

        status, body = _request(self.base + "/delete", "POST", {"id": "b"})
        self.assertEqual(status, 200)
        self.assertTrue(body["deleted"])
        status, body = _request(self.base + "/health")
        self.assertEqual(body["count"], 2)

    def test_reset(self):
        self._reset()
        _request(
            self.base + "/index",
            "POST",
            {"items": [{"id": "x", "vector": [1] + [0] * 7, "text": "x"}]},
        )
        status, body = _request(self.base + "/reset", "POST", {})
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 0)

    def test_restart_loads_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "snapshot.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            backend.index(
                [{"id": "keep", "vector": [1] + [0] * 7, "text": "keep"}]
            )
            backend.flush()
            backend.close()
            reopened = MyceliumBackend(path)
            try:
                self.assertEqual(len(reopened.store), 1)
                self.assertEqual(
                    reopened.search([1] + [0] * 7, 1)[0]["id"], "keep"
                )
            finally:
                reopened.close()

    def test_restart_replays_wal_without_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "wal-only.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            backend.index(
                [{"id": "w", "vector": [1] + [0] * 7, "text": "wal-only"}]
            )
            self.assertFalse(path.exists())
            backend.close()
            reopened = MyceliumBackend(path, dim=8, compact=True)
            try:
                self.assertEqual(len(reopened.store), 1)
                self.assertEqual(
                    reopened.search([1] + [0] * 7, 1)[0]["id"], "w"
                )
            finally:
                reopened.close()

    def test_bad_token_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            backend = MyceliumBackend(Path(temporary) / "token.npz", dim=8)
            server = make_server(backend, "127.0.0.1", 0, token="s3cret")
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    _request(
                        base + "/index",
                        "POST",
                        {"items": [{"id": "a", "vector": [1] + [0] * 7}]},
                    )
                self.assertEqual(caught.exception.code, 401)
                self.assertEqual(
                    caught.exception.headers.get("WWW-Authenticate"), "Bearer"
                )
                status, body = _request(
                    base + "/health",
                )
                self.assertEqual(status, 200)
                self.assertTrue(body["ok"])
                status, body = _request(
                    base + "/index",
                    "POST",
                    {"items": [{"id": "a", "vector": [1] + [0] * 7}]},
                    token="s3cret",
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["count"], 1)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)
                backend.close()

    # -- #40: body cap and auth ordering ------------------------------

    def test_oversized_body_is_rejected_before_indexing(self):
        with tempfile.TemporaryDirectory() as temporary:
            backend = MyceliumBackend(Path(temporary) / "body.npz", dim=8)
            server = _Server(backend, max_body_bytes=256)
            big = {
                "items": [
                    {
                        "id": "big",
                        "vector": [1] + [0] * 7,
                        "text": "x" * 1024,
                    }
                ]
            }
            try:
                status, body = _request_status(
                    server.base + "/index", "POST", big
                )
                self.assertEqual(status, 413)
                self.assertEqual(body["code"], "body_too_large")
                self.assertEqual(len(backend.store), 0)
            finally:
                server.stop()
                backend.close()

    def test_bad_token_with_oversized_body_answers_401(self):
        with tempfile.TemporaryDirectory() as temporary:
            backend = MyceliumBackend(Path(temporary) / "auth.npz", dim=8)
            server = _Server(
                backend, token="s3cret", max_body_bytes=256
            )
            big = {
                "items": [
                    {
                        "id": "big",
                        "vector": [1] + [0] * 7,
                        "text": "x" * 1024,
                    }
                ]
            }
            try:
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    _request(
                        server.base + "/index",
                        "POST",
                        big,
                        token="wrong",
                    )
                self.assertEqual(caught.exception.code, 401)
                self.assertEqual(
                    caught.exception.headers.get("WWW-Authenticate"), "Bearer"
                )
                self.assertEqual(len(backend.store), 0)
            finally:
                server.stop()
                backend.close()

    def test_negative_or_missing_content_length_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            backend = MyceliumBackend(Path(temporary) / "length.npz", dim=8)
            server = _Server(backend)
            port = server.server.server_address[1]
            try:
                connection = http.client.HTTPConnection(
                    "127.0.0.1", port, timeout=5
                )
                connection.putrequest("POST", "/index")
                connection.putheader("Content-Length", "-1")
                connection.endheaders()
                response = connection.getresponse()
                self.assertEqual(response.status, 400)
                self.assertEqual(json.loads(response.read())["code"], "length_invalid")
                connection.close()

                connection = http.client.HTTPConnection(
                    "127.0.0.1", port, timeout=5
                )
                connection.putrequest("POST", "/index")
                connection.endheaders()
                response = connection.getresponse()
                self.assertEqual(response.status, 411)
                self.assertEqual(json.loads(response.read())["code"], "length_required")
                connection.close()
                self.assertEqual(len(backend.store), 0)
            finally:
                server.stop()
                backend.close()

    # -- #37: one writer per path -------------------------------------

    def test_second_backend_on_same_path_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "lock.npz"
            first = MyceliumBackend(path, dim=8, compact=True)
            try:
                first.index(
                    [{"id": "a", "vector": [1] + [0] * 7, "text": "alpha"}]
                )
                with self.assertRaises(DatabaseLockedError):
                    MyceliumBackend(path, dim=8, compact=True)
                first.flush()
            finally:
                first.close()

            second = MyceliumBackend(path)
            try:
                self.assertEqual(len(second.store), 1)
                self.assertEqual(
                    second.search([1] + [0] * 7, 1)[0]["id"], "a"
                )
            finally:
                second.close()

    def test_mycelium_db_is_refused_while_sidecar_holds_lock(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "shared.npz"
            backend = MyceliumBackend(path, dim=8)
            try:
                with self.assertRaises(DatabaseLockedError):
                    MyceliumDB.open(path, dim=8)
            finally:
                backend.close()

            database = MyceliumDB.open(path, dim=8)
            database.close()

    def test_flush_refuses_after_lock_loss(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "lost.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            try:
                backend.index(
                    [{"id": "a", "vector": [1] + [0] * 7, "text": "alpha"}]
                )
                backend._file_lock.release()
                with self.assertRaises(DatabaseLockedError):
                    backend.flush()
                self.assertFalse(path.exists())
            finally:
                backend.close()

    def test_health_reports_lost_lock(self):
        with tempfile.TemporaryDirectory() as temporary:
            backend = MyceliumBackend(
                Path(temporary) / "health.npz", dim=8, compact=True
            )
            server = _Server(backend)
            try:
                status, body = _request(server.base + "/health")
                self.assertEqual(status, 200)
                self.assertTrue(body["locked"])

                backend._file_lock.release()
                status, body = _request_status(server.base + "/health")
                self.assertEqual(status, 503)
                self.assertFalse(body["ok"])
                self.assertFalse(body["locked"])
                self.assertEqual(body["code"], "database_locked")
                self.assertIn("locked", body["error"])

                status, body = _request_status(
                    server.base + "/flush", "POST", {}
                )
                self.assertEqual(status, 503)
                self.assertEqual(body["code"], "database_locked")
            finally:
                server.stop()
                backend.close()

    # -- #38: /search request validation ------------------------------

    def test_search_requires_a_vector(self):
        self._reset()
        for payload in ({}, {"vector": None}):
            status, body = _request_status(
                self.base + "/search", "POST", payload
            )
            self.assertEqual(status, 400)
            self.assertFalse(body["ok"])
            self.assertEqual(body["code"], "vector_required")
            self.assertIsInstance(body["error"], str)
        status, body = _request_status(
            self.base + "/search", "POST", {"vector": "abc"}
        )
        self.assertEqual(status, 400)
        self.assertEqual(body["code"], "vector_required")

    def test_search_rejects_bad_vector_shapes(self):
        self._reset()
        status, body = _request_status(
            self.base + "/search", "POST", {"vector": []}
        )
        self.assertEqual(status, 400)
        self.assertEqual(body["code"], "vector_invalid")
        status, body = _request_status(
            self.base + "/search", "POST", {"vector": ["a", "b"]}
        )
        self.assertEqual(status, 400)
        self.assertEqual(body["code"], "vector_invalid")
        status, body = _request_status(
            self.base + "/search", "POST", {"vector": [1, 2]}
        )
        self.assertEqual(status, 400)
        self.assertEqual(body["code"], "vector_dim_mismatch")

    def test_search_top_k_validation_and_echo(self):
        self._reset()
        self._index_three()
        query = [1, 0, 0, 0, 0, 0, 0, 0]
        for top_k in (0, -5):
            status, body = _request_status(
                self.base + "/search",
                "POST",
                {"vector": query, "top_k": top_k},
            )
            self.assertEqual(status, 400)
            self.assertEqual(body["code"], "top_k_invalid")

        status, body = _request(
            self.base + "/search", "POST", {"vector": query, "top_k": 2}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["top_k"], 2)
        self.assertLessEqual(len(body["results"]), 2)

        status, body = _request(
            self.base + "/search", "POST", {"vector": query, "top_k": 10**9}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["top_k"], 1000)


    # -- EFI: typed sidecar functions ---------------------------------

    def test_efi_health_and_typed_call(self):
        status, body = _request(self.base + "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["srv_contract"], 1)
        self.assertEqual(
            [item["name"] for item in body["functions"]],
            ["count", "echo", "l2_topk", "store_stats"],
        )

        status, body = _request(
            self.base + "/call",
            "POST",
            {
                "function": "l2_topk",
                "args": {
                    "query": [0, 0],
                    "rows": [[1, 0], [0, 2]],
                    "k": 2,
                },
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["result"]["indices"], [0, 1])
        self.assertEqual(body["result"]["distances"], [1.0, 4.0])

    def test_efi_rejects_eval_and_unknown_function(self):
        status, body = _request_status(
            self.base + "/call", "POST", {"function": "eval", "args": {}}
        )
        self.assertEqual(status, 403)
        self.assertEqual(body["code"], "EFI_FORBIDDEN")

        status, body = _request_status(
            self.base + "/call", "POST", {"function": "missing", "args": {}}
        )
        self.assertEqual(status, 404)
        self.assertEqual(body["code"], "EFI_NOT_FOUND")


class WireContractTest(unittest.TestCase):
    """The README table, the role sets, and the dispatch are one contract.

    A route can rot three ways and only one of them fails at runtime: declared
    with no branch (404 after auth), dispatched with no role (unreachable, or
    reachable by any token), or documented with no route at all (a reader wires
    against nothing). This pins all three against each other.
    """

    ROOT = _HERE
    ROW = re.compile(r"^\|\s*`(GET|POST)\s+(/[a-z-]+)`", re.MULTILINE)

    def _table(self, path):
        return {
            (match.group(1), match.group(2))
            for match in self.ROW.finditer(path.read_text(encoding="utf-8"))
        }

    def _declared(self):
        return READ_ROUTES | WRITE_ROUTES | ADMIN_ROUTES

    def test_every_declared_route_has_a_branch(self):
        source = (self.ROOT / "server.py").read_text(encoding="utf-8")
        dispatched = set(re.findall(r'path == "(/[a-z-]+)"', source))
        self.assertEqual(self._declared() - dispatched, set(), "declared but never dispatched")
        self.assertEqual(dispatched - self._declared(), {"/health"}, "dispatched but in no role set")

    def test_the_role_sets_are_read_subset_write_subset_admin(self):
        self.assertLessEqual(READ_ROUTES, WRITE_ROUTES)
        self.assertLessEqual(WRITE_ROUTES, ADMIN_ROUTES)

    def test_the_sidecar_readme_documents_exactly_the_route_sets(self):
        documented = self._table(self.ROOT / "README.md")
        expected = {("POST", path) for path in self._declared()} | {("GET", "/health")}
        self.assertEqual(documented, expected)

    def test_the_integration_readme_documents_the_same_contract(self):
        integration = self.ROOT.parents[1] / "README.md"
        documented = self._table(integration)
        expected = {("POST", path) for path in self._declared()} | {("GET", "/health")}
        self.assertEqual(documented, expected)



if __name__ == "__main__":
    unittest.main(verbosity=2)
