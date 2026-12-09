"""T46: local database lifecycle and writer lock."""

import numpy as np
import pytest

from mycelium import DatabaseLockedError, MyceliumDB


def test_context_manager_iteration_and_items(tmp_path):
    path = tmp_path / "db.npz"
    vectors = np.arange(4 * 8, dtype=float).reshape(4, 8)
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        db.put_many(["a", "b", "c", "d"], vectors, [{"i": i} for i in range(4)])
        assert list(db) == ["a", "b", "c", "d"]
        assert dict((key, payload) for key, _, payload in db.items())["b"] == {"i": 1}
        assert db["a"][1] == {"i": 0}
    with pytest.raises(RuntimeError, match="closed"):
        db.get("a")
    reopened = MyceliumDB.open(path)
    assert reopened.search(vectors[0], k=1)[0].key == "a"
    reopened.close()


def test_second_writer_is_rejected_until_close(tmp_path):
    path = tmp_path / "db.npz"
    first = MyceliumDB.open(path, dim=8, compact=True, auto_flush=False)
    with pytest.raises(DatabaseLockedError, match="locked"):
        MyceliumDB.open(path)
    first.close()
    second = MyceliumDB.open(path)
    assert len(second) == 0
    second.close()


def test_closed_database_rejects_writes(tmp_path):
    db = MyceliumDB.open(tmp_path / "db.npz", dim=8, compact=True, auto_flush=False)
    db.close()
    with pytest.raises(RuntimeError, match="closed"):
        db.put("a", np.zeros(8))
