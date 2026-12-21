"""G4: presence leases fold with CAS and expire on their own clock."""

import pytest

from mycelium import MyceliumDB, World, WorldError


def _db(tmp_path):
    return MyceliumDB.open(
        tmp_path / "presence.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def test_heartbeat_leases_and_expiry(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        record = world.heartbeat("hero", now=100.0, lease_seconds=5, tick=3)
        assert record["lease_until"] == 105.0 and record["last_tick"] == 3
        assert [row["actor"] for row in world.presence(now=101.0)["live"]] == ["hero"]
        assert world.presence(now=100.0)["expired"] == []
        expired = world.presence(now=106.0)
        assert expired["live"] == []
        assert [row["actor"] for row in expired["expired"]] == ["hero"]
        assert world.collect_expired(now=106.0) == 1
        assert world.presence(now=106.0) == {"live": [], "expired": []}
    finally:
        db.close()


def test_heartbeat_moves_the_lease(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        world.heartbeat("hero", now=100.0, lease_seconds=5)
        world.heartbeat("hero", now=103.0, lease_seconds=5)
        live = world.presence(now=107.0)["live"]
        assert len(live) == 1 and live[0]["lease_until"] == 108.0
    finally:
        db.close()


def test_expired_lease_is_taken_and_past_lease_is_refused(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        world.heartbeat("hero", now=100.0, lease_seconds=1)
        world.heartbeat("hero", now=102.0, lease_seconds=5)
        assert world.presence(now=104.0)["live"][0]["lease_until"] == 107.0
        with pytest.raises(WorldError):
            world.heartbeat("hero", lease_until=50.0, now=100.0)
    finally:
        db.close()


def test_heartbeat_retries_a_lost_cas(tmp_path):
    db = _db(tmp_path)
    try:
        world = World.create(db, "w", seed=1)
        real = db.compare_and_set
        calls = {"n": 0}

        def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                return False
            return real(*args, **kwargs)

        db.compare_and_set = flaky
        record = world.heartbeat("hero", now=100.0, lease_seconds=5)
        assert record["actor"] == "hero"
        assert calls["n"] >= 2
    finally:
        db.close()
