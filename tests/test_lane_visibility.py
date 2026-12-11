"""Public/private lane scope and the explicit portable-release gate."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.portable import export_snapshot, read_manifest
from mycelium.portable_reader import load_portable
from mycelium.store import MyceliumKV
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parents[1]
ENV = dict(os.environ, PYTHONPATH=str(ROOT))


def vectors(count: int, dim: int = 16) -> np.ndarray:
    return np.arange(count * dim, dtype=float).reshape(count, dim) / 10


def test_lane_spec_public_default_keeps_historical_hash():
    public = LaneSpec("d4", 64, 6)
    assert public.visibility == "public"
    assert "visibility" not in public.to_dict()
    assert public.to_manifest()["visibility"] == "public"

    private = public.privatize()
    assert private.visibility == "private"
    assert private.to_dict()["visibility"] == "private"
    assert private.to_manifest()["visibility"] == "private"
    assert private.spec_hash() != public.spec_hash()
    assert LaneSpec.from_dict(private.to_dict()) == private
    assert private.release() == public


def test_lane_spec_rejects_unknown_visibility():
    with pytest.raises(ValueError, match="lane visibility"):
        LaneSpec("d4", 64, 6, visibility="friends-only")


def test_private_codec_is_local_and_blocks_portable_export(tmp_path):
    snapshot = tmp_path / "private.npz"
    portable = tmp_path / "private.mycs"
    store = MyceliumKV(
        16,
        compact=True,
        path=snapshot,
        lane_visibility="private",
        auto_flush=False,
        fsync=False,
    )
    store.put_many([f"k{index}" for index in range(4)], vectors(4))
    store.flush()

    assert MyceliumKV.load(snapshot).lane_visibility == "private"

    with pytest.raises(ValueError, match="is private"):
        export_snapshot(snapshot, portable)
    assert not portable.exists()

    detail = export_snapshot(snapshot, portable, release_lane=True)
    assert detail["lane_visibility"] == "public"
    assert read_manifest(portable)["lane_visibility"] == "public"
    assert load_portable(portable).lane_visibility == "public"

    # Releasing the export does not silently publish the local database.
    assert MyceliumKV.load(snapshot).lane_visibility == "private"

    if shutil.which("node"):
        script = """
