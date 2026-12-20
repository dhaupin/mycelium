"""The lane receipt: a snapshot names its lane, its space, and its fit.

Three claims are pinned here:

* the lane block agrees with ``LaneSpec`` for every lane ``LaneSpec`` can name;
* a ``MYCS3`` carries the lane, the space and a saturation count, and a reopen
  answers them back;
* a store refuses a second space, and ``search(source="codes")`` answers what a
  reader of the file answers rather than the exact in-memory vectors.
"""

from __future__ import annotations

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.portable import read_manifest
from mycelium.store.lane_spec import LaneSpec
from mycelium.store.receipt import lane_block, saturation


def _corpus(n: int = 64, dim: int = 4, seed: int = 3, spread: float = 0.05):
    rng = np.random.default_rng(seed)
    return rng.normal(0.0, spread, size=(n, dim)) + 0.05


def _put(db, matrix):
    keys = [f"k{index:03d}" for index in range(len(matrix))]
    db.put_many(keys, matrix, [{"i": index} for index in range(len(matrix))])
    return keys


def test_lane_block_agrees_with_lane_spec():
    d4 = LaneSpec(kernel="d4", dim=4, base_bits=6)
    block = lane_block("packed-d4", 4, 6)
    assert block["lane_id"] == d4.lane_id()
    assert block["spec_hash"] == d4.spec_hash()

    e8 = LaneSpec(kernel="e8", dim=8, base_bits=6, residual_bits=5)
    residual = lane_block("packed-residual-e8", 8, 6, 5)
    assert residual["lane_id"] == e8.lane_id()
    assert residual["spec_hash"] == e8.spec_hash()

    # packed-e8 is the base codec with no residual; LaneSpec refuses r0.
    assert lane_block("packed-e8", 8, 6)["lane_id"] == "e8.v1.d8.b8.q6.r0"

    for kernel, codec in (
        ("e8-hp", "packed-residual-e8-hp"),
        ("e8-e8", "packed-residual-e8-e8"),
    ):
        high = LaneSpec(kernel=kernel, dim=64, base_bits=6, residual_bits=10)
        high_block = lane_block(codec, 64, 6, 10)
        assert high_block["kernel"] == kernel
        assert high_block["lane_id"] == high.lane_id()
        assert high_block["spec_hash"] == high.spec_hash()
        assert lane_block(codec, 64, 6, 2)["lane_id"].endswith(".r2")
        assert lane_block(codec, 64, 6, 16)["lane_id"].endswith(".r16")


def test_lane_block_refuses_a_width_the_kernel_cannot_take():
    with pytest.raises(ValueError, match="multiple of 8"):
        lane_block("packed-residual-e8", 12, 6, 5)
    with pytest.raises(ValueError, match="unknown mycelium codec"):
        lane_block("packed-h16", 16, 6)
    for codec in ("packed-residual-e8-hp", "packed-residual-e8-e8"):
        with pytest.raises(ValueError, match="multiple of 8"):
            lane_block(codec, 12, 6, 10)
        with pytest.raises(ValueError, match="between 2 and 16"):
            lane_block(codec, 8, 6, 1)
        with pytest.raises(ValueError, match="between 2 and 16"):
            lane_block(codec, 8, 6, 17)


def test_snapshot_declares_lane_space_and_saturation(tmp_path):
    matrix = _corpus()
    db = MyceliumDB.open(
        tmp_path / "skills.myc",
        dim=4,
        compact=True,
        auto_flush=False,
        compact_codec="packed-d4",
        space="skills@abc123",
    )
    _put(db, matrix)
    snapshot = tmp_path / "skills.mycs"
    db.export_portable(snapshot)
    assert db.stats()["scanned"] == "vectors"
    db.close()

    manifest = read_manifest(snapshot)
    assert manifest["lane"]["lane_id"] == "d4.v1.d4.b4.q6"
    assert manifest["lane"]["spec_hash"] == lane_block("packed-d4", 4, 6)["spec_hash"]
    assert manifest["space"] == "skills@abc123"
    assert manifest["saturation"]["coordinates"] == 0
    assert manifest["saturation"]["limit"] == 31

    reopened = MyceliumDB.open_portable(snapshot)
    stats = reopened.stats()
    assert stats["lane"]["lane_id"] == "d4.v1.d4.b4.q6"
    assert stats["space"] == "skills@abc123"
    assert stats["scanned"] == "codes"
    reopened.close()


