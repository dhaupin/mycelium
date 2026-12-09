"""T46: local database lifecycle and writer lock."""

import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from mycelium import DatabaseLockedError, MyceliumDB

REPO_ROOT = Path(__file__).resolve().parents[1]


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


def test_wal_only_database_recovers_after_crash_before_first_snapshot(tmp_path):
    """A kill between WAL append and snapshot replace must not lose acked writes."""
    path = tmp_path / "crash.npz"
    script = (
        "import os\n"
        "import numpy as np\n"
        "from mycelium import MyceliumDB\n"
        f"db = MyceliumDB.open({str(path)!r}, dim=8, compact=True)\n"
        "db.put('acked', np.full(8, 3.0), {'n': 1})\n"
        "os._exit(9)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=dict(os.environ, PYTHONPATH=str(REPO_ROOT)),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 9, result.stderr
    assert not path.exists()
    assert (tmp_path / "crash.npz.wal").stat().st_size > 0

    with MyceliumDB.open(path, dim=8) as db:
        assert db.keys() == ["acked"]
        assert db.get("acked")[1] == {"n": 1}

    reopened = MyceliumDB.open(path, dim=8)
    assert reopened.keys() == ["acked"]
    reopened.close()
