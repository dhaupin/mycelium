"""G5: a checkpoint is a snapshot copy at a tick; restore opens it."""

import pytest

from mycelium import MyceliumDB, World, WorldError, digest


def _db(tmp_path):
    return MyceliumDB.open(
        tmp_path / "world.npz",
        dim=4,
        compact=True,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def _record(world, count):
    for tick in range(count):
        world.record_tick(tick, digest({"n": tick}))


def test_checkpoint_and_restore_verify_the_same_chain(tmp_path):
    db = _db(tmp_path)
    path = tmp_path / "ckpt.mycs"
    try:
        world = World.create(db, "loam", seed=7)
        _record(world, 250)
        manifest = world.checkpoint(path)
        assert manifest["tick"] == 249
        assert manifest["hash"] == world.tick(249)["hash"]
        assert path.is_file()
        assert [row["tick"] for row in world.checkpoints()] == [249]
    finally:
        db.close()

    restored = World.restore(path, "loam")
    try:
        assert restored.head_tick == 249
        assert restored.verify() == {"world": "loam", "ticks": 250, "ok": True}
        assert restored.tick(249)["hash"] == restored.head_hash
    finally:
        restored.db.close()


def test_checkpoint_of_a_missing_tick_is_refused(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "loam", seed=7)
        _record(world, 3)
        with pytest.raises(WorldError) as caught:
            world.checkpoint(tmp_path / "bad.mycs", tick=9)
        assert caught.value.tick == 9
    finally:
        db.close()


def test_retention_keeps_the_newest_and_deletes_files(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "loam", seed=7)
        _record(world, 200)
        paths = [tmp_path / f"ckpt-{tick}.mycs" for tick in (0, 50, 100, 150)]
        for tick, path in zip((0, 50, 100, 150), paths):
            world.checkpoint(path, tick=tick)
        assert [row["tick"] for row in world.checkpoints()] == [0, 50, 100, 150]
        assert world.retain_checkpoints(keep=2) == 2
        assert [row["tick"] for row in world.checkpoints()] == [100, 150]
        assert not paths[0].exists() and not paths[1].exists()
        assert paths[2].exists() and paths[3].exists()
    finally:
        db.close()


def test_checkpoint_can_be_a_mycs4_pack(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "loam", seed=7)
        _record(world, 20)
        path = tmp_path / "range.mycs"
        manifest = world.checkpoint(path, format="mycs4")
        assert manifest["tick"] == 19
        assert path.read_bytes()[:6] == b"MYCS4\n"
        restored = World.restore(path, "loam")
        try:
            assert restored.head_tick == 19
            assert restored.verify()["ok"] is True
        finally:
            restored.db.close()
    finally:
        db.close()