@pytest.mark.parametrize(
    "codec,kernel",
    [
        ("packed-residual-e8-hp", "e8-hp"),
        ("packed-residual-e8-e8", "e8-e8"),
    ],
)
def test_high_precision_snapshot_declares_lane_receipt(tmp_path, codec, kernel):
    matrix = _corpus(n=16, dim=8, seed=7)
    db = MyceliumDB.open(
        tmp_path / "high.myc",
        dim=8,
        compact=True,
        auto_flush=False,
        compact_codec=codec,
        compact_bits=6,
        residual_bits=10,
    )
    _put(db, matrix)
    db.flush()
    spec = LaneSpec(kernel=kernel, dim=8, base_bits=6, residual_bits=10)
    expected = lane_block(codec, 8, 6, 10)
    assert db.lane == expected
    snapshot = tmp_path / "high.mycs"
    snapshot4 = tmp_path / "high.mycs4"
    db.export_portable(snapshot)
    db.export_portable(snapshot4, format="mycs4")
    db.close()

    for path in (snapshot, snapshot4):
        manifest = read_manifest(path)
        assert manifest["codec"] == codec
        assert manifest["lane"]["kernel"] == kernel
        assert manifest["lane"]["lane_id"] == spec.lane_id()
        assert manifest["lane"]["spec_hash"] == spec.spec_hash()
        assert manifest["lane"] == expected
    reopened = MyceliumDB.open_portable(snapshot)
    assert reopened.stats()["lane"] == expected
    reopened.close()


def test_scalar_int8_export_keeps_the_optional_receipt(tmp_path):
    matrix = _corpus(n=8, dim=3)
    db = MyceliumDB.open(
        tmp_path / "scalar.myc", dim=3, compact=True, auto_flush=False,
        compact_codec="scalar-int8",
    )
    _put(db, matrix)
    snapshot = tmp_path / "scalar.mycs"
    db.export_portable(snapshot)
    db.close()

    manifest = read_manifest(snapshot)
    assert manifest["lane"] is None
    assert manifest["saturation"]["total_coordinates"] == len(matrix) * 3


def test_a_second_space_is_refused(tmp_path):
    path = tmp_path / "one.myc"
    db = MyceliumDB.open(
        path, dim=4, compact=True, auto_flush=False, compact_codec="packed-d4",
        space="model-a",
    )
    _put(db, _corpus(n=8))
    db.close()

    with pytest.raises(ValueError, match="database space"):
        MyceliumDB.open(path, space="model-b")

    assert MyceliumDB.open(path, space="model-a").stats()["space"] == "model-a"


def test_a_reopen_without_a_space_keeps_the_stored_one(tmp_path):
    path = tmp_path / "keep.myc"
    db = MyceliumDB.open(
        path, dim=4, compact=True, auto_flush=False, compact_codec="packed-d4",
        space="model-a",
    )
    _put(db, _corpus(n=8))
    db.close()

    assert MyceliumDB.open(path).space == "model-a"


