"""T69: explicit WAL compaction."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import MyceliumDB

ROOT = Path(__file__).resolve().parents[1]


def test_compact_flushes_wal_and_reports(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        db.put_many(
            ["a", "b"],
            [[1] + [0.0] * 7, [0, 1] + [0.0] * 6],
            [{"k": "a"}, {"k": "b"}],
        )
        wal = Path(f"{path}.wal")
        assert wal.exists() and wal.stat().st_size > 0
        before = wal.stat().st_size
        info = db.compact()
        assert info["wal_bytes"] == before
        assert info["compacted"] is True
        assert info["count"] == 2
        assert info["dim"] == 8
        assert info["snapshot_bytes"] == path.stat().st_size
        assert not wal.exists() or wal.stat().st_size == 0
    with MyceliumDB.open(path, dim=8) as db:
        assert db.get("b")[1] == {"k": "b"}
        assert len(db) == 2


def test_compact_again_is_a_noop(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        db.put("a", [1] + [0.0] * 7, {"k": "a"})
        db.compact()
        info = db.compact()
        assert info["wal_bytes"] == 0
        assert info["compacted"] is False
        assert info["count"] == 1


def test_compact_rejects_readonly(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True) as db:
        db.put("a", [1] + [0.0] * 7, {"k": "a"})
    with MyceliumDB.open(path, dim=8, readonly=True) as db:
        with pytest.raises(PermissionError):
            db.compact()


def test_compact_cli(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True) as db:
        db.put("a", [1] + [0.0] * 7, {"k": "a"})

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "mycelium", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    result = run("compact", str(path), "--json")
    assert result.returncode == 0, result.stderr
    body = json.loads(result.stdout)
    assert body["command"] == "compact"
    assert body["count"] == 1
    assert body["dim"] == 8
    assert body["snapshot_bytes"] > 0

    human = run("compact", str(path))
    assert human.returncode == 0, human.stderr
    assert re.match(
        r"^compacted \d+ WAL bytes into \d+ snapshot bytes \(1 records\)$",
        human.stdout.strip(),
    )
