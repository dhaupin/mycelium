"""The TTL counter cache arm: store, expire, set_nx, incr, sweep."""

import numpy as np

from mycelium import MyceliumCache, MyceliumDB


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _cache(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "cache.npz",
        dim=1,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    return db, MyceliumCache(db, now=Clock())


def test_store_and_fetch_roundtrip(tmp_path):
    db, cache = _cache(tmp_path)
    try:
        cache.store("k", {"a": 1})
        assert cache.fetch("k") == {"a": 1}
        assert cache.fetch("missing") is None
        assert cache.exists("k") is True
    finally:
        db.close()


def test_ttl_expires_and_deletes(tmp_path):
    db, cache = _cache(tmp_path)
    try:
        cache.store("k", 7, ttl_sec=10)
        assert cache.fetch("k") == 7
        cache._now.now += 11
        assert cache.fetch("k") is None
        assert "k" not in db
    finally:
        db.close()


def test_set_nx_holds_the_first_writer(tmp_path):
    db, cache = _cache(tmp_path)
    try:
        assert cache.set_nx("k", "first") is True
        assert cache.set_nx("k", "second") is False
        assert cache.fetch("k") == "first"
    finally:
        db.close()


def test_set_nx_replaces_an_expired_entry(tmp_path):
    db, cache = _cache(tmp_path)
    try:
        assert cache.set_nx("k", "first", ttl_sec=1) is True
        cache._now.now += 2
        assert cache.set_nx("k", "second") is True
        assert cache.fetch("k") == "second"
    finally:
        db.close()


def test_incr_counts_and_survives_expiry(tmp_path):
    db, cache = _cache(tmp_path)
    try:
        assert cache.incr("hits") == 1
        assert cache.incr("hits") == 2
        assert cache.incr("hits", 3) == 5
        assert cache.incr("hits", ttl_sec=1) == 6
        cache._now.now += 2
        assert cache.incr("hits") == 1
    finally:
        db.close()


def test_evict_expired_sweeps_only_dead_keys(tmp_path):
    db, cache = _cache(tmp_path)
    try:
        cache.store("live", 1)
        cache.store("dead1", 1, ttl_sec=1)
        cache.store("dead2", 1, ttl_sec=1)
        cache._now.now += 2
        assert cache.evict_expired() == 2
        assert "dead1" not in db and "dead2" not in db
        assert cache.fetch("live") == 1
    finally:
        db.close()


def test_expire_and_delete(tmp_path):
    db, cache = _cache(tmp_path)
    try:
        cache.store("k", 1)
        assert cache.expire("k", 1) is True
        cache._now.now += 2
        assert cache.exists("k") is False
        cache.store("k", 2)
        assert cache.delete("k") is True
        assert cache.delete("k") is False
    finally:
        db.close()
