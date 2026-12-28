"""A TTL counter cache over a MyceliumDB (the game's CacheStore arm).

Values and expiries live in reserved payload fields, so an existing database
can host the cache without a second format. ``now`` is injectable so a test
can move the clock.
"""

import time

from .db import MyceliumDB

_VALUE = "__cache_value"
_EXPIRES = "__cache_expires"


class MyceliumCache:
    def __init__(self, db: MyceliumDB, *, now=time.time):
        self.db = db
        self._now = now

    def _get(self, key):
        return self.db.try_get(key)

    def _record(self, key):
        record = self._get(key)
        if record is None:
            return None
        payload = record[1] if isinstance(record[1], dict) else None
        if payload is None or _VALUE not in payload:
            return None
        return payload

    def _expired(self, payload):
        expires = payload.get(_EXPIRES) or 0
        return bool(expires and self._now() >= expires)

    def store(self, key, value, ttl_sec=0):
        expires = self._now() + ttl_sec if ttl_sec else 0
        self.db.put(key, None, {_VALUE: value, _EXPIRES: expires})
        return True

    def fetch(self, key):
        payload = self._record(key)
        if payload is None:
            return None
        if self._expired(payload):
            self.db.delete(key)
            return None
        return payload.get(_VALUE)

    def set_nx(self, key, value, ttl_sec=0):
        expires = self._now() + ttl_sec if ttl_sec else 0
        payload = {_VALUE: value, _EXPIRES: expires}
        record = self._get(key)
        if record is None:
            return self.db.compare_and_set(key, None, payload, create=True)
        old = record[1] if isinstance(record[1], dict) else None
        if old is not None and self._expired(old):
            return self.db.compare_and_set(
                key, None, payload, expected_payload=old
            )
        return False

    def expire(self, key, ttl_sec):
        payload = self._record(key)
        if payload is None:
            return False
        expires = self._now() + ttl_sec if ttl_sec else 0
        self.db.put(key, None, {_VALUE: payload.get(_VALUE), _EXPIRES: expires})
        return True

    def delete(self, key):
        existed = key in self.db
        if existed:
            self.db.delete(key)
        return existed

    def exists(self, key):
        payload = self._record(key)
        return payload is not None and not self._expired(payload)

    def incr(self, key, amount=1, ttl_sec=0):
        for _ in range(64):
            record = self._get(key)
            if record is None:
                expires = self._now() + ttl_sec if ttl_sec else 0
                if self.db.compare_and_set(
                    key, None, {_VALUE: amount, _EXPIRES: expires}, create=True
                ):
                    return amount
                continue
            if not isinstance(record[1], dict) or _VALUE not in record[1]:
                raise ValueError(f"key {key!r} is not a cache entry")
            old = record[1]
            if self._expired(old):
                expires = self._now() + ttl_sec if ttl_sec else 0
                if self.db.compare_and_set(
                    key,
                    None,
                    {_VALUE: amount, _EXPIRES: expires},
                    expected_payload=old,
                ):
                    return amount
                continue
            value = (old.get(_VALUE) or 0) + amount
            expires = old.get(_EXPIRES) or (
                self._now() + ttl_sec if ttl_sec else 0
            )
            if self.db.compare_and_set(
                key,
                None,
                {_VALUE: value, _EXPIRES: expires},
                expected_payload=old,
            ):
                return value
        raise RuntimeError("compare-and-set kept losing the counter race")

    def evict_expired(self, limit=10000):
        expired = []
        for key, payload in self.db.store.iter_payloads():
            if (
                isinstance(payload, dict)
                and _VALUE in payload
                and self._expired(payload)
            ):
                expired.append(key)
                if len(expired) >= limit:
                    break
        if expired:
            self.db.delete_many(expired)
        return len(expired)


__all__ = ["MyceliumCache"]
