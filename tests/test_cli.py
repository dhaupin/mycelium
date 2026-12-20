"""T55: subprocess tests for the Python DB CLI."""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.portable import read_manifest

ROOT = Path(__file__).resolve().parents[1]
ENV = dict(os.environ, PYTHONPATH=str(ROOT))
DIM = 8


def vector(index: int):
    return [index + offset / 10 for offset in range(DIM)]


def run(*args, expect: int = 0, cwd=None):
    proc = subprocess.run(
        [sys.executable, "-m", "mycelium", *map(str, args)],
        cwd=cwd or ROOT,
        env=ENV,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == expect, (
        f"expected exit {expect}, got {proc.returncode}\n"
        f"stdout={proc.stdout}\nstderr={proc.stderr}"
    )
    return proc


def run_json(*args, expect: int = 0, cwd=None):
    data = json.loads(run(*args, "--json", expect=expect, cwd=cwd).stdout)
    assert data["schema"] == "mycelium-cli@1"
    return data


def test_cli_round_trip(tmp_path):
    db = tmp_path / "db.npz"
    portable = tmp_path / "db.mycs"
    copy = tmp_path / "copy.npz"
    backup = tmp_path / "backup.npz"
    restored = tmp_path / "restored.npz"

    init = run_json("init", db, "--dim", DIM, cwd=tmp_path)
    assert init["ok"] is True
    assert init["count"] == 0
    assert init["compact"] is True

    records = [
        {"key": f"k{index}", "vector": vector(index), "payload": {"i": index}}
        for index in range(5)
    ]
    batch = tmp_path / "batch.jsonl"
    batch.write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    written = run_json("put-many", db, "--file", batch, cwd=tmp_path)
    assert written["written"] == 5
    assert written["count"] == 5

    got = run_json("get", db, "--key", "k1", cwd=tmp_path)
    assert got["vector"] == pytest.approx(vector(1), abs=0.05)
    assert got["payload"] == {"i": 1}

    hits = run_json(
        "search", db, "--vector", json.dumps(vector(2)), "-k", "3", cwd=tmp_path
    )
    assert hits["results"][0]["key"] == "k2"
    assert len(hits["results"]) == 3

    deleted = run_json("delete", db, "--key", "k0", cwd=tmp_path)
    assert deleted["count"] == 4

    exported = run_json("export", db, portable, cwd=tmp_path)
    assert exported["format"] == "MYCS3"
    assert exported["count"] == 4
    assert exported["checksum"] is True

    imported = run_json("import", portable, copy, cwd=tmp_path)
    assert imported["count"] == 4
    assert imported["dim"] == DIM

    stats = run_json("stats", copy, cwd=tmp_path)
    assert stats["count"] == 4
    assert stats["dim"] == DIM
    assert stats["compact"] is True
    assert stats["snapshot_bytes"] > 0

    portable_check = run_json("verify", portable, cwd=tmp_path)
    assert portable_check["kind"] == "portable"
    assert portable_check["ok"] is True

    backup_result = run_json("backup", copy, backup, cwd=tmp_path)
    assert backup_result["count"] == 4
    assert backup_result["bytes"] > 0

    restored_result = run_json("restore", backup, restored, cwd=tmp_path)
    assert restored_result["count"] == 4

    verified = run_json("verify", restored, cwd=tmp_path)
    assert verified["kind"] == "local"
    assert verified["ok"] is True

    final = run_json("get", restored, "--key", "k2", cwd=tmp_path)
    assert final["payload"] == {"i": 2}


def test_cli_export_can_be_canonical(tmp_path):
    db = tmp_path / "db.npz"
    portable = tmp_path / "db.mycs"
    run_json("init", db, "--dim", DIM, cwd=tmp_path)
    records = [
        {"key": f"k{index}", "vector": vector(index), "payload": {"i": index}}
        for index in (3, 1, 2)
    ]
    batch = tmp_path / "batch.jsonl"
    batch.write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    run_json("put-many", db, "--file", batch, cwd=tmp_path)
    run_json(
        "export",
        db,
        portable,
        "--sort-keys",
        "--no-timestamps",
        cwd=tmp_path,
    )

    manifest = read_manifest(portable)
    assert "created" not in manifest
    assert manifest["keys"] == ["k1", "k2", "k3"]


def test_cli_json_errors_for_missing_key_and_database(tmp_path):
    db = tmp_path / "db.npz"
    run_json("init", db, "--dim", DIM, cwd=tmp_path)

    missing = run_json("get", db, "--key", "nope", expect=3, cwd=tmp_path)
    assert missing["ok"] is False
    assert missing["command"] == "get"
    assert missing["error"]["code"] == "not_found"

    no_db = run_json("stats", tmp_path / "missing.npz", expect=3, cwd=tmp_path)
    assert no_db["error"]["code"] == "not_found"


def test_cli_rejects_bad_vectors_and_payloads(tmp_path):
    db = tmp_path / "db.npz"
    run_json("init", db, "--dim", DIM, cwd=tmp_path)

    wrong_dim = run_json(
        "put", db, "--key", "a", "--vector", "[1, 2]", expect=2, cwd=tmp_path
    )
    assert wrong_dim["error"]["code"] == "validation"
    assert "dim" in wrong_dim["error"]["message"]

    bad_json = run_json(
        "put", db, "--key", "a", "--vector", "not-json", expect=2, cwd=tmp_path
    )
    assert bad_json["error"]["code"] == "validation"

    huge = "[" + ",".join(["9" * 400] + ["0"] * (DIM - 1)) + "]"
    overflow = run_json(
        "put", db, "--key", "a", "--vector", huge, expect=2, cwd=tmp_path
    )
    assert overflow["error"]["code"] == "validation"

    bad_payload = run_json(
        "put",
        db,
        "--key",
        "a",
        "--vector",
        json.dumps(vector(0)),
        "--payload",
        "{broken",
        expect=2,
        cwd=tmp_path,
    )
    assert bad_payload["error"]["code"] == "validation"

    nan_payload = run_json(
        "put",
        db,
        "--key",
        "a",
        "--vector",
        json.dumps(vector(0)),
        "--payload",
        "NaN",
        expect=2,
        cwd=tmp_path,
    )
    assert nan_payload["error"]["code"] == "validation"

    usage = run_json("bogus", expect=2, cwd=tmp_path)
    assert usage["error"]["code"] == "validation"


def test_cli_locked_database_exits_4(tmp_path):
    db = tmp_path / "db.npz"
    run_json("init", db, "--dim", DIM, cwd=tmp_path)
    holder = MyceliumDB.open(db)
    try:
        locked = run_json(
            "put",
            db,
            "--key",
            "x",
            "--vector",
            json.dumps(vector(0)),
            expect=4,
            cwd=tmp_path,
        )
    finally:
        holder.close()
    assert locked["error"]["code"] == "locked"


def test_cli_rejects_corrupt_and_truncated_portable_snapshots(tmp_path):
    db = tmp_path / "db.npz"
    portable = tmp_path / "db.mycs"
    run_json("init", db, "--dim", DIM, cwd=tmp_path)
    run_json(
        "put", db, "--key", "a", "--vector", json.dumps(vector(0)), cwd=tmp_path
    )
    run_json("export", db, portable, cwd=tmp_path)

    raw = portable.read_bytes()
    corrupt = tmp_path / "corrupt.mycs"
    damaged = bytearray(raw)
    damaged[-1] ^= 0xFF
    corrupt.write_bytes(bytes(damaged))
    result = run_json("verify", corrupt, expect=5, cwd=tmp_path)
    assert result["error"]["code"] == "integrity"

    truncated = tmp_path / "truncated.mycs"
    truncated.write_bytes(raw[:-5])
    result = run_json("verify", truncated, expect=5, cwd=tmp_path)
    assert result["error"]["code"] == "integrity"

    result = run_json("import", corrupt, tmp_path / "bad.npz", expect=5, cwd=tmp_path)
    assert result["error"]["code"] == "integrity"

    local = tmp_path / "local-bad.npz"
    local.write_bytes(db.read_bytes()[: db.stat().st_size // 2])
    result = run_json("verify", local, expect=5, cwd=tmp_path)
    assert result["error"]["code"] == "integrity"


def test_cli_conflicts_on_existing_targets(tmp_path):
    db = tmp_path / "db.npz"
    portable = tmp_path / "db.mycs"
    backup = tmp_path / "backup.npz"
    run_json("init", db, "--dim", DIM, cwd=tmp_path)
    run_json(
        "put", db, "--key", "a", "--vector", json.dumps(vector(0)), cwd=tmp_path
    )
    run_json("export", db, portable, cwd=tmp_path)
    run_json("backup", db, backup, cwd=tmp_path)

    conflict = run_json("init", db, "--dim", DIM, expect=4, cwd=tmp_path)
    assert conflict["error"]["code"] == "conflict"

    conflict = run_json(
        "import", portable, db, expect=4, cwd=tmp_path
    )
    assert conflict["error"]["code"] == "conflict"

    conflict = run_json("restore", backup, db, expect=4, cwd=tmp_path)
    assert conflict["error"]["code"] == "conflict"

    forced = run_json("restore", backup, db, "--force", cwd=tmp_path)
    assert forced["count"] == 1


def test_put_many_accepts_json_array_and_rejects_duplicates(tmp_path):
    db = tmp_path / "db.npz"
    run_json("init", db, "--dim", DIM, cwd=tmp_path)

    batch = tmp_path / "batch.json"
    batch.write_text(
        json.dumps(
            [
                {"key": "a", "vector": vector(0), "payload": {"n": 0}},
                {"key": "b", "vector": vector(1)},
            ]
        ),
        encoding="utf-8",
    )
    result = run_json("put-many", db, "--file", batch, cwd=tmp_path)
    assert result["written"] == 2
    assert result["count"] == 2

    duplicate = tmp_path / "duplicate.json"
    duplicate.write_text(
        json.dumps(
            [
                {"key": "c", "vector": vector(0)},
                {"key": "c", "vector": vector(1)},
            ]
        ),
        encoding="utf-8",
    )
    result = run_json("put-many", db, "--file", duplicate, expect=2, cwd=tmp_path)
    assert result["error"]["code"] == "validation"


def test_import_reads_packed_d4_portable(tmp_path):
    source = tmp_path / "d4.npz"
    portable = tmp_path / "d4.mycs"
    target = tmp_path / "d4-copy.npz"
    vectors = np.arange(3 * 4, dtype=float).reshape(3, 4) / 10
    with MyceliumDB.open(
        source, dim=4, compact=True, compact_codec="packed-d4", auto_flush=False
    ) as db:
        db.put_many(["x", "y", "z"], vectors, [{"i": 0}, {"i": 1}, {"i": 2}])
        db.export_portable(portable)

    created = run_json(
        "init",
        tmp_path / "d4-cli.npz",
        "--dim",
        "4",
        "--compact",
        "--codec",
        "packed-d4",
        cwd=tmp_path,
    )
    assert created["codec"] == "packed-d4"
    run_json(
        "put",
        tmp_path / "d4-cli.npz",
        "--key",
        "a",
        "--vector",
        "[1, 2, 3, 4]",
        cwd=tmp_path,
    )
    exported = run_json(
        "export", tmp_path / "d4-cli.npz", tmp_path / "d4-cli.mycs", cwd=tmp_path
    )
    assert exported["format"] == "MYCS3"

    result = run_json("import", portable, target, cwd=tmp_path)
    assert result["count"] == 3
    assert result["dim"] == 4
    assert run_json("verify", target, cwd=tmp_path)["ok"] is True
    assert run_json("get", target, "--key", "y", cwd=tmp_path)["payload"] == {"i": 1}


def test_import_reads_packed_e8_portable(tmp_path):
    source = tmp_path / "base.npz"
    portable = tmp_path / "base.mycs"
    target = tmp_path / "base-copy.npz"
    vectors = np.arange(3 * 8, dtype=float).reshape(3, 8) / 10
    with MyceliumDB.open(
        source, dim=8, compact=True, compact_codec="packed-e8", auto_flush=False
    ) as db:
        db.put_many(["x", "y", "z"], vectors, [{"i": 0}, {"i": 1}, {"i": 2}])
        db.export_portable(portable)

    result = run_json("import", portable, target, cwd=tmp_path)
    assert result["count"] == 3
    assert result["dim"] == 8
    assert run_json("verify", target, cwd=tmp_path)["ok"] is True
    assert run_json("get", target, "--key", "y", cwd=tmp_path)["payload"] == {"i": 1}
    assert run_json("stats", target, cwd=tmp_path)["codec"] == "packed-e8"


def test_human_output_and_global_json_flag(tmp_path):
    db = tmp_path / "db.npz"
    created = run("init", db, "--dim", DIM, cwd=tmp_path)
    assert created.stdout.startswith("created ")

    written = run(
        "put", db, "--key", "a", "--vector", json.dumps(vector(0)), cwd=tmp_path
    )
    assert written.stdout.startswith("put a")

    fetched = run("get", db, "--key", "a", cwd=tmp_path)
    assert "vector:" in fetched.stdout
    assert "payload:" in fetched.stdout

    missing = run("get", db, "--key", "nope", expect=3, cwd=tmp_path)
    assert "not found" in missing.stderr

    proc = subprocess.run(
        [sys.executable, "-m", "mycelium", "--json", "stats", str(db)],
        cwd=tmp_path,
        env=ENV,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["command"] == "stats"


def test_cli_imports_no_research_modules():
    code = (
        "import sys, mycelium.cli; "
        "print(any(name in sys.modules for name in ('experiments', 'web', 'functions')))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=ENV,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "False"


def test_verify_legacy_portable_formats(tmp_path):
    from mycelium.portable import export_snapshot

    db = tmp_path / "db.npz"
    run_json("init", db, "--dim", DIM, cwd=tmp_path)
    run_json(
        "put", db, "--key", "a", "--vector", json.dumps(vector(0)), cwd=tmp_path
    )
    for name, options in (
        ("v1.mycs", {"compress": False}),
        ("v2.mycs", {"checksum": False}),
    ):
        output = tmp_path / name
        export_snapshot(db, output, fsync=False, **options)
        result = run_json("verify", output, cwd=tmp_path)
        assert result["kind"] == "portable"
        assert result["format"] in {"MYCS1", "MYCS2"}
        assert result["ok"] is True


def test_cli_search_uses_a_calibration_receipt(tmp_path):
    db = tmp_path / "calibrated.npz"
    run_json(
        "init",
        db,
        "--dim",
        DIM,
        "--index",
        "e8ivf",
        "--nlist",
        "2",
        "--nprobe",
        "1",
        cwd=tmp_path,
    )
    records = [
        {"key": f"k{index}", "vector": vector(index)} for index in range(6)
    ]
    batch = tmp_path / "calibrated.jsonl"
    batch.write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    run_json("put-many", db, "--file", batch, cwd=tmp_path)
    receipt = tmp_path / "calibration.json"
    receipt.write_text(
        json.dumps(
            {
                "schema": "mycelium-search-perf@1",
                "index": "e8ivf",
                "corpus": {"name": "cli", "dim": DIM, "count": 6},
                "rows": [
                    {
                        "plan": {
                            "kind": "fixed",
                            "nprobe": 1,
                            "candidates": 2,
                        },
                        "recall_at_10": 0.9,
                        "p50_ms": 0.1,
                        "p99_ms": 0.2,
                        "qps": 1000,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    result = run_json(
        "search",
        db,
        "--vector",
        json.dumps(vector(0)),
        "--budget",
        json.dumps({"recall_target": 0.9}),
        "--calibration",
        receipt,
        cwd=tmp_path,
    )

    assert result["budget"]["nprobe"] == 1
    assert result["budget"]["candidates"] == 2
    assert result["budget"]["estimated_recall"] == 0.9
    assert result["budget"]["recall_target_met"] is True


def test_cli_search_where_filters_and_validates(tmp_path):
    db = tmp_path / "db.npz"
    run_json("init", db, "--dim", DIM, cwd=tmp_path)
    records = [
        {
            "key": f"k{index}",
            "vector": vector(index),
            "payload": {"bucket": index % 2, "source": "a" if index < 3 else "b"},
        }
        for index in range(6)
    ]
    batch = tmp_path / "records.jsonl"
    batch.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")
    run_json("put-many", db, "--file", batch, cwd=tmp_path)

    hits = run_json(
        "search",
        db,
        "--vector",
        json.dumps(vector(0)),
        "-k",
        "4",
        "--where",
        json.dumps({"bucket": 1}),
        cwd=tmp_path,
    )
    assert [hit["key"] for hit in hits["results"]] == ["k1", "k3", "k5"]
    assert hits["where"] == {"bucket": 1}

    compound = run_json(
        "search",
        db,
        "--vector",
        json.dumps(vector(0)),
        "-k",
        "2",
        "--where",
        json.dumps({"$and": [{"bucket": 1}, {"source": "b"}]}),
        cwd=tmp_path,
    )
    assert [hit["key"] for hit in compound["results"]] == ["k3", "k5"]

    empty = run_json(
        "search",
        db,
        "--vector",
        json.dumps(vector(0)),
        "--where",
        json.dumps({"bucket": 99}),
        cwd=tmp_path,
    )
    assert empty["results"] == []

    explained = run_json(
        "search",
        db,
        "--vector",
        json.dumps(vector(0)),
        "--where",
        json.dumps({"bucket": 1}),
        "--explain",
        cwd=tmp_path,
    )
    assert explained["plan"] == {
        "mode": "index",
        "indexed": True,
        "candidate_count": 3,
    }
    budgeted = run_json(
        "search",
        db,
        "--vector",
        json.dumps(vector(0)),
        "--budget",
        json.dumps({"bytes_budget": 1}),
        cwd=tmp_path,
    )
    assert budgeted["budget"]["budget_met"] is False
    assert budgeted["budget"]["fallback"] == "bytes_budget_exceeded"

    scanned = run_json(
        "search",
        db,
        "--vector",
        json.dumps(vector(0)),
        "--where",
        json.dumps({"bucket": {"$ne": 1}}),
        "--explain",
        cwd=tmp_path,
    )
    assert scanned["plan"] == {
        "mode": "index",
        "indexed": True,
        "candidate_count": 3,
    }

    invalid_json = run_json(
        "search", db, "--vector", json.dumps(vector(0)), "--where", "{", expect=2, cwd=tmp_path
    )
    assert invalid_json["error"]["code"] == "validation"
    invalid_operator = run_json(
        "search",
        db,
        "--vector",
        json.dumps(vector(0)),
        "--where",
        json.dumps({"bucket": {"$bogus": 1}}),
        expect=2,
        cwd=tmp_path,
    )
    assert "unknown" in invalid_operator["error"]["message"]


def test_cli_export_mycs4(tmp_path):
    db = tmp_path / "db.npz"
    output = tmp_path / "db.mycs4"
    run_json("init", db, "--dim", DIM, cwd=tmp_path)
    run_json(
        "put",
        db,
        "--key",
        "a",
        "--vector",
        json.dumps(vector(0)),
        "--payload",
        json.dumps({"title": "alpha"}),
        cwd=tmp_path,
    )
    exported = run_json(
        "export", db, output, "--format", "mycs4", cwd=tmp_path
    )
    assert exported["format"] == "MYCS4"
    assert output.read_bytes().startswith(b"MYCS4\n")
    imported = tmp_path / "copy.npz"
    assert run_json("import", output, imported, cwd=tmp_path)["count"] == 1
    assert run_json("get", imported, "--key", "a", cwd=tmp_path)["payload"] == {
        "title": "alpha"
    }


def test_cli_lane_catalog_add_list_show_and_release(tmp_path):
    root = tmp_path / "lanes"
    spec = {
        "kernel": "e8",
        "dim": 8,
        "base_bits": 6,
        "residual_bits": 5,
        "visibility": "private",
    }
    added = run_json(
        "lane-add",
        root,
        "--spec",
        json.dumps(spec),
        "--metadata",
        json.dumps({"owner": "me"}),
        cwd=tmp_path,
    )
    lane_id = added["lane"]["lane_id"]
    assert lane_id.endswith(".private")

    listed = run_json("lane-list", root, cwd=tmp_path)
    assert listed["count"] == 1
    assert listed["lanes"][0]["metadata"] == {"owner": "me"}
    shown = run_json("lane-show", root, lane_id, cwd=tmp_path)
    assert shown["lane"]["lane_id"] == lane_id

    released = run_json(
        "lane-release", root, lane_id, "--metadata", json.dumps({"note": "ship"}), cwd=tmp_path
    )
    public_id = released["lane"]["lane_id"]
    assert released["lane"]["visibility"] == "public"
    assert released["lane"]["metadata"]["released_from"] == lane_id
    assert run_json("lane-list", root, cwd=tmp_path)["lanes"][0]["lane_id"] == public_id
    missing = run_json("lane-show", root, lane_id, expect=3, cwd=tmp_path)
    assert missing["error"]["code"] == "not_found"


def test_cli_warm_index_persists_compact_index(tmp_path):
    db = tmp_path / "db.npz"
    run_json("init", db, "--dim", 16, "--index", "e8ivf", cwd=tmp_path)
    batch = tmp_path / "batch.jsonl"
    batch.write_text(
        "\n".join(
            json.dumps(
                {
                    "key": f"k{index}",
                    "vector": [index + offset / 10 for offset in range(16)],
                }
            )
            for index in range(64)
        )
        + "\n",
        encoding="utf-8",
    )
    run_json("put-many", db, "--file", batch, cwd=tmp_path)
    warmed = run_json("warm-index", db, cwd=tmp_path)
    assert warmed["index"] == "e8ivf"
    assert warmed["built"] is True
    stats = run_json("stats", db, cwd=tmp_path)
    assert stats["index_ready"] is True


def test_cli_builds_and_reopens_persisted_payload_index(tmp_path):
    db = tmp_path / "db.npz"
    run_json("init", db, "--dim", DIM, cwd=tmp_path)
    batch = tmp_path / "payload-batch.jsonl"
    batch.write_text(
        "\n".join(
            json.dumps(
                {
                    "key": f"k{index}",
                    "vector": vector(index),
                    "payload": {"bucket": index % 2},
                }
            )
            for index in range(8)
        )
        + "\n",
        encoding="utf-8",
    )
    run_json("put-many", db, "--file", batch, cwd=tmp_path)
    built = run_json("build-payload-index", db, cwd=tmp_path)
    assert built["built"] is True
    assert built["persisted"] is True
    assert built["fields"] == 1
    assert built["postings"] == 8
    plan = run_json(
        "search",
        db,
        "--vector",
        json.dumps(vector(0)),
        "-k",
        8,
        "--where",
        json.dumps({"bucket": 1}),
        "--explain",
        cwd=tmp_path,
    )
    assert plan["plan"]["mode"] == "index"
    assert len(plan["results"]) == 4
    stats = run_json("stats", db, cwd=tmp_path)
    assert stats["payload_index"]["built"] is True
    assert stats["payload_index"]["postings"] == 8


def test_cli_init_accepts_index_tuning(tmp_path):
    db = tmp_path / "tuned.npz"
    created = run_json(
        "init",
        db,
        "--dim",
        16,
        "--index",
        "e8ivf",
        "--nlist",
        4,
        "--nprobe",
        2,
        cwd=tmp_path,
    )
    assert created["nlist"] == 4
    assert created["nprobe"] == 2
    with MyceliumDB(db) as reopened:
        assert reopened.store._index.nlist == 4
        assert reopened.store._index.nprobe == 2
    bad = run_json(
        "init", tmp_path / "bad.npz", "--dim", 16, "--nlist", 0, expect=2, cwd=tmp_path
    )
    assert bad["error"]["code"] == "validation"


def test_cli_init_high_recall_codecs_default_to_ten_residual_bits(tmp_path):
    db = tmp_path / "hp.npz"
    created = run_json(
        "init",
        db,
        "--dim",
        64,
        "--codec",
        "packed-residual-e8-hp",
        cwd=tmp_path,
    )
    assert created["codec"] == "packed-residual-e8-hp"
    with MyceliumDB.open(db, readonly=True) as reopened:
        assert reopened.store.compact_codec == "packed-residual-e8-hp"
        assert reopened.store.residual_bits == 10

    lattice = tmp_path / "lattice.npz"
    created = run_json(
        "init",
        lattice,
        "--dim",
        64,
        "--codec",
        "packed-residual-e8-e8",
        "--residual-bits",
        12,
        cwd=tmp_path,
    )
    assert created["codec"] == "packed-residual-e8-e8"
    with MyceliumDB.open(lattice, readonly=True) as reopened:
        assert reopened.store.compact_codec == "packed-residual-e8-e8"
        assert reopened.store.residual_bits == 12
