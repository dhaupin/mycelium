"""A damaged collection is named, and healthy collections keep answering."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SIDECAR = (
    Path(__file__).resolve().parent.parent
    / "integrations"
    / "vant"
    / "srv"
    / "mycelium-sidecar"
)
sys.path.insert(0, str(SIDECAR))

from backends import MyceliumBackend  # noqa: E402


def _seed(path: Path):
    backend = MyceliumBackend(path, dim=4, compact=True)
    backend.index(
        [{"id": "a", "vector": [1, 0, 0, 0], "text": "alpha"}],
        collection="notes",
    )
    backend.index(
        [{"id": "w", "vector": [1, 0, 0, 0, 0, 0, 0, 0], "text": "wide"}],
        collection="wide",
    )
    backend.flush()
    return backend


def _path(backend, name):
    return next(
        Path(item["path"])
        for item in backend.stats()["collections"]
        if item["name"] == name
    )


def test_deleting_one_snapshot_names_the_collection_and_keeps_the_other(tmp_path):
    path = tmp_path / "index.npz"
    backend = _seed(path)
    try:
        _path(backend, "wide").unlink()
        assert backend.healthy() is False
        assert backend.health_code() == "MYCELIUM_STORE_DAMAGED"
        assert "wide" in (backend.health_error() or "")
        assert backend.count(collection="notes") == 1
        assert backend.search([1, 0, 0, 0], collection="notes")[0]["id"] == "a"
    finally:
        backend.close()


def test_a_bit_flip_is_caught_by_verify_not_hidden_as_absence(tmp_path):
    path = tmp_path / "index.npz"
    backend = _seed(path)
    try:
        wide = _path(backend, "wide")
        raw = bytearray(wide.read_bytes())
        # A ZIP comment/padding byte may be outside every checksum; flip the
        # container magic so the reader must fail closed.
        raw[0] ^= 0xFF
        wide.write_bytes(raw)
        report = backend.verify(collection="wide")
        assert report["ok"] is False
        assert report["code"] in {
            "MYCELIUM_SNAPSHOT_CORRUPT",
            "MYCELIUM_SNAPSHOT_MISMATCH",
        }
        assert backend.count(collection="notes") == 1
    finally:
        backend.close()


def test_reopening_keeps_collection_dimensions(tmp_path):
    path = tmp_path / "index.npz"
    backend = _seed(path)
    backend.close()
    again = MyceliumBackend(path, dim=4, compact=True)
    try:
        by_name = {
            item["name"]: item for item in again.stats()["collections"]
        }
        assert by_name["notes"]["dim"] == 4
        assert by_name["wide"]["dim"] == 8
        assert again.count(collection="notes") == 1
        assert again.count(collection="wide") == 1
    finally:
        again.close()
