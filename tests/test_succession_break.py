"""T54 adversarial tests: try to falsify the storage succession claim.

Each test targets one way a generation could silently change the corpus or
accept a corrupt artifact. A documented limitation is asserted as a rejection,
never as silent success.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from experiments.succession_proof import D4, E8, EXACT, SHARDED, make_corpus
from mycelium.db import MyceliumDB
from mycelium.portable import export_snapshot, read_manifest, read_snapshot
from mycelium.store.kv import MyceliumKV
from mycelium.store.sharding import ShardedDB
from mycelium.store.succession import (
    Generation,
    export_portable,
    migrate,
    read_generation,
    verify_generation,
    verify_portable,
    write_generation,
)


def _corpus(count: int = 12, dim: int = 16, seed: int = 5):
    rng = np.random.default_rng(seed)
    keys = [f"doc-{index:03d}" for index in range(count)]
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    payloads = [{"id": key, "bucket": index % 3} for index, key in enumerate(keys)]
    return keys, vectors, payloads


def _tree_hashes(root) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(Path(root).rglob("*"))
        if path.is_file()
    }


def _write_manifest(root, mutate) -> None:
    path = Path(root) / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    mutate(manifest)
    path.write_text(json.dumps(manifest), encoding="utf-8")


# ---------------------------------------------------------------- payload drift


def test_payload_mutation_in_the_expected_corpus_is_rejected(tmp_path):
    keys, vectors, payloads = _corpus()
    path = write_generation(tmp_path / "exact.myc", EXACT, keys, vectors, payloads)
    verify_generation(path, EXACT, keys, vectors, payloads)

    mutated = [dict(payload) for payload in payloads]
    mutated[1]["bucket"] = 99
    with pytest.raises(AssertionError, match="payloads changed"):
        verify_generation(path, EXACT, keys, vectors, mutated)


def test_payload_mutation_on_disk_is_rejected(tmp_path):
    keys, vectors, payloads = _corpus()
    path = write_generation(tmp_path / "exact.myc", EXACT, keys, vectors, payloads)
    with MyceliumDB.open(path, dim=vectors.shape[1]) as db:
        db.put(keys[0], vectors[0], {"id": "tampered"})
    with pytest.raises(AssertionError, match="payloads changed"):
        verify_generation(path, EXACT, keys, vectors, payloads)


# ------------------------------------------------------------------- key sets


def test_missing_extra_and_duplicate_key_sets_are_rejected(tmp_path):
    keys, vectors, payloads = _corpus()
    path = write_generation(tmp_path / "exact.myc", EXACT, keys, vectors, payloads)

    with pytest.raises(AssertionError, match="missing"):
        verify_generation(path, EXACT, keys[:-1], vectors[:-1], payloads[:-1])

    extra_keys = keys + ["ghost"]
    extra_vectors = np.vstack([vectors, vectors[:1]])
    with pytest.raises(AssertionError, match="extra"):
        verify_generation(path, EXACT, extra_keys, extra_vectors, payloads + [{}])

    with pytest.raises(ValueError, match="duplicate"):
        verify_generation(
            path, EXACT, keys + [keys[0]], np.vstack([vectors, vectors[:1]]), payloads + [payloads[0]]
        )

    with pytest.raises(ValueError, match="duplicate"):
        write_generation(
            tmp_path / "dup.myc",
            EXACT,
            keys + [keys[0]],
            np.vstack([vectors, vectors[:1]]),
            payloads + [payloads[0]],
        )
    assert not (tmp_path / "dup.myc").exists()


def test_empty_corpus_round_trips_every_generation(tmp_path):
    dim = 16
    empty = np.empty((0, dim), dtype=np.float32)

    for generation, name in ((EXACT, "exact"), (E8, "e8"), (SHARDED, "shard")):
        path = write_generation(tmp_path / name, generation, [], empty, [])
        evidence = verify_generation(path, generation, [], empty, [])
        assert evidence.count == 0
        assert evidence.vector_mse == 0.0
        assert evidence.max_abs_error == 0.0
        assert evidence.recall_at_k == 1.0

    migrated = migrate(tmp_path / "e8", E8, tmp_path / "chained", SHARDED, dim)
    assert verify_generation(migrated, SHARDED, [], empty, []).count == 0

    portable = tmp_path / "empty.mycs"
    export_portable(tmp_path / "e8", E8, portable, dim)
    assert verify_portable(portable, [], empty, []).count == 0


def test_one_record_corpus_survives_shards_and_empty_shard_export(tmp_path):
    keys, vectors, payloads = _corpus(count=1)
    path = write_generation(tmp_path / "one-shard", SHARDED, keys, vectors, payloads)
    evidence = verify_generation(path, SHARDED, keys, vectors, payloads)
    assert evidence.count == 1

    # Three of the four shards are empty; the portable export must still work.
    manifest = export_portable(path, SHARDED, tmp_path / "one-portable", vectors.shape[1])
    assert manifest["shard_count"] == SHARDED.shards
    counts = [entry["count"] for entry in manifest["shards"]]
    assert sum(counts) == 1

    portable = tmp_path / "one.mycs"
    export_portable(
        write_generation(tmp_path / "one-e8", E8, keys, vectors, payloads),
        E8,
        portable,
        vectors.shape[1],
    )
    assert verify_portable(portable, keys, vectors, payloads).count == 1


# ------------------------------------------------- declarations and dimensions


def test_wrong_dimension_codec_and_format_version_are_rejected(tmp_path):
    keys, vectors, payloads = _corpus()
    dim = vectors.shape[1]
    path = write_generation(tmp_path / "e8.myc", E8, keys, vectors, payloads)

    with pytest.raises(ValueError, match="dimension"):
        read_generation(path, E8, dim + 8)
    with pytest.raises(ValueError, match="codec"):
        read_generation(path, D4, dim)
    with pytest.raises(ValueError, match="compact"):
        read_generation(path, EXACT, dim)
    with pytest.raises(ValueError, match="format version"):
        read_generation(
            path,
            Generation(
                "e8-v2",
                compact=True,
                codec="packed-residual-e8",
                base_bits=6,
                residual_bits=5,
                format_version=2,
            ),
            dim,
        )

    with pytest.raises(ValueError, match="format version"):
        write_generation(
            tmp_path / "v2.myc", Generation("v2", format_version=2), keys, vectors, payloads
        )
    assert not (tmp_path / "v2.myc").exists()


def test_wrong_shard_count_and_shard_codec_are_rejected(tmp_path):
    keys, vectors, payloads = _corpus()
    dim = vectors.shape[1]
    path = write_generation(tmp_path / "shards", SHARDED, keys, vectors, payloads)

    with pytest.raises(ValueError, match="shard count"):
        read_generation(path, Generation("two", compact=True, codec="packed-residual-e8", base_bits=6, residual_bits=5, shards=2), dim)
    with pytest.raises(ValueError, match="shard count"):
        ShardedDB(path, dim=dim, shards=3)
    with pytest.raises(ValueError, match="codec"):
        read_generation(
            path,
            Generation("d4-shard", compact=True, codec="packed-d4", base_bits=6, shards=SHARDED.shards),
            dim,
        )


# ---------------------------------------------------------- shard manifest


def test_corrupt_shard_manifest_is_rejected(tmp_path):
    keys, vectors, payloads = _corpus()
    dim = vectors.shape[1]
    source = write_generation(tmp_path / "shards", SHARDED, keys, vectors, payloads)

    corrupt = tmp_path / "corrupt"
    shutil.copytree(source, corrupt)
    (corrupt / "manifest.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="corrupt shard manifest"):
        ShardedDB(corrupt, dim=dim)

    wrong_schema = tmp_path / "schema"
    shutil.copytree(source, wrong_schema)
    _write_manifest(wrong_schema, lambda manifest: manifest.update(schema="other"))
    with pytest.raises(ValueError, match="schema"):
        ShardedDB(wrong_schema, dim=dim)

    wrong_spec = tmp_path / "spec"
    shutil.copytree(source, wrong_spec)
    _write_manifest(wrong_spec, lambda manifest: manifest.update(spec_hash="0" * 64))
    with pytest.raises(ValueError, match="spec hash"):
        ShardedDB(wrong_spec, dim=dim)


def test_missing_shard_file_and_altered_checksum_are_rejected(tmp_path):
    keys, vectors, payloads = _corpus()
    dim = vectors.shape[1]
    source = write_generation(tmp_path / "shards", SHARDED, keys, vectors, payloads)

    missing = tmp_path / "missing"
    shutil.copytree(source, missing)
    (missing / "shard-002.myc").unlink()
    with pytest.raises(ValueError, match="missing shard file"):
        ShardedDB(missing, dim=dim)

    altered = tmp_path / "altered"
    shutil.copytree(source, altered)
    _write_manifest(altered, lambda manifest: manifest["shards"][1].update(sha256="0" * 64))
    with pytest.raises(ValueError, match="checksum"):
        ShardedDB(altered, dim=dim)

    duplicate = tmp_path / "duplicate"
    shutil.copytree(source, duplicate)

    def _duplicate_entry(manifest):
        manifest["shards"] = [dict(manifest["shards"][0]) for _ in manifest["shards"]]
        for number, entry in enumerate(manifest["shards"]):
            entry["id"] = number

    _write_manifest(duplicate, _duplicate_entry)
    with pytest.raises(ValueError, match="duplicate shard file"):
        ShardedDB(duplicate, dim=dim)


def test_manifest_storage_codec_tamper_is_rejected(tmp_path):
    keys, vectors, payloads = _corpus()
    dim = vectors.shape[1]
    source = write_generation(tmp_path / "shards", SHARDED, keys, vectors, payloads)

    tampered = tmp_path / "tampered"
    shutil.copytree(source, tampered)
    _write_manifest(tampered, lambda manifest: manifest["storage"].update(compact_codec="packed-d4"))

    with pytest.raises(ValueError, match="codec does not match manifest"):
        ShardedDB(tampered, dim=dim)
    # A read must not quietly accept and later re-flush codes under the wrong codec.
    with pytest.raises(ValueError, match="codec does not match manifest"):
        read_generation(tampered, SHARDED, dim)


def test_shard_holding_misrouted_keys_is_rejected(tmp_path):
    keys, vectors, payloads = _corpus(count=40)
    dim = vectors.shape[1]
    source = write_generation(tmp_path / "shards", SHARDED, keys, vectors, payloads)

    spec = ShardedDB(source, dim=dim, readonly=True).spec
    foreign = next(key for key in keys if spec.shard_for(key) != 0)
    shard_path = Path(source) / "shard-000.myc"
    store = MyceliumKV.load(shard_path)
    store.put(foreign, vectors[0], {"id": foreign})
    store.flush()

    def _refresh(manifest):
        entry = manifest["shards"][0]
        entry["sha256"] = hashlib.sha256(shard_path.read_bytes()).hexdigest()
        entry["count"] = len(store)

    _write_manifest(source, _refresh)
    with pytest.raises(ValueError, match="routed elsewhere"):
        ShardedDB(source, dim=dim)


# ------------------------------------------------------------- portable file


def test_portable_checksum_truncation_and_trailing_bytes_are_rejected(tmp_path):
    keys, vectors, payloads = _corpus()
    snapshot = write_generation(tmp_path / "e8.myc", E8, keys, vectors, payloads)
    portable = tmp_path / "e8.mycs"
    export_snapshot(snapshot, portable)
    raw = portable.read_bytes()

    flipped = tmp_path / "flipped.mycs"
    body = bytearray(raw)
    body[-1] ^= 0x01
    flipped.write_bytes(bytes(body))
    with pytest.raises(ValueError, match="checksum"):
        MyceliumDB.open_portable(flipped)

    truncated = tmp_path / "truncated.mycs"
    truncated.write_bytes(raw[:-100])
    with pytest.raises(ValueError, match="truncated"):
        MyceliumDB.open_portable(truncated)

    short_manifest = tmp_path / "short-manifest.mycs"
    short_manifest.write_bytes(raw[:14])
    with pytest.raises(ValueError, match="truncated"):
        MyceliumDB.open_portable(short_manifest)

    huge_manifest = tmp_path / "huge-manifest.mycs"
    forged = bytearray(raw)
    forged[6:10] = (10**9).to_bytes(4, "little")
    huge_manifest.write_bytes(bytes(forged))
    with pytest.raises(ValueError, match="truncated"):
        MyceliumDB.open_portable(huge_manifest)

    trailing = tmp_path / "trailing.mycs"
    trailing.write_bytes(raw + b"JUNK")
    with pytest.raises(ValueError, match="trailing bytes"):
        MyceliumDB.open_portable(trailing)
    with pytest.raises(ValueError, match="trailing bytes"):
        read_snapshot(trailing)
    with pytest.raises(ValueError, match="trailing bytes"):
        read_manifest(trailing)


def test_legacy_portable_formats_reject_trailing_bytes(tmp_path):
    keys, vectors, payloads = _corpus()
    snapshot = write_generation(tmp_path / "e8.myc", E8, keys, vectors, payloads)

    for name, options in (("v1", {"compress": False}), ("v2", {"compress": True, "checksum": False})):
        target = tmp_path / f"{name}.mycs"
        export_snapshot(snapshot, target, **options)
        trailing = tmp_path / f"{name}-trailing.mycs"
        trailing.write_bytes(target.read_bytes() + b"JUNK")
        with pytest.raises(ValueError, match="trailing bytes"):
            read_snapshot(trailing)
        with pytest.raises(ValueError, match="trailing bytes"):
            read_manifest(trailing)


def test_portable_manifest_inner_trailing_bytes_are_rejected(tmp_path):
    keys, vectors, payloads = _corpus()
    snapshot = write_generation(tmp_path / "e8.myc", E8, keys, vectors, payloads)
    target = tmp_path / "v2.mycs"
    export_snapshot(snapshot, target, compress=True, checksum=False)

    raw = target.read_bytes()
    manifest_length = int.from_bytes(raw[6:10], "little")
    inflated = raw[: 10 + manifest_length] + b"ZZZZ" + raw[10 + manifest_length :]
    forged = bytearray(inflated)
    forged[6:10] = (manifest_length + 4).to_bytes(4, "little")
    inner = tmp_path / "inner.mycs"
    inner.write_bytes(bytes(forged))
    with pytest.raises(ValueError, match="trailing bytes"):
        read_snapshot(inner)


def test_exact_recall_breaks_distance_ties_by_key(tmp_path):
    dim = 8
    vectors = np.tile(np.arange(dim, dtype=np.float32), (2, 1))
    keys = ["b", "a"]
    payloads = [{"id": "b"}, {"id": "a"}]
    path = write_generation(tmp_path / "tie.npz", EXACT, keys, vectors, payloads)

    evidence = verify_generation(
        path, EXACT, keys, vectors, payloads, queries=vectors[:1], k=1
    )
    assert evidence.vector_mse == 0.0
    assert evidence.recall_at_k == 1.0


# ---------------------------------------------------------------- rollback


def test_rollback_after_chained_migration_is_byte_stable(tmp_path):
    keys, vectors, payloads = _corpus()
    dim = vectors.shape[1]
    exact = write_generation(tmp_path / "exact.myc", EXACT, keys, vectors, payloads)
    d4 = migrate(exact, EXACT, tmp_path / "d4.myc", D4, dim)

    exact_bytes = exact.read_bytes()
    d4_bytes = d4.read_bytes()
    migrate(d4, D4, tmp_path / "chained.myc", E8, dim)

    assert exact.read_bytes() == exact_bytes
    assert d4.read_bytes() == d4_bytes
    assert verify_generation(exact, EXACT, keys, vectors, payloads).vector_mse == 0.0
    assert verify_generation(d4, D4, keys, vectors, payloads).count == len(keys)


def test_sharded_reads_and_export_do_not_rewrite_the_source(tmp_path):
    keys, vectors, payloads = _corpus(count=40)
    dim = vectors.shape[1]
    source = write_generation(tmp_path / "shards", SHARDED, keys, vectors, payloads)
    before = _tree_hashes(source)

    verify_generation(source, SHARDED, keys, vectors, payloads)
    export_portable(source, SHARDED, tmp_path / "portable", dim)
    assert _tree_hashes(source) == before

    reader = ShardedDB(source, dim=dim, readonly=True)
    with pytest.raises(PermissionError, match="read-only"):
        reader.put("new", vectors[0])
    with pytest.raises(PermissionError, match="read-only"):
        reader.delete(keys[0])
    with pytest.raises(PermissionError, match="read-only"):
        reader.flush()
    reader.close()
    assert _tree_hashes(source) == before


def test_rollback_after_post_migration_mutation_returns_the_source(tmp_path):
    keys, vectors, payloads = _corpus()
    dim = vectors.shape[1]
    source = write_generation(tmp_path / "e8.myc", E8, keys, vectors, payloads)
    source_bytes = source.read_bytes()

    dynamic = migrate(source, E8, tmp_path / "dynamic.myc", E8, dim)
    added = ["doc-new-000", "doc-new-001"]
    added_vectors = np.random.default_rng(99).normal(size=(2, dim)).astype(np.float32)
    with MyceliumDB.open(dynamic, dim=dim) as db:
        db.put_many(added, added_vectors, [{"new": True}, {"new": True}])
        db.delete(keys[0])

    assert source.read_bytes() == source_bytes
    rolled_back = verify_generation(source, E8, keys, vectors, payloads)
    assert rolled_back.count == len(keys)

    surviving = [index for index, key in enumerate(keys) if key != keys[0]]
    dynamic_keys = [keys[index] for index in surviving] + added
    dynamic_vectors = np.vstack([vectors[surviving], added_vectors])
    dynamic_payloads = [payloads[index] for index in surviving] + [{"new": True}, {"new": True}]
    assert verify_generation(dynamic, E8, dynamic_keys, dynamic_vectors, dynamic_payloads).count == len(dynamic_keys)


# ------------------------------------------------------- delete and update


def test_delete_readd_and_duplicate_key_updates_stay_a_map(tmp_path):
    keys, vectors, payloads = _corpus()
    dim = vectors.shape[1]

    re_added = write_generation(tmp_path / "readd.myc", E8, keys, vectors, payloads)
    with MyceliumDB.open(re_added, dim=dim) as db:
        db.delete(keys[2])
        db.put(keys[2], vectors[2], {"id": keys[2], "re_added": True})

    with MyceliumDB.open(re_added, readonly=True) as db:
        assert len(db) == len(keys)
        assert db.keys().count(keys[2]) == 1
        assert db.get(keys[2])[1] == {"id": keys[2], "re_added": True}

    updated_payloads = [
        {"id": key, "re_added": True} if key == keys[2] else payloads[index]
        for index, key in enumerate(keys)
    ]
    evidence = verify_generation(re_added, E8, keys, vectors, updated_payloads)
    assert evidence.count == len(keys)
    assert evidence.vector_mse <= 0.5

    duplicate = tmp_path / "duplicate.npz"
    with MyceliumDB.open(duplicate, dim=dim, compact=False) as db:
        db.put_many(
            [keys[0], keys[1], keys[0]],
            np.stack([vectors[0], vectors[1], vectors[2]]),
            [{"v": 0}, {"v": 1}, {"v": 2}],
        )
    with MyceliumDB.open(duplicate, readonly=True) as db:
        assert db.keys() == [keys[0], keys[1]]
        assert db.get(keys[0])[1] == {"v": 2}
        assert np.allclose(db.get(keys[0])[0], vectors[2])

    # The store is a map: verification uses the deduplicated corpus.
    evidence = verify_generation(
        duplicate,
        EXACT,
        [keys[0], keys[1]],
        np.stack([vectors[2], vectors[1]]),
        [{"v": 2}, {"v": 1}],
    )
    assert evidence.count == 2
    assert evidence.vector_mse == 0.0
