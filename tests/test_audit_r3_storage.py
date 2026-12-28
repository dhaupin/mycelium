"""Audit round 3: storage format, manifest, and payload edge regressions."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.colony import (
    ColonyError,
    empty_colony,
    load_receipts,
    merge,
)
from mycelium.forage import ForageError, load_foray, verify_foray
from mycelium.jsonutil import PayloadNotJSONError, clone_payload, validate_payload
from mycelium.pools import load_pools
from mycelium.store import delta as delta_mod
from mycelium.store.sharding import ShardedDB
from mycelium.vector_shard import VectorShardedDB


def test_colony_merge_rejects_unbound_receipts_on_either_side():
    bad = {"receipt_hash": "deadbeef"}
    state = {**empty_colony(), "receipts": {"x": bad}}
    for left, right in ((state, empty_colony()), (empty_colony(), state)):
        with pytest.raises(ForageError):
            merge(left, right)


def test_colony_load_receipts_wraps_unreadable_files(tmp_path):
    folder = tmp_path / "receipts"
    folder.mkdir()
    os.symlink(tmp_path / "missing-target.json", folder / "bad.json")
    with pytest.raises(ColonyError, match="bad.json"):
        load_receipts(folder)


def test_deep_payload_writes_fail_with_value_error_and_do_not_store(tmp_path):
    deep = []
    cursor = deep
    for _ in range(3000):
        child = []
        cursor.append(child)
        cursor = child
    payload = {"x": deep}
    with pytest.raises(PayloadNotJSONError, match="nested too deeply"):
        validate_payload(payload)
    with pytest.raises(PayloadNotJSONError, match="nested too deeply"):
        clone_payload(payload)

    db = MyceliumDB.open(
        tmp_path / "deep.myc",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        with pytest.raises(ValueError, match="nested too deeply"):
            db.put("k", [1.0, 0.0], payload)
        assert "k" not in db
    finally:
        db.close()

    record = delta_mod.DeltaRecord(
        op=1, key="k", vector=np.array([1.0, 0.0]), payload=payload
    )
    with pytest.raises(ValueError, match="nested too deeply"):
        delta_mod.append_delta(tmp_path / "deep.delta", [record], fsync=False)


def test_shard_manifests_reject_deep_and_non_utf8_json(tmp_path):
    root = tmp_path / "vdb"
    db = VectorShardedDB.create(
        root,
        [("a", [1.0] + [0.0] * 7, {"n": 1})],
        1,
        dim=8,
        compact=True,
    )
    db.close()
    deep = "[" * 20000 + "]" * 20000
    for data in (deep.encode("utf-8"), b"\xff\xfe"):
        (root / "manifest.json").write_bytes(data)
        with pytest.raises(ValueError, match="corrupt vector shard manifest"):
            VectorShardedDB.open(root, readonly=True)

    root2 = tmp_path / "sdb"
    keyed = ShardedDB(root2, dim=8, shards=2)
    keyed.put("a", [1.0] + [0.0] * 7, {})
    keyed.flush()
    keyed.close()
    for data in (deep.encode("utf-8"), b"\xff\xfe"):
        (root2 / "manifest.json").write_bytes(data)
        with pytest.raises(ValueError, match="corrupt shard manifest"):
            ShardedDB(root2, dim=8, shards=2, readonly=True)


def test_vector_shard_create_failure_cleans_existing_directory(tmp_path):
    root = tmp_path / "existing"
    root.mkdir()
    with pytest.raises(TypeError):
        VectorShardedDB.create(
            root,
            [("a", [1.0] + [0.0] * 7, {"bad": object()})],
            1,
            dim=8,
            compact=True,
        )
    assert list(root.iterdir()) == []
    db = VectorShardedDB.create(
        root, [("a", [1.0] + [0.0] * 7, {"ok": 1})], 1, dim=8, compact=True
    )
    try:
        assert db.get("a")[1] == {"ok": 1}
    finally:
        db.close()

    sentinel_root = tmp_path / "existing-with-file"
    sentinel_root.mkdir()
    sentinel = sentinel_root / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    with pytest.raises(TypeError):
        VectorShardedDB.create(
            sentinel_root,
            [("a", [1.0] + [0.0] * 7, {"bad": object()})],
            1,
            dim=8,
            compact=True,
        )
    assert [entry.name for entry in sentinel_root.iterdir()] == ["keep.txt"]
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_foray_and_pool_catalogs_wrap_malformed_json(tmp_path):
    malformed = (
        b"{",
        ("[" * 20000 + "]" * 20000).encode("utf-8"),
        b"\xff\xfe",
        b'{"schema": NaN}',
    )
    for number, data in enumerate(malformed):
        path = tmp_path / f"foray-{number}.json"
        path.write_bytes(data)
        with pytest.raises(ForageError, match="cannot read foray"):
            load_foray(path)
        out = tmp_path / f"out-{number}"
        out.mkdir()
        (out / "foray.json").write_bytes(data)
        (out / "receipts").mkdir()
        with pytest.raises(ForageError, match="cannot read foray"):
            verify_foray(out)

        pools = tmp_path / f"pools-{number}.json"
        pools.write_bytes(data)
        with pytest.raises(ForageError, match="cannot read pool catalog"):
            load_pools(pools)
