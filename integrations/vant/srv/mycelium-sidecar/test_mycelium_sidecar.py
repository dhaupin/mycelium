"""Tests for the Mycelium sidecar.

Run from this directory: python3 test_mycelium_sidecar.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE.parents[3]))

from backends import MyceliumBackend
from server import make_server


def _request(url, method="GET", body=None, token=None, timeout=5):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("X-Mycelium-Token", token)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, json.loads(response.read())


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
        cls.temporary.cleanup()

    def _reset(self):
        _request(self.base + "/reset", "POST", {})

    def test_health(self):
        status, body = _request(self.base + "/health")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["service"], "mycelium")
        self.assertEqual(body["contract"], 1)
        self.assertEqual(body["dim"], 8)

    def test_index_search_flush_delete(self):
        self._reset()
        items = [
            {"id": "a", "vector": [1, 0, 0, 0, 0, 0, 0, 0], "text": "alpha"},
            {"id": "b", "vector": [0, 1, 0, 0, 0, 0, 0, 0], "text": "beta"},
            {"id": "c", "vector": [0, 0, 1, 0, 0, 0, 0, 0], "text": "gamma"},
        ]
        status, body = _request(self.base + "/index", "POST", {"items": items})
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
        self.assertEqual(body["results"][0]["id"], "a")
        self.assertGreater(body["results"][0]["score"], 0.99)

        status, body = _request(self.base + "/flush", "POST", {})
        self.assertEqual(status, 200)
        self.assertGreater(body["snapshot_mb"], 0)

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
        self._reset()
        _request(
            self.base + "/index",
            "POST",
            {"items": [{"id": "keep", "vector": [1] + [0] * 7, "text": "keep"}]},
        )
        _request(self.base + "/flush", "POST", {})
        reopened = MyceliumBackend(self.path)
        self.assertEqual(len(reopened.store), 1)
        self.assertEqual(reopened.search([1] + [0] * 7, 1)[0]["id"], "keep")

    def test_restart_replays_wal_without_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "wal-only.npz"
            backend = MyceliumBackend(path, dim=8, compact=True)
            backend.index(
                [{"id": "w", "vector": [1] + [0] * 7, "text": "wal-only"}]
            )
            self.assertFalse(path.exists())
            reopened = MyceliumBackend(path, dim=8, compact=True)
            self.assertEqual(len(reopened.store), 1)
            self.assertEqual(reopened.search([1] + [0] * 7, 1)[0]["id"], "w")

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
                self.assertEqual(caught.exception.code, 405)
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
