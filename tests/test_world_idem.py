"""G3: an action carrying an idem key applies once per world."""

from mycelium import MyceliumDB, World, digest


def _db(tmp_path):
    return MyceliumDB.open(
        tmp_path / "idem.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def test_same_idem_in_a_later_tick_applies_once(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        first = world.record_tick(
            0,
            digest({"n": 1}),
            [{"actor": "hero", "op": "buy", "args": {"n": 1}, "idem": "order-1"}],
        )
        assert first["actions"] == 1 and first["duplicates"] == 0
        second = world.record_tick(
            1,
            digest({"n": 1}),
            [{"actor": "hero", "op": "buy", "args": {"n": 1}, "idem": "order-1"}],
        )
        assert second["actions"] == 0 and second["duplicates"] == 1
        assert world.actions(1) == []
        assert world.applied("order-1") == {"tick": 0, "seq": 0}
        assert world.verify()["ticks"] == 2
    finally:
        db.close()


def test_different_idems_apply_twice(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        for index, key in enumerate(("order-1", "order-2")):
            record = world.record_tick(
                index,
                digest({"n": index}),
                [{"actor": "hero", "op": "buy", "args": {}, "idem": key}],
            )
            assert record["actions"] == 1
        assert world.applied("order-1")["tick"] == 0
        assert world.applied("order-2")["tick"] == 1
    finally:
        db.close()


def test_action_without_idem_always_applies(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        for index in range(3):
            record = world.record_tick(
                index,
                digest({"n": index}),
                [{"actor": "hero", "op": "move", "args": {"x": index}}],
            )
            assert record["actions"] == 1 and record["duplicates"] == 0
    finally:
        db.close()


def test_duplicate_within_one_tick_is_counted_once(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        record = world.record_tick(
            0,
            digest({"n": 1}),
            [
                {"actor": "hero", "op": "buy", "args": {}, "idem": "same"},
                {"actor": "hero", "op": "buy", "args": {}, "idem": "same"},
            ],
        )
        assert record["actions"] == 1 and record["duplicates"] == 1
    finally:
        db.close()


def test_idem_pointer_survives_a_reopen(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        world.record_tick(
            0,
            digest({"n": 1}),
            [{"actor": "hero", "op": "buy", "args": {}, "idem": "persist"}],
        )
        db.flush()
    finally:
        db.close()

    db = _db(tmp_path)
    try:
        world = World.open(db, "w")
        assert world.applied("persist") == {"tick": 0, "seq": 0}
        record = world.record_tick(
            1,
            digest({"n": 1}),
            [{"actor": "hero", "op": "buy", "args": {}, "idem": "persist"}],
        )
        assert record["duplicates"] == 1
    finally:
        db.close()
