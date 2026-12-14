"""T55: backup, restore, portable import, and verify for ``MyceliumDB``."""

import binascii
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from mycelium import DatabaseLockedError, MyceliumDB
from mycelium.portable_reader import load_portable
from mycelium.store import MyceliumKV
from mycelium.store.delta import MAGIC as DELTA_MAGIC

REPO_ROOT = Path(__file__).resolve().parents[1]
NODE_LIBRARY = REPO_ROOT / "integrations/vant/lib/mycelium-snapshot.js"
NODE_FIXTURE = REPO_ROOT / "labs/data/succession_node/single.mycs"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_database(path: Path, dim: int = 16, count: int = 6, seed: int = 7):
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(count, dim))
    db = MyceliumDB.open(path, dim=dim, compact=True, auto_flush=False)
    db.put_many(
        [f"k{index}" for index in range(count)],
        vectors,
        [{"i": index, "text": f"row {index}"} for index in range(count)],
    )
    return db, vectors


def _make_portable(path: Path, dim: int = 16, count: int = 6, seed: int = 11) -> Path:
    database_path = path.with_suffix(".npz")
    db, _ = _make_database(database_path, dim=dim, count=count, seed=seed)
    db.export_portable(path)
    db.close()
    return path


def _node_save(source: Path, destination: Path) -> dict:
    script = destination.with_suffix(".cjs")
    script.write_text(
        "const { MyceliumSnapshot } = require(process.argv[2]);\n"
        "(async () => {\n"
        "  const snapshot = await MyceliumSnapshot.load(process.argv[3]);\n"
        "  const result = snapshot.save(process.argv[4], { fsync: false });\n"
        "  console.log(JSON.stringify(result));\n"
        "})().catch((error) => {\n"
        "  console.error(error.stack || String(error));\n"
        "  process.exit(1);\n"
        "});\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            shutil.which("node"),
            str(script),
            str(NODE_LIBRARY),
            str(source),
            str(destination),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def _delta_record(op: int, key: str, vector=None, payload=None) -> bytes:
    key_bytes = key.encode("utf-8")
    payload_bytes = b"" if op == 2 else json.dumps(payload or {}).encode("utf-8")
    body_bytes = b"" if op == 2 else np.asarray(vector, dtype="<f4").tobytes()
    dim = 0 if op == 2 else len(vector)
    header = struct.pack("<BHII", op, len(key_bytes), len(payload_bytes), dim)
    body = header + key_bytes + payload_bytes + body_bytes
    return body + struct.pack("<I", binascii.crc32(body) & 0xFFFFFFFF)


def test_backup_restore_round_trip_is_point_in_time(tmp_path):
    path = tmp_path / "live.npz"
    db, vectors = _make_database(path)

    backup = db.backup(tmp_path / "backup.npz")
    assert backup["path"] == str(tmp_path / "backup.npz")
    assert backup["count"] == 6
    assert backup["dim"] == 16
    assert backup["bytes"] == (tmp_path / "backup.npz").stat().st_size
    assert backup["sha256"] == _sha256(tmp_path / "backup.npz")

    db.put("after-backup", vectors[0], {"i": 99})
    assert "after-backup" in db
    db.close()

    restored = MyceliumDB.restore(tmp_path / "backup.npz", tmp_path / "restored.npz")
    try:
        assert restored.readonly is False
        assert restored.dim == 16
        assert restored.keys() == [f"k{index}" for index in range(6)]
        assert "after-backup" not in restored
        assert restored.get("k3")[1] == {"i": 3, "text": "row 3"}
        assert restored.search(vectors[2], k=1)[0].key == "k2"
        report = restored.verify()
        assert report["ok"] is True
        assert report["count"] == 6
        assert report["snapshot"]["sha256"] == backup["sha256"]
        restored.put("added", vectors[1], {"i": 100})
    finally:
        restored.close()

    with MyceliumDB.open(tmp_path / "restored.npz", readonly=True) as reader:
        assert "added" in reader
        assert "after-backup" not in reader
        assert reader.verify()["ok"] is True


def test_backup_creates_missing_destination_directory(tmp_path):
    db, _ = _make_database(tmp_path / "db.npz")
    destination = tmp_path / "nested" / "copy.npz"
    result = db.backup(destination)
    db.close()
    assert destination.is_file()
    assert result["sha256"] == _sha256(destination)


def test_restore_refuses_existing_target_and_clears_stale_wal(tmp_path):
    db, _ = _make_database(tmp_path / "source.npz")
    db.backup(tmp_path / "backup.npz")
    db.close()

    target = tmp_path / "target.npz"
    other = MyceliumDB.open(target, dim=16, compact=True, auto_flush=False)
    other.put("stale", np.ones(16))
    other.close()
    stale_wal = Path(f"{target}.wal")
    stale_wal.write_bytes(b"MYCW1\nnot a real frame")

    with pytest.raises(FileExistsError, match="already exists"):
        MyceliumDB.restore(tmp_path / "backup.npz", target)
    assert stale_wal.exists()

    restored = MyceliumDB.restore(tmp_path / "backup.npz", target, overwrite=True)
    try:
        assert restored.keys() == [f"k{index}" for index in range(6)]
        assert "stale" not in restored
        assert not stale_wal.exists()
        assert restored.verify()["ok"] is True
    finally:
        restored.close()


def test_restore_puts_a_stale_wal_back_when_install_fails(tmp_path, monkeypatch):
    db, _ = _make_database(tmp_path / "source.npz")
    db.backup(tmp_path / "backup.npz")
    db.close()

    target = tmp_path / "target.npz"
    other = MyceliumDB.open(target, dim=16, compact=True, auto_flush=False)
    other.put("stale", np.ones(16))
    other.close()
    wal = Path(f"{target}.wal")
    wal.write_bytes(b"MYCW1\npending")
    before = target.read_bytes()

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("mycelium.db._atomic_write_bytes", fail)
    with pytest.raises(OSError, match="disk full"):
        MyceliumDB.restore(tmp_path / "backup.npz", target, overwrite=True)
    assert target.read_bytes() == before
    assert wal.read_bytes() == b"MYCW1\npending"
    assert not list(tmp_path.glob(f".{target.name}.wal-restore-*"))


def test_restore_refuses_a_source_with_a_pending_wal(tmp_path):
    source = tmp_path / "live.npz"
    target = tmp_path / "restored.npz"
    script = (
        "import os\n"
        "from mycelium import MyceliumDB\n"
        f"db = MyceliumDB.open({str(source)!r}, dim=2, auto_flush=False)\n"
        "db.put('snap', [1, 1])\n"
        "db.flush()\n"
        "db.put('wal-1', [2, 2])\n"
        "db.put('wal-2', [3, 3])\n"
        "os._exit(9)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=dict(os.environ, PYTHONPATH=str(REPO_ROOT)),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 9, result.stderr
    assert Path(f"{source}.wal").stat().st_size > 0

    with MyceliumDB.open(source, readonly=True) as live:
        assert live.keys() == ["snap", "wal-1", "wal-2"]

    with pytest.raises(RuntimeError, match="unflushed WAL"):
        MyceliumDB.restore(source, target)
    assert not target.exists()


def test_export_portable_refuses_a_readonly_handle_with_a_pending_wal(tmp_path):
    source = tmp_path / "live.npz"
    output = tmp_path / "portable.mycs"
    script = (
        "import os\n"
        "from mycelium import MyceliumDB\n"
        f"db = MyceliumDB.open({str(source)!r}, dim=2, auto_flush=False)\n"
        "db.put('snap', [1, 1])\n"
        "db.flush()\n"
        "db.put('wal', [2, 2])\n"
        "os._exit(9)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=dict(os.environ, PYTHONPATH=str(REPO_ROOT)),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 9, result.stderr
    assert Path(f"{source}.wal").stat().st_size > 0

    with MyceliumDB.open(source, readonly=True) as live:
        with pytest.raises(RuntimeError, match="unflushed WAL"):
            live.export_portable(output)
    assert not output.exists()


def test_restore_rejects_corrupt_truncated_and_portable_backups(tmp_path):
    db, _ = _make_database(tmp_path / "source.npz")
    backup = db.backup(tmp_path / "backup.npz")
    db.export_portable(tmp_path / "portable.mycs")
    db.close()

    corrupt = tmp_path / "corrupt.npz"
    corrupt.write_bytes(b"not a mycelium snapshot")
    truncated = tmp_path / "truncated.npz"
    raw = (tmp_path / "backup.npz").read_bytes()
    truncated.write_bytes(raw[: len(raw) // 2])

    for broken in (corrupt, truncated):
        with pytest.raises(ValueError, match="backup"):
            MyceliumDB.restore(broken, tmp_path / "never.npz")
        assert not (tmp_path / "never.npz").exists()

    with pytest.raises(ValueError, match="import_portable"):
        MyceliumDB.restore(tmp_path / "portable.mycs", tmp_path / "never.npz")
    with pytest.raises(ValueError, match="dimension"):
        MyceliumDB.restore(tmp_path / "backup.npz", tmp_path / "never.npz", dim=32)
    assert not (tmp_path / "never.npz").exists()
    assert backup["count"] == 6


def test_restore_rejects_a_target_held_by_another_writer(tmp_path):
    db, _ = _make_database(tmp_path / "source.npz")
    db.backup(tmp_path / "backup.npz")
    db.close()

    target = tmp_path / "busy.npz"
    holder = MyceliumDB.open(target, dim=16)
    try:
        with pytest.raises(DatabaseLockedError):
            MyceliumDB.restore(tmp_path / "backup.npz", target, overwrite=True)
    finally:
        holder.close()


def test_import_portable_preserves_keys_payloads_and_vectors(tmp_path):
    portable = _make_portable(tmp_path / "source.mycs")
    reference = load_portable(portable)

    imported = MyceliumDB.import_portable(portable, tmp_path / "imported.npz")
    try:
        assert imported.readonly is False
        assert imported.dim == reference.dim
        assert imported.keys() == reference.keys()
        assert [payload for _, _, payload in imported.items()] == reference.payloads
        for key in reference.keys():
            vector, _ = imported.get(key)
            assert np.allclose(vector, reference.get(key)[0], atol=1e-6)
        assert imported.search(reference.get(reference.keys()[2])[0], k=1)[0].key == "k2"
        assert imported.verify()["ok"] is True
        imported.put("added", np.zeros(reference.dim), {"i": 42})
    finally:
        imported.close()

    with MyceliumDB.open(tmp_path / "imported.npz", readonly=True) as reader:
        assert reader.keys() == reference.keys() + ["added"]
        assert reader.get("added")[1] == {"i": 42}
        assert reader.verify()["ok"] is True


def test_import_portable_d4_lane(tmp_path):
    vectors = np.random.default_rng(5).normal(size=(4, 8))
    db = MyceliumDB.open(
        tmp_path / "d4.npz",
        dim=8,
        compact=True,
        compact_codec="packed-d4",
        auto_flush=False,
    )
    db.put_many(
        [f"d{index}" for index in range(4)],
        vectors,
        [{"i": index} for index in range(4)],
    )
    db.export_portable(tmp_path / "d4.mycs")
    db.close()

    reference = load_portable(tmp_path / "d4.mycs")
    assert reference.codec.codec_id == "packed-d4"
    imported = MyceliumDB.import_portable(
        tmp_path / "d4.mycs", tmp_path / "d4-imported.npz"
    )
    try:
        assert imported.stats()["codec"] == "packed-d4"
        assert imported.keys() == reference.keys()
        assert [payload for _, _, payload in imported.items()] == reference.payloads
        for key in reference.keys():
            assert np.allclose(imported.get(key)[0], reference.get(key)[0], atol=1e-6)
        assert imported.verify()["ok"] is True
    finally:
        imported.close()


def test_import_portable_refuses_existing_target_and_overwrites(tmp_path):
    portable = _make_portable(tmp_path / "source.mycs")
    target = tmp_path / "target.npz"
    existing = MyceliumDB.open(target, dim=16, compact=True, auto_flush=False)
    existing.put("old", np.ones(16))
    existing.close()

    with pytest.raises(FileExistsError, match="already exists"):
        MyceliumDB.import_portable(portable, target)

    imported = MyceliumDB.import_portable(portable, target, overwrite=True)
    try:
        assert "old" not in imported
        assert imported.keys() == [f"k{index}" for index in range(6)]
        assert imported.verify()["ok"] is True
    finally:
        imported.close()


def test_import_portable_fails_closed_on_bad_checksum_delta_and_dimension(tmp_path):
    portable = _make_portable(tmp_path / "source.mycs")
    raw = portable.read_bytes()

    corrupt = tmp_path / "corrupt.mycs"
    corrupt.write_bytes(raw[:-1] + bytes([raw[-1] ^ 0xFF]))
    with pytest.raises(ValueError, match="checksum"):
        MyceliumDB.import_portable(corrupt, tmp_path / "never.npz")

    truncated = tmp_path / "truncated.mycs"
    truncated.write_bytes(raw[: len(raw) // 2])
    with pytest.raises(ValueError, match="truncated"):
        MyceliumDB.import_portable(truncated, tmp_path / "never.npz")

    with_delta = tmp_path / "delta.mycs"
    with_delta.write_bytes(raw)
    Path(f"{with_delta}.delta").write_bytes(b"MYCD3\n\x00")
    with pytest.raises(ValueError, match="truncated"):
        MyceliumDB.import_portable(with_delta, tmp_path / "never.npz")

    with pytest.raises(ValueError, match="dimension"):
        MyceliumDB.import_portable(portable, tmp_path / "never.npz", dim=32)
    assert not (tmp_path / "never.npz").exists()


def test_import_portable_applies_delta_journal(tmp_path):
    portable = _make_portable(tmp_path / "source.mycs")
    reference = load_portable(portable, apply_delta=False)
    replacement = np.random.default_rng(23).normal(size=reference.dim)
    Path(f"{portable}.delta").write_bytes(
        DELTA_MAGIC
        + _delta_record(1, "delta-new", replacement, {"i": 77})
        + _delta_record(2, reference.keys()[0])
        + _delta_record(1, reference.keys()[0], replacement, {"i": 78})
    )
    expected = load_portable(portable)
    assert "delta-new" in expected

    imported = MyceliumDB.import_portable(portable, tmp_path / "imported.npz")
    try:
        assert imported.keys() == expected.keys()
        assert imported.get("delta-new")[1] == {"i": 77}
        assert imported.get(reference.keys()[0])[1] == {"i": 78}
        for key in expected.keys():
            assert np.allclose(imported.get(key)[0], expected.get(key)[0], atol=1e-6)
        assert imported.verify()["ok"] is True
    finally:
        imported.close()


def test_import_portable_node_written_snapshot(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    portable = _make_portable(tmp_path / "source.mycs")
    reference = load_portable(portable)
    node_snapshot = tmp_path / "node.mycs"
    detail = _node_save(portable, node_snapshot)
    assert detail["format"] == "MYCS3"
    assert detail["count"] == reference.count

    imported = MyceliumDB.import_portable(node_snapshot, tmp_path / "imported.npz")
    try:
        assert imported.keys() == reference.keys()
        assert [payload for _, _, payload in imported.items()] == reference.payloads
        for key in reference.keys():
            assert np.allclose(
                imported.get(key)[0], reference.get(key)[0], atol=1e-6
            )
        assert imported.verify()["ok"] is True
    finally:
        imported.close()


@pytest.mark.skipif(not NODE_FIXTURE.is_file(), reason="committed Node fixture missing")
def test_import_portable_committed_fixture(tmp_path):
    imported = MyceliumDB.import_portable(NODE_FIXTURE, tmp_path / "fixture.npz")
    try:
        assert imported.dim == 64
        assert len(imported) == 128
        assert imported.keys()[0] == "doc-0000"
        assert imported.get("doc-0000")[1]["bucket"] == 0
        assert imported.verify()["ok"] is True
    finally:
        imported.close()


def test_verify_reports_and_fails_closed(tmp_path):
    path = tmp_path / "db.npz"
    db, _ = _make_database(path)
    db.flush()

    report = db.verify()
    assert report["ok"] is True
    assert report["count"] == 6
    assert report["dim"] == 16
    assert report["compact"] is True
    assert report["codes_ok"] is True
    assert report["snapshot"]["count"] == 6
    assert report["snapshot"]["sha256"] == _sha256(path)
    db.close()

    with pytest.raises(RuntimeError, match="closed"):
        db.verify()

    corrupt_path = tmp_path / "corrupt.npz"
    corrupt, _ = _make_database(corrupt_path)
    corrupt.flush()
    corrupt_path.write_bytes(b"garbage")
    with pytest.raises(ValueError, match="corrupt|unreadable"):
        corrupt.verify()
    corrupt.close()

    truncated_path = tmp_path / "truncated.npz"
    truncated, _ = _make_database(truncated_path)
    truncated.flush()
    raw = truncated_path.read_bytes()
    truncated_path.write_bytes(raw[: len(raw) // 2])
    with pytest.raises(ValueError, match="corrupt|unreadable"):
        truncated.verify()
    truncated.close()

    other_path = tmp_path / "other.npz"
    other = MyceliumDB.open(other_path, dim=16, compact=True, auto_flush=False)
    other.put("a", np.ones(16))
    other.close()
    wrong_path = tmp_path / "wrong.npz"
    wrong, _ = _make_database(wrong_path, dim=8)
    wrong.flush()
    wrong_path.write_bytes(other_path.read_bytes())
    with pytest.raises(ValueError, match="dimension"):
        wrong.verify()
    wrong.close()


def test_verify_portable_handle_and_corruption(tmp_path):
    portable = _make_portable(tmp_path / "source.mycs")
    database = MyceliumDB.open_portable(portable)
    report = database.verify()
    assert report["ok"] is True
    assert report["portable"] is True
    assert report["snapshot"]["format"] == "MYCS3"
    assert report["snapshot"]["count"] == 6
    database.close()

    raw = portable.read_bytes()
    portable.write_bytes(raw[:-1] + bytes([raw[-1] ^ 0xFF]))
    with pytest.raises(ValueError, match="checksum"):
        MyceliumDB.open_portable(portable).verify()

    portable.write_bytes(raw[: len(raw) // 2])
    with pytest.raises(ValueError, match="truncated"):
        MyceliumDB.open_portable(portable).verify()


def test_readonly_backup_and_mutation_restrictions(tmp_path):
    path = tmp_path / "db.npz"
    db, _ = _make_database(path)
    db.close()

    with MyceliumDB.open(path, readonly=True) as reader:
        backup = reader.backup(tmp_path / "readonly-backup.npz")
        assert backup["sha256"] == _sha256(path)
        assert backup["count"] == 6
        assert reader.verify()["ok"] is True
        with pytest.raises(PermissionError, match="read-only"):
            reader.put("b", np.ones(16))
        with pytest.raises(PermissionError, match="read-only"):
            reader.delete("k0")
        with pytest.raises(PermissionError, match="read-only"):
            reader.flush()

    store = MyceliumKV(16, compact=True, path=path, auto_flush=False, fsync=False)
    store.put("pending", np.full(16, 2.0))
    with MyceliumDB.open(path, readonly=True) as reader:
        assert "pending" in reader
        with pytest.raises(RuntimeError, match="unflushed WAL"):
            reader.backup(tmp_path / "never.npz")
    assert not (tmp_path / "never.npz").exists()


def test_crash_after_import_replays_wal_and_verifies(tmp_path):
    portable = _make_portable(tmp_path / "source.mycs", dim=8, count=4)
    target = tmp_path / "crash.npz"
    script = (
        "import os\n"
        "import numpy as np\n"
        "from mycelium import MyceliumDB\n"
        f"db = MyceliumDB.import_portable({str(portable)!r}, {str(target)!r})\n"
        "db.put('crash', np.full(8, 7.0), {'crash': True})\n"
        "os._exit(9)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=dict(os.environ, PYTHONPATH=str(REPO_ROOT)),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 9, result.stderr
    assert target.is_file()
    assert Path(f"{target}.wal").stat().st_size > 0

    reopened = MyceliumDB.open(target)
    try:
        assert "crash" in reopened
        assert reopened.get("crash")[1] == {"crash": True}
        assert reopened.verify()["ok"] is True
        assert reopened.verify()["wal_pending"] is True
    finally:
        reopened.close()

    with MyceliumDB.open(target) as settled:
        report = settled.verify()
        assert report["ok"] is True
        assert report["wal_pending"] is False
        assert report["snapshot"]["count"] == 5
