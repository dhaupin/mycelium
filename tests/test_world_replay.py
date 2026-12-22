"""G6: replay re-runs a stateful handler and names the first divergence."""

import pytest

from mycelium import MyceliumDB, World, WorldError, digest


class GameState:
    """A non-trivial handler state: position, gold and inventory."""

    def __init__(self):
        self.x = 0
        self.gold = 100
        self.inventory = []

    def apply(self, index, actions):
        for action in actions:
            op = action["op"]
            args = action.get("args", {})
            if op == "move":
                self.x += int(args.get("dx", 1))
            elif op == "buy":
                self.inventory.append(args["item"])
                self.gold -= int(args.get("cost", 1))
            elif op == "sell":
                self.inventory.remove(args["item"])
                self.gold += int(args.get("cost", 1))
        return digest({"x": self.x, "gold": self.gold, "inventory": self.inventory})


def _actions(index, state):
    if index % 5 == 0:
        return [{"actor": "hero", "op": "buy", "args": {"item": "potion-%d" % index, "cost": 2}}]
    if index % 3 == 0 and state.inventory:
        return [{"actor": "hero", "op": "sell", "args": {"item": state.inventory[0], "cost": 2}}]
    return [{"actor": "hero", "op": "move", "args": {"dx": 1}}]


def _db(tmp_path):
    return MyceliumDB.open(
        tmp_path / "replay.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def _record(world, state, ticks):
    for index in range(ticks):
        actions = _actions(index, state)
        world.record_tick(index, state.apply(index, actions), actions)


def test_replay_matches_a_stateful_handler(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "loam", seed=3)
        _record(world, GameState(), 60)
        replay = world.replay(GameState().apply)
        assert replay == {
            "from": 0,
            "to": 59,
            "verified": True,
            "hashes_checked": 60,
            "first_divergence": None,
        }
    finally:
        db.close()


def test_replay_names_the_first_divergence(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "loam", seed=3)
        _record(world, GameState(), 60)

        class Drifting(GameState):
            def apply(self, index, actions):
                if index == 30:
                    self.x += 1
                return super().apply(index, actions)

        replay = world.replay(Drifting().apply)
        assert replay["verified"] is False
        assert replay["first_divergence"] == 30
        assert replay["hashes_checked"] == 30
    finally:
        db.close()


def test_replay_can_start_from_a_tick(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "loam", seed=3)
        _record(world, GameState(), 20)
        prefix = GameState()
        for index in range(10):
            prefix.apply(index, world.actions(index))
        replay = world.replay(prefix.apply, from_tick=10, to_tick=19)
        assert replay["verified"] is True
        assert replay["hashes_checked"] == 10
        assert replay["from"] == 10 and replay["to"] == 19
    finally:
        db.close()


def test_tampered_tick_fails_verify_and_replay(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "loam", seed=3)
        _record(world, GameState(), 40)
        key = "world:loam:tick:%016d" % 25
        _vector, record = db.get(key)
        db.put(key, None, {**record, "state_hash": digest({"tampered": True})})
        with pytest.raises(WorldError) as caught:
            world.verify()
        assert caught.value.tick == 25
        assert world.replay(GameState().apply)["first_divergence"] == 25
    finally:
        db.close()
