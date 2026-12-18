"""Bounded S5 reliability slice: fault injection, fuzz, and a short soak.

This is a slice, not the full 24-hour S5 gate. It exercises the WAL repair path,
snapshot and portable readers, atomic backup replace, the writer lock, restore
refusals, a deterministic fuzz pass, and a bounded put/get/search/delete soak.

    python -m experiments.reliability --soak-seconds 60
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import random
import struct
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mycelium import MyceliumDB  # noqa: E402
from mycelium.portable import read_snapshot  # noqa: E402
from mycelium.portable4 import SECTION_CODES, read_header  # noqa: E402
from mycelium.store.locking import DatabaseLockedError  # noqa: E402
from mycelium.store.wal import MAGIC  # noqa: E402
from experiments.rss import current_rss_mb, peak_rss_mb  # noqa: E402

DIM = 16


def _rss_mb() -> float:
    return current_rss_mb()


def _vector(seed: int) -> np.ndarray:
    return np.random.default_rng(seed).normal(size=DIM).astype(np.float32)


def _crash_writer(path: Path, count: int = 12) -> None:
    script = f"""
import os
import numpy as np
from mycelium import MyceliumDB
db = MyceliumDB({str(path)!r}, dim={DIM}, compact=True, fsync=False)
for i in range({count}):
    db.put(f"crash-{{i}}", np.full({DIM}, i, dtype=np.float32), {{"i": i}})
