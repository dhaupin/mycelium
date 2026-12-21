"""G1: the hash-chained tick ledger (create, record, verify, replay)."""

import pytest

from mycelium import MyceliumDB, World, WorldError, digest


def _db(tmp_path):
    return MyceliumDB.open(
        tmp_path / "world.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def _state(tick, actions=()):
    return digest({"tick": tick, "actions": list(actions)})


def test_thousand_ticks_verify_and_one_frame_each(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "loam", seed=7)
        calls = []
        original = db.write_batch
        db.write_batch = lambda operations: calls.append(len(operations)) or original(
            operations
        )
        for tick in range(1000):
            actions = (
                [{"actor": "a%d" % (tick % 4), "op": "move", "args": {"x": tick}}]
                if tick % 2
                else []
            )
            world.record_tick(tick, _state(tick, actions), actions)
        assert len(calls) == 1000
        assert calls[0] == 2
        assert calls[1] == 3
        assert world.verify() == {"world": "loam", "ticks": 1000, "ok": True}
        assert world.head_tick == 999
        assert world.tick(999)["hash"] == world.head_hash
        assert world.tick(0)["prev_hash"] == "0" * 64
        assert world.tick(1)["prev_hash"] == world.tick(0)["hash"]
        assert world.actions(1) == [{"actor": "a1", "op": "move", "args": {"x": 1}}]
        assert world.actions(0) == []
    finally:
        db.close()


def test_same_tick_same_state_is_idempotent_and_conflict_fails(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        first = world.record_tick(0, _state(0))
        count = len(db)
        assert world.record_tick(0, _state(0)) == first
        assert len(db) == count
        with pytest.raises(WorldError) as caught:
            world.record_tick(0, _state(0, [{"op": "conflict"}]))
        assert caught.value.tick == 0
    finally:
        db.close()


def test_out_of_order_tick_is_refused(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        world.record_tick(0, _state(0))
        with pytest.raises(WorldError) as caught:
            world.record_tick(2, _state(2))
        assert caught.value.tick == 2
    finally:
        db.close()


def test_verify_names_a_tampered_tick(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        for tick in range(50):
            world.record_tick(tick, _state(tick))
        record = world.tick(42)
        db.put("world:w:tick:0000000000000042", None, {**record, "state_hash": "forged"})
        with pytest.raises(WorldError) as caught:
            world.verify()
        assert caught.value.tick == 42
    finally:
        db.close()


def test_verify_names_a_broken_chain(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        for tick in range(20):
            world.record_tick(tick, _state(tick))
        record = world.tick(12)
        db.put("world:w:tick:0000000000000012", None, {**record, "prev_hash": "f" * 64})
        with pytest.raises(WorldError) as caught:
            world.verify()
        assert caught.value.tick == 12
    finally:
        db.close()


def test_verify_names_a_gap(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        for tick in range(10):
            world.record_tick(tick, _state(tick))
        db.delete("world:w:tick:0000000000000007")
        with pytest.raises(WorldError) as caught:
            world.verify()
        assert caught.value.tick == 7
    finally:
        db.close()


def test_replay_reproduces_hashes_and_names_divergence(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        total = 0
        for tick in range(200):
            amount = tick % 5
            total += amount
            world.record_tick(
                tick,
                digest({"total": total}),
                [{"actor": "a", "op": "add", "args": {"n": amount}}],
            )


        class Accumulator:
            def __init__(self, broken=None):
                self.total = 0
                self.broken = broken

            def __call__(self, index, actions):
                amount = actions[0]["args"]["n"]
                if index == self.broken:
                    amount += 1
                self.total += amount
                return digest({"total": self.total})

        assert world.replay(Accumulator()) == {
            "from": 0,
            "to": 199,
            "verified": True,
            "hashes_checked": 200,
            "first_divergence": None,
        }
        divergent = world.replay(Accumulator(broken=150))
        assert divergent["verified"] is False
        assert divergent["first_divergence"] == 150
        assert divergent["hashes_checked"] == 150
    finally:
        db.close()


def test_open_and_create_roundtrip(tmp_path):
    db = _db(tmp_path)
    try:
        with pytest.raises(WorldError):
            World.open(db, "absent")
        created = World.create(db, "w", seed=3, ruleset="r1", tick_rate=20, created=5)
        assert created.meta["seed"] == 3 and created.meta["ruleset"] == "r1"
        assert created.meta["tick_rate"] == 20 and created.meta["created"] == 5.0
        with pytest.raises(WorldError):
            World.create(db, "w", seed=4)
        reopened = World.open(db, "w")
        assert reopened.meta["id"] == "w"
        assert reopened.head_tick == -1
    finally:
        db.close()