const { MyceliumSnapshot } = require('./integrations/vant/lib/mycelium-snapshot');
MyceliumSnapshot.load(process.env.SNAPSHOT).then((snapshot) => {
  if (snapshot.manifest.lane_visibility !== 'public') process.exit(2);
  console.log(JSON.stringify({count: snapshot.count, visibility: snapshot.manifest.lane_visibility}));
}).catch((error) => { console.error(error); process.exit(1); });
"""
        proc = subprocess.run(
            ["node", "-e", script],
            cwd=ROOT,
            env={**ENV, "SNAPSHOT": str(portable)},
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout) == {"count": 4, "visibility": "public"}


def test_sharded_export_carries_lane_visibility(tmp_path):
    from mycelium.store.sharding import ShardedDB

    db = ShardedDB(
        tmp_path / "shards",
        dim=8,
        shards=2,
        compact=True,
        lane_visibility="private",
    )
    db.put_many(["a", "b", "c"], np.eye(8)[:3], [{}, {}, {}])
    with pytest.raises(ValueError, match="private"):
        db.export_portable(tmp_path / "blocked", fsync=False)
    export = db.export_portable(
        tmp_path / "portable", fsync=False, release_lane=True
    )
    assert export["lane_visibility"] == "public"
    assert export["storage"]["lane_visibility"] == "private"
    db.close()

    loaded = ShardedDB.load_portable(tmp_path / "portable")
    assert loaded.stats()["lane_visibility"] == "public"


def test_public_codec_exports_without_an_extra_flag(tmp_path):
    snapshot = tmp_path / "public.npz"
    portable = tmp_path / "public.mycs"
    store = MyceliumKV(
        16,
        compact=True,
        path=snapshot,
        auto_flush=False,
        fsync=False,
    )
    store.put_many(["a", "b"], vectors(2))
    store.flush()

    detail = export_snapshot(snapshot, portable)
    assert detail["lane_visibility"] == "public"
    assert read_manifest(portable)["lane_visibility"] == "public"


def test_portable_import_preserves_released_visibility(tmp_path):
    snapshot = tmp_path / "private.npz"
    portable = tmp_path / "released.mycs"
    target = tmp_path / "imported.npz"
    store = MyceliumKV(
        16,
        compact=True,
        path=snapshot,
        lane_visibility="private",
        auto_flush=False,
        fsync=False,
    )
    store.put_many(["a", "b"], vectors(2))
    store.flush()
    export_snapshot(snapshot, portable, release_lane=True)

    with MyceliumDB.import_portable(portable, target) as db:
        assert db.stats()["lane_visibility"] == "public"


def run_cli(*args, expect: int = 0, cwd=None):
    proc = subprocess.run(
        [sys.executable, "-m", "mycelium", *map(str, args), "--json"],
        cwd=cwd or ROOT,
        env=ENV,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == expect, (
        f"expected exit {expect}, got {proc.returncode}\n"
        f"stdout={proc.stdout}\nstderr={proc.stderr}"
    )
    return json.loads(proc.stdout)


def test_cli_requires_explicit_release(tmp_path):
    db = tmp_path / "db.npz"
    portable = tmp_path / "db.mycs"
    init = run_cli(
        "init",
        db,
        "--dim",
        "8",
        "--lane-visibility",
        "private",
        cwd=tmp_path,
    )
    assert init["lane_visibility"] == "private"
    run_cli(
        "put",
        db,
        "--key",
        "a",
        "--vector",
        json.dumps([0, 1, 2, 3, 4, 5, 6, 7]),
        cwd=tmp_path,
    )
    assert run_cli("stats", db, cwd=tmp_path)["lane_visibility"] == "private"

    failed = run_cli("export", db, portable, expect=2, cwd=tmp_path)
    assert failed["ok"] is False
    assert "private" in failed["error"]["message"]
    assert not portable.exists()

    exported = run_cli(
        "export", db, portable, "--release-lane", cwd=tmp_path
    )
    assert exported["lane_visibility"] == "public"
    assert read_manifest(portable)["lane_visibility"] == "public"


def test_open_cannot_override_a_private_lane_to_public(tmp_path):
    """Reopening with lane_visibility must not release or rewrite the lane."""
    path = tmp_path / "private.npz"
    portable = tmp_path / "leak.mycs"
    with MyceliumDB.open(path, dim=8, lane_visibility="private") as db:
        db.put("a", vectors(1, 8)[0])

    with pytest.raises(ValueError, match="lane visibility"):
        MyceliumDB.open(path, lane_visibility="public")
    with pytest.raises(ValueError, match="lane visibility"):
        MyceliumKV.load(path, lane_visibility="public")

    # The failed open must not have rewritten the source or released export.
    assert MyceliumKV.load(path).lane_visibility == "private"
    with MyceliumDB.open(path) as db:
        with pytest.raises(ValueError, match="is private"):
            db.export_portable(portable, fsync=False)
    assert not portable.exists()

    # A matching override is a harmless reopen.
    with MyceliumDB.open(path, lane_visibility="private") as db:
        assert db.stats()["lane_visibility"] == "private"


def test_sharded_visibility_is_normalized(tmp_path):
    """A non-canonical visibility must not create an unopenable sharded DB."""
    from mycelium.store.sharding import ShardedDB

    root = tmp_path / "shards"
    db = ShardedDB(root, dim=8, shards=2, compact=True, lane_visibility="PRIVATE")
    db.put_many(["a", "b"], np.eye(8)[:2], [{}, {}])
    assert db.stats()["lane_visibility"] == "private"
    with pytest.raises(ValueError, match="private"):
        db.export_portable(tmp_path / "blocked", fsync=False)
    db.close()

    reopened = ShardedDB(root)
    assert reopened.stats()["lane_visibility"] == "private"
    reopened.close()
