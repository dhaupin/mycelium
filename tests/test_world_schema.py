"""G2: the world schema accepts real records and refuses broken ones."""

import json
from pathlib import Path

import pytest

from mycelium import MyceliumDB, World, digest

SCHEMA = json.loads(
    (Path(__file__).resolve().parent.parent / "schemas" / "world.schema.json").read_text()
)


def validate(value, schema, root=None):
    """A small draft-07 subset: the keywords this schema uses."""
    root = root or SCHEMA
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        return validate(value, root["definitions"][name], root)
    expected = schema.get("type")
    if expected == "object":
        assert isinstance(value, dict), f"expected an object, got {type(value)}"
        for field in schema.get("required", ()):
            assert field in value, f"missing required field {field!r}"
        if schema.get("additionalProperties") is False:
            extra = set(value) - set(schema.get("properties", {}))
            assert not extra, f"unexpected fields {sorted(extra)}"
        for field, rule in schema.get("properties", {}).items():
            if field in value:
                validate(value[field], rule, root)
    elif expected == "string":
        assert isinstance(value, str), f"expected a string, got {type(value)}"
        if "minLength" in schema:
            assert len(value) >= schema["minLength"]
        if "maxLength" in schema:
            assert len(value) <= schema["maxLength"]
        if "pattern" in schema:
            import re
            assert re.match(schema["pattern"], value), f"{value!r} does not match {schema['pattern']}"
    elif expected == "integer":
        assert isinstance(value, int) and not isinstance(value, bool)
        if "minimum" in schema:
            assert value >= schema["minimum"]
    elif expected == "number":
        assert isinstance(value, (int, float)) and not isinstance(value, bool)
    if "const" in schema:
        assert value == schema["const"]


def test_real_records_validate(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "schema.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        world = World.create(db, "loam", seed=7)
        world.record_tick(
            0,
            digest({"n": 0}),
            [{"actor": "hero", "op": "move", "args": {"x": 1}, "idem": "m0"}],
        )
        validate(world.meta, SCHEMA["definitions"]["world"])
        validate(world.tick(0), SCHEMA["definitions"]["tick"])
        validate(world.actions(0)[0], SCHEMA["definitions"]["action"])
    finally:
        db.close()


def test_broken_records_are_refused(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "schema.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        world = World.create(db, "loam", seed=7)
        world.record_tick(0, digest({"n": 0}), [{"actor": "hero", "op": "move", "args": {}}])
        tick = dict(world.tick(0))
        with pytest.raises(AssertionError):
            validate({**tick, "hash": "not-a-hash"}, SCHEMA["definitions"]["tick"])
        with pytest.raises(AssertionError):
            validate({**tick, "tick": -1}, SCHEMA["definitions"]["tick"])
        with pytest.raises(AssertionError):
            broken = dict(tick)
            broken.pop("hash")
            validate(broken, SCHEMA["definitions"]["tick"])
        with pytest.raises(AssertionError):
            validate({**world.meta, "schema": "mycelium.world/2"}, SCHEMA["definitions"]["world"])
        with pytest.raises(AssertionError):
            validate({"op": "move", "args": {}}, SCHEMA["definitions"]["action"])
    finally:
        db.close()