os._exit(0)
"""
    subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        check=True,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
    )


def _make_db(path: Path, count: int = 16) -> MyceliumDB:
    db = MyceliumDB(path, dim=DIM, compact=True, fsync=False, auto_flush=False)
    for i in range(count):
        db.put(f"k{i:03d}", _vector(i), {"i": i})
    db.flush()
    return db


def _scenario(name: str, function):
    started = time.perf_counter()
    try:
        detail = function()
        return {
            "name": name,
            "status": "pass",
            "detail": detail,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    except Exception as error:
        return {
            "name": name,
            "status": "fail",
            "detail": f"{type(error).__name__}: {error}",
            "traceback": traceback.format_exc(limit=3),
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        }


def scenario_wal_replay(root: Path):
    path = root / "crash.npz"
    _crash_writer(path, 12)
    assert Path(f"{path}.wal").exists()
    db = MyceliumDB(path, dim=DIM)
    try:
        keys = sorted(db.keys())
        assert len(keys) == 12, keys
        db.flush()
    finally:
        db.close()
    again = MyceliumDB(path, dim=DIM)
    try:
        assert len(again) == 12
    finally:
        again.close()
    return "12 WAL records replayed, flushed, and reopened"


def scenario_wal_torn_tail(root: Path):
    path = root / "torn.npz"
    _crash_writer(path, 12)
    wal = Path(f"{path}.wal")
    raw = wal.read_bytes()
    wal.write_bytes(raw[:-7])
    db = MyceliumDB(path, dim=DIM)
    try:
        repair = db.stats()["wal"]["repaired"]
        assert repair, db.stats()["wal"]
        assert db.verify()["ok"] is False
        assert db.acknowledge_repair()
        assert db.verify()["ok"] is True
        assert 11 <= len(db) <= 12
        db.flush()
    finally:
        db.close()
    return "torn tail repaired, verify failed closed until acknowledge, then passed"


def _corrupt_wal_frame(path: Path, frame_index: int = 0) -> Path:
    wal = Path(f"{path}.wal")
    raw = bytearray(wal.read_bytes())
    offset = len(MAGIC)
    for _ in range(frame_index):
        length = struct.unpack("<I", raw[offset : offset + 4])[0]
        offset += 8 + length
    length = struct.unpack("<I", raw[offset : offset + 4])[0]
    assert length
    raw[offset + 8 + length - 1] ^= 0x01
    wal.write_bytes(raw)
    return wal


def scenario_wal_checksum_rejected(root: Path):
    path = root / "checksum.npz"
    _make_db(path, 8).close()
    _crash_writer(path, 6)
    _corrupt_wal_frame(path, frame_index=3)

    db = MyceliumDB(path, dim=DIM)
    try:
        repair = db.stats()["wal"]["repaired"]
        assert repair and repair.get("reason") == "checksum", repair
        assert db.verify()["ok"] is False
        assert db.acknowledge_repair() == repair
        assert db.verify()["ok"] is True
    finally:
        db.close()
    return "checksum failure stopped replay, reported, and failed closed until acknowledged"


def scenario_readonly_wal_damage(root: Path):
    path = root / "readonly-damage.npz"
    _make_db(path, 8).close()
    _crash_writer(path, 6)
    wal = _corrupt_wal_frame(path, frame_index=3)
    before = wal.read_bytes()

    with MyceliumDB(path, dim=DIM, readonly=True) as db:
        repair = db.stats()["wal"]["repaired"]
        assert repair and repair.get("deferred") is True, repair
        assert repair.get("reason") == "checksum", repair
        assert db.verify()["ok"] is False
    assert wal.read_bytes() == before
    return "read-only open reported the damaged tail without truncating the log"


def scenario_failed_append_rolls_back(root: Path):
    import mycelium.store.wal as wal_module

    path = root / "append-failure.npz"
    db = MyceliumDB(path, dim=DIM, compact=False, auto_flush=False, fsync=True)
    try:
        db.put("seed", _vector(0))
        db.flush()
        wal = Path(f"{path}.wal")
        before = wal.stat().st_size
        real_fsync = wal_module.os.fsync
        calls = []

        def fail_once(fd):
            calls.append(fd)
            if len(calls) == 1:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_fsync(fd)

        with mock.patch.object(wal_module.os, "fsync", fail_once):
            try:
                db.put("unacked", _vector(1))
            except OSError:
                pass
            else:
                raise AssertionError("append did not report the fsync failure")
        assert "unacked" not in db
        assert wal.stat().st_size == before
    finally:
        db.close()

    reopened = MyceliumDB(path, dim=DIM)
    try:
        assert "unacked" not in reopened
    finally:
        reopened.close()
    return "fsync failure propagated and the unacknowledged frame was rolled back"


def scenario_snapshot_truncation(root: Path):
    path = root / "trunc.npz"
    db = _make_db(path)
    db.close()
    raw = path.read_bytes()
    path.write_bytes(raw[:-24])
    try:
        MyceliumDB(path, dim=DIM)
    except ValueError as error:
        assert "cannot read snapshot" in str(error)
        return f"ValueError: {error}"
    raise AssertionError("truncated snapshot opened")


def scenario_snapshot_bitflip(root: Path):
    path = root / "bitflip.npz"
    db = _make_db(path)
    db.close()
    raw = bytearray(path.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    path.write_bytes(bytes(raw))
    try:
        MyceliumDB(path, dim=DIM)
    except ValueError as error:
        assert "cannot read snapshot" in str(error)
        return f"ValueError: {error}"
    raise AssertionError("bit-flipped snapshot opened")


def _portable(root: Path, format_name: str) -> Path:
    path = root / f"portable-{format_name}.mycs"
    db = _make_db(root / f"source-{format_name}.npz")
    try:
        db.export_portable(path, format=format_name)
    finally:
        db.close()
    return path


def scenario_mycs3_truncation(root: Path):
    path = _portable(root, "mycs3")
    raw = path.read_bytes()
    path.write_bytes(raw[: len(raw) // 2])
    try:
        read_snapshot(path)
    except ValueError as error:
        return f"ValueError: {error}"
    raise AssertionError("truncated MYCS3 opened")


def scenario_mycs3_checksum(root: Path):
    path = _portable(root, "mycs3")
    raw = bytearray(path.read_bytes())
    raw[-1] ^= 0x01
    path.write_bytes(bytes(raw))
    try:
        read_snapshot(path)
    except ValueError as error:
        assert "checksum" in str(error)
        return f"ValueError: {error}"
    raise AssertionError("checksum-tampered MYCS3 opened")


def scenario_mycs4_section_crc(root: Path):
    path = _portable(root, "mycs4")
    header = read_header(path)
    section = header.section(SECTION_CODES)
    raw = bytearray(path.read_bytes())
    raw[section.offset + section.length // 2] ^= 0x01
    path.write_bytes(bytes(raw))
    try:
        read_snapshot(path)
    except ValueError as error:
        return f"ValueError: {error}"
    raise AssertionError("CRC-tampered MYCS4 opened")


def scenario_atomic_backup_failure(root: Path):
    path = root / "backup-source.npz"
    target = root / "backup-target.npz"
    db = _make_db(path)
    try:
        target.write_bytes(b"old")
        real_replace = os.replace

        def replace(source, destination):
            if Path(destination) == target:
                raise OSError("injected")
            return real_replace(source, destination)

        with mock.patch("mycelium.db.os.replace", side_effect=replace):
            try:
                db.backup(target)
            except OSError as error:
                assert "injected" in str(error)
            else:
                raise AssertionError("injected replace did not fail")
        assert target.read_bytes() == b"old"
        assert not list(root.glob(".backup-target.npz.tmp-*"))
        assert db.verify()["ok"] is True
    finally:
        db.close()
    return "failed replace left the old target and no temporary file"


def scenario_second_writer(root: Path):
    path = root / "locked.npz"
    first = _make_db(path)
    try:
        try:
            MyceliumDB(path, dim=DIM)
        except DatabaseLockedError as error:
            detail = str(error)
        else:
            raise AssertionError("second writer acquired the lock")
    finally:
        first.close()
    reopened = MyceliumDB(path, dim=DIM)
    reopened.close()
    return f"second writer rejected: {detail}; reopen after close passed"


def scenario_shared_readers(root: Path):
    path = root / "shared-readers.npz"
    _make_db(path, count=16).close()
    readers = [MyceliumDB(path, dim=DIM, readonly=True) for _ in range(2)]
    try:
        for reader in readers:
            assert reader.get("k000")[0].shape == (DIM,)
            assert len(reader.search(_vector(0), k=3)) == 3
            assert len(reader.scan(limit=5).items) == 5
    finally:
        for reader in readers:
            reader.close()
    return "two read-only readers held the shared sidecar lock together"


def scenario_writer_blocks_reader(root: Path):
    path = root / "writer-blocks-reader.npz"
    writer = _make_db(path, count=8)
    try:
        try:
            MyceliumDB(path, dim=DIM, readonly=True)
        except DatabaseLockedError:
            pass
        else:
            raise AssertionError("read-only open bypassed the writer lock")
    finally:
        writer.close()
    reader = MyceliumDB(path, dim=DIM, readonly=True)
    try:
        assert len(reader) == 8
    finally:
        reader.close()
    return "reader is rejected while the writer lock is held, then opens after close"


def scenario_snapshot_flush_failure(root: Path):
    import mycelium.store.kv as kv_module

    path = root / "flush-failure.npz"
    db = MyceliumDB(path, dim=DIM, auto_flush=False, fsync=False)
    try:
        db.put("seed", _vector(0))
        db.flush()
        before = path.read_bytes()
        real_replace = kv_module.os.replace

        def fail_replace(source, destination):
            if Path(destination) == path:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_replace(source, destination)

        with mock.patch.object(kv_module.os, "replace", fail_replace):
            db.put("unacked", _vector(1))
            try:
                db.flush()
            except OSError:
                pass
            else:
                raise AssertionError("snapshot flush did not report ENOSPC")
        assert path.read_bytes() == before
        assert not (root / "flush-failure.npz.tmp").exists()
    finally:
        db.close()
    return "snapshot replace failure left the previous snapshot intact"


def scenario_snapshot_fsync_failure(root: Path):
    import mycelium.store.kv as kv_module

    path = root / "snapshot-fsync.npz"
    db = MyceliumDB(path, dim=DIM, auto_flush=False, fsync=True)
    try:
        db.put("seed", _vector(0))
        db.flush()
        before = path.read_bytes()
        db.put("unacked", _vector(1))
        real_fsync = kv_module.os.fsync
        calls = []

        def fail_once(fd):
            calls.append(fd)
            if len(calls) == 1:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_fsync(fd)

        with mock.patch.object(kv_module.os, "fsync", fail_once):
            try:
                db.flush()
            except OSError:
                pass
            else:
                raise AssertionError("snapshot fsync did not report ENOSPC")
        assert path.read_bytes() == before
        assert not (root / "snapshot-fsync.npz.tmp").exists()
    finally:
        db.close()
    return "snapshot fsync failure left the previous snapshot and no temporary file"


def scenario_backup_fsync_failure(root: Path):
    import mycelium.db as db_module

    path = root / "backup-fsync-source.npz"
    target = root / "backup-fsync-target.npz"
    db = _make_db(path)
    try:
        target.write_bytes(b"old")
        real_fsync = db_module.os.fsync
        calls = []

        def fail_once(fd):
            calls.append(fd)
            if len(calls) == 1:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_fsync(fd)

        with mock.patch.object(db_module.os, "fsync", fail_once):
            try:
                db.backup(target)
            except OSError:
                pass
            else:
                raise AssertionError("backup fsync did not report ENOSPC")
        assert target.read_bytes() == b"old"
        assert not list(root.glob(".backup-fsync-target.npz.tmp-*"))
        assert db.verify()["ok"] is True
    finally:
        db.close()
    return "backup fsync failure left the old target and no temporary file"


def scenario_readonly_media(root: Path):
    if os.name == "nt":
        return "read-only media check is skipped on Windows"
    source = root / "readonly-source.npz"
    directory = root / "readonly-media"
    directory.mkdir()
    db = _make_db(source)
    try:
        os.chmod(directory, 0o500)
        try:
            try:
                db.store.flush(directory / "snapshot.npz")
            except OSError as error:
                assert isinstance(error, PermissionError), type(error)
            else:
                raise AssertionError("flush wrote to read-only media")
        finally:
            os.chmod(directory, 0o700)
        assert not list(directory.iterdir())
    finally:
        db.close()
    return "read-only media rejected the flush and left no temporary file"


def scenario_shard_manifest_failure(root: Path):
    import mycelium.store.sharding as sharding_module

    directory = root / "sharded-manifest"
    db = sharding_module.ShardedDB(
        directory, dim=DIM, shards=4, auto_flush=False
    )
    try:
        for index in range(8):
            db.put(f"shard-{index:02d}", _vector(index))
        db.flush()
        before_manifest = (directory / "manifest.json").read_bytes()
        before_files = {item.name for item in directory.iterdir()}
        db.put("shard-extra", _vector(99))

        real_replace = sharding_module.os.replace

        def fail_manifest(source, destination):
            if Path(destination) == directory / "manifest.json":
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_replace(source, destination)

        with mock.patch.object(sharding_module.os, "replace", fail_manifest):
            try:
                db.flush()
            except OSError:
                pass
            else:
                raise AssertionError("manifest replace did not report ENOSPC")
        assert (directory / "manifest.json").read_bytes() == before_manifest
        assert {item.name for item in directory.iterdir()} == before_files
    finally:
        db._closed = True
        db._shutdown_pools()
        lock = db._lock
        db._lock = None
        if lock is not None:
            lock.release()

    reopened = sharding_module.ShardedDB(directory, dim=DIM)
    try:
        assert len(reopened) == 9
        assert "shard-extra" in reopened
        assert reopened.stats()["distribution"] == [3, 3, 2, 1]
    finally:
        reopened.close()
    return "failed manifest commit kept the previous generation and replayed its WAL"


def scenario_reader_blocks_writer(root: Path):
    path = root / "reader-blocks-writer.npz"
    _make_db(path, count=8).close()
    reader = MyceliumDB(path, dim=DIM, readonly=True)
    try:
        try:
            MyceliumDB(path, dim=DIM)
        except DatabaseLockedError:
            pass
        else:
            raise AssertionError("writer acquired the lock while a reader held it")
    finally:
        reader.close()
    writer = MyceliumDB(path, dim=DIM)
    try:
        assert len(writer) == 8
    finally:
        writer.close()
    return "writer is rejected while a read-only reader holds the lock, then opens after close"


def scenario_restore_after_failed_backup(root: Path):
    import mycelium.db as db_module

    source = root / "restore-after-failure-source.npz"
    good = root / "restore-after-failure-good.npz"
    bad = root / "restore-after-failure-bad.npz"
    target = root / "restore-after-failure-target.npz"
    db = _make_db(source)
    try:
        db.backup(good)

        def fail_once(fd):
            raise OSError(errno.ENOSPC, "No space left on device")

        with mock.patch.object(db_module.os, "fsync", fail_once):
            try:
                db.backup(bad)
            except OSError:
                pass
            else:
                raise AssertionError("failed backup did not report ENOSPC")
        assert not bad.exists()
    finally:
        db.close()

    restored = MyceliumDB.restore(good, target)
    try:
        assert len(restored) == 16
        assert restored.verify()["ok"] is True
    finally:
        restored.close()
    return "a failed backup left the good backup restorable"


def scenario_restore_stale_wal(root: Path):
    source = root / "restore-source.npz"
    backup = root / "restore-backup.npz"
    target = root / "restore-target.npz"
    db = _make_db(source)
    try:
        db.backup(backup)
    finally:
        db.close()
    Path(f"{backup}.wal").write_bytes(b"stale")
    try:
        MyceliumDB.restore(backup, target)
    except RuntimeError as error:
        assert "unflushed WAL" in str(error)
        return f"RuntimeError: {error}"
    raise AssertionError("restore accepted a backup with a stale WAL")


def scenario_restore_corrupt(root: Path):
    source = root / "corrupt-source.npz"
    backup = root / "corrupt-backup.npz"
    target = root / "corrupt-target.npz"
    db = _make_db(source)
    try:
        db.backup(backup)
    finally:
        db.close()
    raw = bytearray(backup.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    backup.write_bytes(bytes(raw))
    try:
        MyceliumDB.restore(backup, target)
    except ValueError as error:
        assert "not a readable" in str(error)
        return f"ValueError: {error}"
    raise AssertionError("restore accepted a corrupt backup")


def _fuzz_reader(path: Path, reader, iterations: int, rng: random.Random) -> dict:
    raw = path.read_bytes()
    accepted = rejected = crashes = 0
    samples = []
    accepted_samples = []
    for index in range(iterations):
        if index % 2:
            cut = rng.randrange(1, len(raw))
            data = raw[:cut]
            kind = f"truncate at {cut}"
        else:
            data = bytearray(raw)
            positions = []
            for _ in range(rng.randint(1, 4)):
                position = rng.randrange(len(data))
                data[position] ^= rng.randrange(1, 256)
                positions.append(position)
            data = bytes(data)
            kind = f"mutate at {positions}"
        candidate = path.with_name(f".fuzz-{index}.bin")
        candidate.write_bytes(data)
        try:
            reader(candidate)
            accepted += 1
            if len(accepted_samples) < 3:
                accepted_samples.append(kind)
        except ValueError:
            rejected += 1
        except Exception as error:  # noqa: BLE001 - classify, do not hide
            crashes += 1
            if len(samples) < 3:
                samples.append(f"{kind}: {type(error).__name__}: {error}")
        finally:
            candidate.unlink(missing_ok=True)
    return {
        "iterations": iterations,
        "accepted": accepted,
        "rejected": rejected,
        "non_value_errors": crashes,
        "samples": samples,
        "accepted_samples": accepted_samples,
    }


def _fuzz_wal(root: Path, iterations: int, rng: random.Random) -> dict:
    base = root / "fuzz-wal.npz"
    _crash_writer(base, 8)
    wal = Path(f"{base}.wal")
    raw = wal.read_bytes()
    accepted = rejected = crashes = 0
    accepted_empty = accepted_with_records = accepted_with_repair = 0
    samples = []
    for index in range(iterations):
        if index % 2:
            data = raw[: rng.randrange(1, len(raw))]
        else:
            data = bytearray(raw)
            for _ in range(rng.randint(1, 3)):
                data[rng.randrange(len(data))] ^= rng.randrange(1, 256)
            data = bytes(data)
        candidate = root / f"fuzz-wal-{index}.npz"
        Path(f"{candidate}.wal").write_bytes(data)
        try:
            db = MyceliumDB(candidate, dim=DIM)
            try:
                count = len(db)
                repaired = bool(db.stats()["wal"]["repaired"])
                db.verify()
            finally:
                db.close()
            accepted += 1
            if count:
                accepted_with_records += 1
            else:
                accepted_empty += 1
            if repaired:
                accepted_with_repair += 1
        except ValueError:
            rejected += 1
        except Exception as error:  # noqa: BLE001
            crashes += 1
            if len(samples) < 3:
                samples.append(f"{type(error).__name__}: {error}")
    return {
        "iterations": iterations,
        "accepted": accepted,
        "accepted_empty": accepted_empty,
        "accepted_with_records": accepted_with_records,
        "accepted_with_repair": accepted_with_repair,
        "rejected": rejected,
        "non_value_errors": crashes,
        "samples": samples,
    }


def _window(
    soak_started: float,
    window_started: float,
    cycles: int,
    operations: int,
    latencies: list,
) -> dict:
    return {
        "start_s": round(window_started - soak_started, 1),
        "cycles": cycles,
        "operations": operations,
        "p50_ms": round(float(np.percentile(latencies, 50)), 3) if latencies else None,
        "p99_ms": round(float(np.percentile(latencies, 99)), 3) if latencies else None,
        "rss_mb": _rss_mb(),
    }


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _fresh_state(seconds: float) -> dict:
    return {
        "schema": "mycelium-soak-state@1",
        "target_seconds": float(seconds),
        "cumulative_seconds": 0.0,
        "cycles": 0,
        "operations": 0,
        "errors": [],
        "rss_samples": [],
        "windows": [],
        "wal_repairs": [],
        "segments": [],
        "rss_peak_mb": 0.0,
        "started_at": _now(),
        "started_epoch": time.time(),
        "updated_at": _now(),
        "last_checkpoint": None,
    }


def _load_state(path: Path | None) -> dict:
    if path is None or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != "mycelium-soak-state@1":
        raise ValueError(f"unrecognized soak state: {path}")
    data.setdefault("started_epoch", time.time())
    return data


def _load_latencies(path: Path | None) -> list:
    if path is None or not path.exists():
        return []
    return [float(value) for value in np.load(path).tolist()]


def _save_state(state: dict, state_path: Path | None, latency_path: Path | None, latencies: list) -> None:
    state["updated_at"] = _now()
    if state_path is not None:
        temporary = Path(str(state_path) + ".tmp")
        temporary.write_text(
            json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        os.replace(temporary, state_path)
    if latency_path is not None:
        temporary = Path(str(latency_path) + ".tmp.npy")
        np.save(temporary, np.asarray(latencies, dtype=np.float32))
        os.replace(temporary, latency_path)


def _update_state(
    state: dict,
    *,
    cumulative_seconds: float,
    cycles: int,
    operations: int,
    rss_peak_mb: float,
) -> None:
    state.update(
        {
            "cumulative_seconds": round(cumulative_seconds, 3),
            "cycles": cycles,
            "operations": operations,
            "rss_peak_mb": rss_peak_mb,
        }
    )


def _soak(
    root: Path,
    seconds: float,
    rng: np.random.Generator,
    rss_interval: float = 5.0,
    max_rss_mb: float = 0.0,
    window_seconds: float = 60.0,
    *,
    state: dict | None = None,
    state_path: Path | None = None,
    latency_path: Path | None = None,
    checkpoint_interval: float = 30.0,
    retain_cycles: int = 0,
    segment_seconds: float = 0.0,
) -> dict:
    if retain_cycles < 0:
        raise ValueError("retain_cycles must not be negative")
    state = state if state is not None else _fresh_state(seconds)
    state["target_seconds"] = float(seconds)
    cycles = int(state.get("cycles", 0))
    operations = int(state.get("operations", 0))
    cumulative = float(state.get("cumulative_seconds", 0.0))
    errors = state.setdefault("errors", [])
    rss_samples = state.setdefault("rss_samples", [])
    windows = state.setdefault("windows", [])
    wal_repairs = state.setdefault("wal_repairs", [])
    segments = state.setdefault("segments", [])
    resumed = bool(cycles > 0 or segments)
    last = state.get("last_checkpoint")
    covered_cycles = sum(int(row.get("cycles", 0)) for row in segments)
    if last and int(last.get("cycles", 0)) > covered_cycles:
        covered_operations = sum(int(row.get("operations", 0)) for row in segments)
        covered_seconds = sum(float(row.get("seconds", 0.0)) for row in segments)
        segments.append(
            {
                "started_at": segments[-1]["ended_at"]
                if segments
                else state.get("started_at", last.get("at")),
                "ended_at": last.get("at"),
                "seconds": round(
                    float(last.get("cumulative_seconds", 0.0)) - covered_seconds, 3
                ),
                "cycles": int(last.get("cycles", 0)) - covered_cycles,
                "operations": int(last.get("operations", 0)) - covered_operations,
                "reason": "unclean",
            }
        )
    rss_peak = float(state.get("rss_peak_mb", 0.0) or 0.0)
    latencies = _load_latencies(latency_path)

    path = root / "soak.npz"
    db = MyceliumDB(path, dim=DIM, compact=True, fsync=False, auto_flush=False)
    repaired = (db.stats().get("wal") or {}).get("repaired")
    if repaired and not repaired.get("acknowledged"):
        wal_repairs.append({**repaired, "at": _now()})
        db.acknowledge_repair()

    rss_start = rss_samples[0]["rss_mb"] if rss_samples else _rss_mb()
    rss_peak = max(rss_peak, rss_start)
    segment_started = time.monotonic()
    segment_started_at = _now()
    segment_cycles_start = cycles
    segment_operations_start = operations
    window_started = segment_started
    window_latencies = []
    window_cycles = 0
    window_operations = 0
    rss_budget_exceeded = False
    reason = "complete"
    last_checkpoint = segment_started
    # Windows stay on the cumulative clock across resumed segments.
    window_origin = segment_started - cumulative
    rss_samples.append({"s": round(cumulative, 1), "rss_mb": _rss_mb()})
    rss_peak = max(rss_peak, rss_samples[-1]["rss_mb"])
    verdict = None
    try:
        while True:
            active = cumulative + (time.monotonic() - segment_started)
            if cycles > 0 and (seconds <= 0 or active >= seconds):
                break
            if (
                segment_seconds > 0
                and time.monotonic() - segment_started >= segment_seconds
            ):
                reason = "segment"
                break
            if max_rss_mb and _rss_mb() > max_rss_mb:
                rss_budget_exceeded = True
                reason = "rss_budget"
                errors.append(
                    f"RSS budget exceeded: {_rss_mb():.1f} MB > {max_rss_mb:.1f} MB"
                )
                break
            now = time.monotonic()
            active = cumulative + (now - segment_started)
            if rss_interval > 0 and active >= len(rss_samples) * rss_interval:
                sample = {"s": round(active, 1), "rss_mb": _rss_mb()}
                rss_samples.append(sample)
                rss_peak = max(rss_peak, sample["rss_mb"])
            cycle_operations = operations
            cycle_started = time.perf_counter()
            for offset in range(20):
                key = f"cycle-{cycles}-{offset}"
                db.put(key, _vector(cycles * 100 + offset), {"cycle": cycles})
                operations += 1
            for offset in range(50):
                db.get(f"cycle-{cycles}-{offset % 20}")
                operations += 1
            db.search(_vector(cycles), k=5)
            operations += 1
            for offset in range(5):
                db.delete(f"cycle-{cycles}-{offset}")
                operations += 1
            if cycles % 5 == 0:
                db.flush()
                db.verify()
                db.backup(root / "soak-backup.npz")
                operations += 2
            if cycles % 10 == 9:
                db.flush()
                db.backup(root / "soak-backup.npz")
                restored = MyceliumDB.restore(
                    root / "soak-backup.npz", root / "soak-restore.npz", overwrite=True
                )
                try:
                    assert len(restored) == len(db)
                finally:
                    restored.close()
                operations += 1
            elapsed = (time.perf_counter() - cycle_started) * 1000
            latencies.append(elapsed)
            window_latencies.append(elapsed)
            cycles += 1
            window_cycles += 1
            if retain_cycles and cycles > retain_cycles:
                old = cycles - retain_cycles - 1
                if old >= 0:
                    keys = [f"cycle-{old}-{offset}" for offset in range(20)]
                    db.delete_many(keys)
                    operations += len(keys)
            window_operations += operations - cycle_operations
            if window_seconds > 0 and time.monotonic() - window_started >= window_seconds:
                windows.append(
                    _window(
                        window_origin,
                        window_started,
                        window_cycles,
                        window_operations,
                        window_latencies,
                    )
                )
                window_started = time.monotonic()
                window_latencies = []
                window_cycles = 0
                window_operations = 0
            if (
                checkpoint_interval > 0
                and time.monotonic() - last_checkpoint >= checkpoint_interval
            ):
                if window_cycles:
                    windows.append(
                        _window(
                            window_origin,
                            window_started,
                            window_cycles,
                            window_operations,
                            window_latencies,
                        )
                    )
                    window_started = time.monotonic()
                    window_latencies = []
                    window_cycles = 0
                    window_operations = 0
                active = cumulative + (time.monotonic() - segment_started)
                state["last_checkpoint"] = {
                    "at": _now(),
                    "cumulative_seconds": round(active, 3),
                    "cycles": cycles,
                    "operations": operations,
                }
                _update_state(
                    state,
                    cumulative_seconds=active,
                    cycles=cycles,
                    operations=operations,
                    rss_peak_mb=rss_peak,
                )
                _save_state(state, state_path, latency_path, latencies)
                last_checkpoint = time.monotonic()
        db.flush()
        verdict = db.verify()
    except KeyboardInterrupt:
        reason = "interrupted"
    except Exception as error:  # noqa: BLE001
        reason = "error"
        errors.append(f"{type(error).__name__}: {error}")
        verdict = None
    finally:
        segment_elapsed = time.monotonic() - segment_started
        cumulative += segment_elapsed
        if window_cycles:
            windows.append(
                _window(
                    window_origin,
                    window_started,
                    window_cycles,
                    window_operations,
                    window_latencies,
                )
            )
        rss_end = _rss_mb()
        rss_samples.append({"s": round(cumulative, 1), "rss_mb": rss_end})
        rss_peak = max(rss_peak, rss_end)
        target_reached = seconds <= 0 or cumulative >= seconds
        if reason == "complete" and (errors or not target_reached):
            reason = "error" if errors else "incomplete"
        segments.append(
            {
                "started_at": segment_started_at,
                "ended_at": _now(),
                "seconds": round(segment_elapsed, 3),
                "cycles": cycles - segment_cycles_start,
                "operations": operations - segment_operations_start,
                "reason": reason,
            }
        )
        state["last_checkpoint"] = {
            "at": _now(),
            "cumulative_seconds": round(cumulative, 3),
            "cycles": cycles,
            "operations": operations,
        }
        _update_state(
            state,
            cumulative_seconds=cumulative,
            cycles=cycles,
            operations=operations,
            rss_peak_mb=rss_peak,
        )
        _save_state(state, state_path, latency_path, latencies)
        db.close()
    peak = max(rss_peak, peak_rss_mb())
    complete = reason == "complete"
    wall_seconds = round(
        time.time() - float(state.get("started_epoch", time.time())), 3
    )
    return {
        "seconds": seconds,
        "target_seconds": float(seconds),
        "cumulative_seconds": round(cumulative, 3),
        "wall_seconds": wall_seconds,
        "complete": complete,
        "reason": reason,
        "resumed": resumed,
        "cycles": cycles,
        "operations": operations,
        "errors": errors,
        "rss_budget_exceeded": rss_budget_exceeded,
        "verify_ok": bool(verdict and verdict.get("ok")),
        "p50_ms": round(float(np.percentile(latencies, 50)), 3) if latencies else None,
        "p99_ms": round(float(np.percentile(latencies, 99)), 3) if latencies else None,
        "rss_start_mb": rss_start,
        "rss_end_mb": rss_end,
        "rss_growth_mb": round(rss_end - rss_start, 1),
        "rss_max_mb": max(sample["rss_mb"] for sample in rss_samples),
        "rss_peak_mb": peak,
        "rss_samples": rss_samples,
        "windows": windows,
        "segments": segments,
        "wal_repairs": wal_repairs,
        "retain_cycles": retain_cycles,
        "wal_bytes": Path(f"{path}.wal").stat().st_size
        if Path(f"{path}.wal").exists()
        else 0,
        "snapshot_bytes": path.stat().st_size if path.exists() else 0,
    }


def _run_soak_only(args) -> dict:
    started = time.perf_counter()
    soak_dir = getattr(args, "soak_dir", None)
    resume = bool(getattr(args, "resume", False))
    if resume and not soak_dir:
        raise ValueError("--resume requires --soak-dir")
    if soak_dir:
        root = Path(soak_dir)
        root.mkdir(parents=True, exist_ok=True)
        context = None
    else:
        context = tempfile.TemporaryDirectory(prefix="mycelium-soak-")
        root = Path(context.name)
    state_path = root / "soak-state.json" if soak_dir else None
    latency_path = root / "soak-latencies.npy" if soak_dir else None
    try:
        state = _load_state(state_path) if resume else {}
        soak = _soak(
            root,
            float(getattr(args, "soak_seconds", 10.0)),
            np.random.default_rng(int(getattr(args, "seed", 5))),
            rss_interval=float(getattr(args, "rss_interval", 5.0)),
            max_rss_mb=float(getattr(args, "max_rss_mb", 0.0) or 0.0),
            window_seconds=float(getattr(args, "window_seconds", 60.0)),
            state=state or None,
            state_path=state_path,
            latency_path=latency_path,
            checkpoint_interval=float(
                getattr(args, "checkpoint_interval", 30.0)
            ),
            retain_cycles=int(getattr(args, "retain_cycles", 0) or 0),
            segment_seconds=float(getattr(args, "segment_seconds", 0.0) or 0.0),
        )
        return {
            "schema": "mycelium-soak@1",
            "generated": _now(),
            "python": sys.version.split()[0],
            "soak": soak,
            "summary": {
                "cycles": soak["cycles"],
                "operations": soak["operations"],
                "soak_errors": len(soak["errors"]),
                "cumulative_seconds": soak["cumulative_seconds"],
                "target_seconds": soak["target_seconds"],
                "complete": soak["complete"],
                "reason": soak["reason"],
                "segments": len(soak["segments"]),
                "wal_repairs": len(soak["wal_repairs"]),
                "elapsed_s": round(time.perf_counter() - started, 3),
            },
        }
    finally:
        if context is not None:
            context.cleanup()


def run(args) -> dict:
    if bool(getattr(args, "soak_only", False)) or bool(getattr(args, "resume", False)):
        return _run_soak_only(args)
    started = time.perf_counter()
    rng = random.Random(args.seed)
    with tempfile.TemporaryDirectory(prefix="mycelium-s5-") as temporary:
        root = Path(temporary)
        scenarios = [
            _scenario("wal_replay_after_crash", lambda: scenario_wal_replay(root)),
            _scenario("wal_torn_tail_repair", lambda: scenario_wal_torn_tail(root)),
            _scenario("wal_checksum_rejected", lambda: scenario_wal_checksum_rejected(root)),
            _scenario("readonly_wal_damage_reported", lambda: scenario_readonly_wal_damage(root)),
            _scenario("failed_append_rolls_back", lambda: scenario_failed_append_rolls_back(root)),
            _scenario("snapshot_truncation_rejected", lambda: scenario_snapshot_truncation(root)),
            _scenario("snapshot_bitflip_rejected", lambda: scenario_snapshot_bitflip(root)),
            _scenario("mycs3_truncation_rejected", lambda: scenario_mycs3_truncation(root)),
            _scenario("mycs3_checksum_rejected", lambda: scenario_mycs3_checksum(root)),
            _scenario("mycs4_section_crc_rejected", lambda: scenario_mycs4_section_crc(root)),
            _scenario("atomic_backup_failure", lambda: scenario_atomic_backup_failure(root)),
            _scenario("second_writer_rejected", lambda: scenario_second_writer(root)),
            _scenario(
                "shared_readers",
                lambda: scenario_shared_readers(root),
            ),
            _scenario(
                "writer_blocks_reader",
                lambda: scenario_writer_blocks_reader(root),
            ),
            _scenario(
                "snapshot_flush_failure",
                lambda: scenario_snapshot_flush_failure(root),
            ),
            _scenario(
                "snapshot_fsync_failure",
                lambda: scenario_snapshot_fsync_failure(root),
            ),
            _scenario(
                "backup_fsync_failure",
                lambda: scenario_backup_fsync_failure(root),
            ),
            _scenario("readonly_media", lambda: scenario_readonly_media(root)),
            _scenario(
                "shard_manifest_failure",
                lambda: scenario_shard_manifest_failure(root),
            ),
            _scenario(
                "reader_blocks_writer",
                lambda: scenario_reader_blocks_writer(root),
            ),
            _scenario(
                "restore_after_failed_backup",
                lambda: scenario_restore_after_failed_backup(root),
            ),
            _scenario("restore_stale_wal_refused", lambda: scenario_restore_stale_wal(root)),
            _scenario("restore_corrupt_refused", lambda: scenario_restore_corrupt(root)),
        ]
        mycs3 = _portable(root, "mycs3")
        mycs4 = _portable(root, "mycs4")
        fuzz = {
            "seed": args.seed,
            "mycs3": _fuzz_reader(mycs3, read_snapshot, args.fuzz_iterations, rng),
            "mycs4": _fuzz_reader(mycs4, read_snapshot, args.fuzz_iterations, rng),
            "wal": _fuzz_wal(root, args.fuzz_iterations, rng),
        }
        soak = _soak(
            root,
            args.soak_seconds,
            np.random.default_rng(args.seed),
            rss_interval=float(getattr(args, "rss_interval", 5.0)),
            max_rss_mb=float(getattr(args, "max_rss_mb", 0.0) or 0.0),
            window_seconds=float(getattr(args, "window_seconds", 60.0)),
            checkpoint_interval=float(
                getattr(args, "checkpoint_interval", 30.0)
            ),
            retain_cycles=int(getattr(args, "retain_cycles", 0) or 0),
        )
    failed = [row["name"] for row in scenarios if row["status"] != "pass"]
    non_value = sum(
        item["non_value_errors"]
        for item in (fuzz["mycs3"], fuzz["mycs4"], fuzz["wal"])
    )
    return {
        "schema": "mycelium-reliability@1",
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": sys.version.split()[0],
        "scenarios": scenarios,
        "fuzz": fuzz,
        "soak": soak,
        "summary": {
            "scenarios": len(scenarios),
            "failed": len(failed),
            "failed_names": failed,
            "fuzz_non_value_errors": non_value,
            "soak_errors": len(soak["errors"]),
            "elapsed_s": round(time.perf_counter() - started, 3),
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--soak-seconds", type=float, default=10.0)
    parser.add_argument("--rss-interval", type=float, default=5.0)
    parser.add_argument("--max-rss-mb", type=float, default=0.0)
    parser.add_argument("--window-seconds", type=float, default=60.0)
    parser.add_argument("--fuzz-iterations", type=int, default=100)
    parser.add_argument("--seed", type=int, default=5)
    parser.add_argument("--soak-only", action="store_true")
    parser.add_argument("--soak-dir")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--checkpoint-interval", type=float, default=30.0)
    parser.add_argument("--retain-cycles", type=int, default=0)
    parser.add_argument("--segment-seconds", type=float, default=0.0)
    parser.add_argument("--out", default="labs/data/s5_reliability.json")
    args = parser.parse_args(argv)
    if args.resume or args.soak_dir or args.segment_seconds:
        args.soak_only = True
    if args.soak_seconds > 3600 and not args.retain_cycles:
        print(
            "warning: a long soak without --retain-cycles grows the key space; "
            "use --retain-cycles 100"
        )
    result = run(args)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = result["summary"]
    if "scenarios" in summary:
        print(
            f"{summary['scenarios']} scenarios, {summary['failed']} failed; "
            f"{summary['fuzz_non_value_errors']} fuzz non-ValueError; "
            f"{summary['soak_errors']} soak errors; {summary['elapsed_s']}s"
        )
        ok = (
            not summary["failed"]
            and not summary["fuzz_non_value_errors"]
            and not summary["soak_errors"]
        )
    else:
        print(
            f"soak {summary['cycles']} cycles, {summary['operations']} ops, "
            f"{summary['cumulative_seconds']}s/{summary['target_seconds']}s, "
            f"{summary['soak_errors']} errors, {summary['segments']} segment(s), "
            f"{summary['wal_repairs']} WAL repair(s), "
            f"complete={summary['complete']}, reason={summary['reason']}"
        )
        ok = summary["soak_errors"] == 0 and (
            summary["complete"] or summary["reason"] == "segment"
        )
    print(f"wrote {out}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
