"""T57: payloads must be strict JSON before they reach a WAL or snapshot."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from mycelium import MyceliumDB, PayloadNotJSONError

NODE = shutil.which("node")
REPO_ROOT = Path(__file__).resolve().parents[1]
NODE_CLI = REPO_ROOT / "integrations/vant/bin/mycelium-db.js"


def _database(tmp_path):
    return MyceliumDB.open(tmp_path / "db.npz", dim=8, compact=True, auto_flush=False)


def test_nan_payload_is_refused_before_it_reaches_the_wal(tmp_path):
    db = _database(tmp_path)
    with pytest.raises(PayloadNotJSONError, match="not a finite JSON number"):
        db.put("a", [1, 2, 3, 4, 5, 6, 7, 8], {"score": float("nan")})
    assert len(db) == 0
    assert not db.store.log_path.exists() or db.store.log_path.read_bytes() == b""


def test_nested_non_finite_and_non_string_keys_are_refused(tmp_path):
    db = _database(tmp_path)
    with pytest.raises(PayloadNotJSONError):
        db.put_many(["a"], [[1, 2, 3, 4, 5, 6, 7, 8]], [{"nested": {"value": float("inf")}}])
    with pytest.raises(PayloadNotJSONError, match="non-string object key"):
        db.put("a", [1, 2, 3, 4, 5, 6, 7, 8], {1: "not a JSON object key"})
    assert len(db) == 0


def test_circular_payload_is_refused_without_recursing_forever(tmp_path):
    db = _database(tmp_path)
    payload = {}
    payload["self"] = payload
    with pytest.raises(PayloadNotJSONError, match="circular"):
        db.put("a", [1, 2, 3, 4, 5, 6, 7, 8], payload)
    assert len(db) == 0


def test_flush_and_verify_refuse_a_payload_injected_in_memory(tmp_path):
    db = _database(tmp_path)
    db.put("a", [1, 2, 3, 4, 5, 6, 7, 8], {"ok": True})
    db.store._payloads[0] = {"score": float("nan")}

    with pytest.raises(PayloadNotJSONError):
        db.flush()
    with pytest.raises(ValueError, match="not JSON-serializable"):
        db.verify()

    db.store._payloads[0] = {"ok": True}
    db.flush()
    assert db.verify()["payloads_ok"] is True


def test_verify_rejects_a_legacy_nan_payload_snapshot(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        db.put("a", [1, 2, 3, 4, 5, 6, 7, 8], {"score": 1.5})
        db.flush()

    with np.load(path, allow_pickle=False) as data:
        arrays = {name: data[name] for name in data.files}
    meta = json.loads(str(arrays["meta"]))
    meta["payloads"][0] = {"score": float("nan")}
    arrays["meta"] = np.array(json.dumps(meta))
    np.savez_compressed(path, **arrays)

    db = MyceliumDB.open(path, readonly=True)
    try:
        with pytest.raises(ValueError, match="not JSON-serializable"):
            db.verify()
    finally:
        db.close()


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_node_reads_a_python_portable_with_json_scalars(tmp_path):
    payload = {"n": 1.5, "text": "café", "missing": None, "ok": True}
    source = tmp_path / "db.npz"
    portable = tmp_path / "db.mycs3"
    with MyceliumDB.open(source, dim=8, compact=True, auto_flush=False) as db:
        db.put("k", [1, 2, 3, 4, 5, 6, 7, 8], payload)
        db.export_portable(portable)

    inspected = subprocess.run(
        [NODE, str(NODE_CLI), "inspect", str(portable), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert inspected.returncode == 0, inspected.stderr
    assert json.loads(inspected.stdout)["count"] == 1

    fetched = subprocess.run(
        [NODE, str(NODE_CLI), "get", str(portable), "--key", "k", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert fetched.returncode == 0, fetched.stderr
    assert json.loads(fetched.stdout)["payload"] == payload