def test_codes_source_answers_the_decoded_corpus(tmp_path):
    matrix = _corpus()
    db = MyceliumDB.open(
        tmp_path / "codes.myc", dim=4, compact=True, auto_flush=False,
        compact_codec="packed-d4",
    )
    _put(db, matrix)
    db.flush()

    query = matrix[0]
    exact = db.search(query, k=5)
    codes = db.search(query, k=5, source="codes")
    assert [match.key for match in codes]  # the path answers

    # Rerank the decoded codes ourselves; the store's answer must agree with it.
    decoded = np.asarray(
        db.store._codec.decode_batch([bytes(code) for code in db.store._codes]),
        dtype=float,
    )
    distances = ((decoded - query[None, :]) ** 2).sum(axis=1)
    order = np.argsort(distances, kind="stable")[:5]
    assert [match.key for match in codes] == [db.store._keys[int(i)] for i in order]
    for match, index in zip(codes, order):
        assert match.distance == pytest.approx(float(distances[int(index)]), rel=1e-9)

    # Quantization moves at least one distance, or the path is not being read.
    assert any(
        abs(a.distance - b.distance) > 1e-12 for a, b in zip(exact, codes)
    )
    assert db.stats()["scanned"] == "vectors"
    db.close()


def test_codes_source_refuses_an_unflushed_store(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "raw.myc", dim=4, compact=True, auto_flush=False,
        compact_codec="packed-d4",
    )
    _put(db, _corpus(n=4))
    with pytest.raises(ValueError, match="flush first"):
        db.search(_corpus(n=1)[0], k=2, source="codes")
    db.close()


def test_a_lane_cannot_rank_the_exact_vectors(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "plain.myc", dim=4, compact=False, auto_flush=False
    )
    _put(db, _corpus(n=4))
    with pytest.raises(ValueError, match="compact database"):
        db.search(_corpus(n=1)[0], k=2, source="codes")
    db.close()


def test_optional_manifest_fields_are_forward_compatible():
    """The goldens stay frozen; a receipt may be added, nothing else."""
    from experiments.conformance.harness import _manifests_agree

    golden = {"format": "mycelium-snapshot", "count": 2, "dim": 4}
    assert _manifests_agree({**golden, "lane": {"lane_id": "d4.v1.d4.b4.q6"}}, golden)
    assert _manifests_agree({**golden, "space": None, "saturation": {}}, golden)

    assert not _manifests_agree({**golden, "base_offset": 32}, golden)
    assert not _manifests_agree({**golden, "lane": 1, "extra": 2}, golden)
    missing = {"format": "mycelium-snapshot", "count": 2}
    assert not _manifests_agree(missing, golden)
    changed = dict(golden, count=3)
    assert not _manifests_agree(changed, golden)


def test_saturation_reports_a_stale_fit(tmp_path):
    narrow = _corpus(n=32, spread=0.001)
    wide = _corpus(n=32, spread=1.0, seed=11) + 1.0
    db = MyceliumDB.open(
        tmp_path / "stale.myc", dim=4, compact=True, auto_flush=False,
        compact_codec="packed-d4",
    )
    _put(db, narrow)
    db.flush()
    keys = [f"w{index:03d}" for index in range(len(wide))]
    db.put_many(keys, wide, [{"i": index} for index in range(len(wide))])
    db.flush()

    report = db.verify()["saturation"]
    assert report is not None
    assert report["coordinates"] > 0
    assert report["vectors"] > 0
    assert report["worst_scale_ratio"] > 1.0
    assert report["total_coordinates"] == 64 * 4
    db.close()


def test_vetting_must_read_the_snapshot_not_the_live_vectors(tmp_path):
    """The writable store scans raw vectors; the artifact scans decoded codes."""
    matrix = _corpus(n=128, spread=0.01, seed=0)
    db = MyceliumDB.open(
        tmp_path / "vet.myc", dim=4, compact=True, auto_flush=False,
        compact_codec="packed-d4",
    )
    _put(db, matrix)
    db.flush()
    assert db.stats()["scanned"] == "vectors"
    exact = [[match.key for match in db.search(query, k=5)] for query in matrix]

    snapshot = tmp_path / "vet.mycs"
    db.export_portable(snapshot)
    db.close()

    reopened = MyceliumDB.open_portable(snapshot)
    assert reopened.stats()["scanned"] == "codes"
    from_codes = [
        [match.key for match in reopened.search(query, k=5)] for query in matrix
    ]
    reopened.close()

    recall = np.mean(
        [len(set(a) & set(b)) / 5 for a, b in zip(exact, from_codes)]
    )
    assert recall < 1.0
