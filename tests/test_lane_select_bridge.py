"""Tests for verified-candidate selection and opt-in first-compact lanes."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

import mycelium.lane_select as lane_select_module
from mycelium import MyceliumDB
from mycelium.lane_select import (
    LaneSelector,
    compact_codec_for_lane,
    load_verified_candidate_rows,
    recommend_verified_lane,
)
from mycelium.store.lane_spec import LaneSpec, SearchSpec


def _row(
    spec: LaneSpec,
    *,
    profile: str = "uci-iris-8",
    kind: str = "real-public-holdout",
    corpus_hash: str = "a" * 64,
    recall: float = 0.95,
    mse: float = 0.01,
    bytes_per_code: int | None = None,
    status: str = "reproduced",
    **overrides,
) -> dict:
    if bytes_per_code is None:
        bytes_per_code = int(spec.make_codec().nbytes)
    row = {
        "lane_id": spec.lane_id(),
        "spec": spec.to_dict(),
        "spec_hash": spec.spec_hash(),
        "corpus_profile": profile,
        "corpus_hash": corpus_hash,
        "corpus_kind": kind,
        "bench_backend": "compute",
        "search_profile": "flat.v1.c0.n0.rnone",
        "metrics": {
            "bytes_per_code": bytes_per_code,
            "recall_at_10": recall,
            "mse": mse,
            "self_hit": 1.0,
        },
        "verified_status": status,
        "promotion_status": "not-promoted",
        "sources": ["test.json"],
    }
    row.update(overrides)
    return row


def _write_ledger(path: Path, rows: list[dict]) -> Path:
    path.write_text(
        json.dumps(
            {
                "schema": "mycelium-codec-candidates@1",
                "description": "test ledger",
                "rows": rows,
            },
            allow_nan=False,
        ),
        encoding="utf-8",
    )
    return path


def _db_vectors(dim: int = 8, count: int = 4) -> np.ndarray:
    rng = np.random.default_rng(7)
    return rng.normal(size=(count, dim))


def test_verified_selection_prefers_bytes_then_threshold(tmp_path):
    cheap = LaneSpec("d4", 8, 4)
    accurate = LaneSpec("d4", 8, 5)
    ledger = _write_ledger(
        tmp_path / "ledger.json",
        [
            _row(cheap, bytes_per_code=10, recall=0.90, mse=0.001),
            _row(accurate, bytes_per_code=12, recall=0.99, mse=0.0005),
        ],
    )
    chosen = recommend_verified_lane(8, candidates_path=ledger)
    assert chosen["found"] is True
    assert chosen["selected_lane"] == cheap.lane_id()
    assert chosen["candidate_count"] == 2
    assert chosen["source"] == "verified-candidate-ledger"
    assert chosen["corpus_profile"] == "uci-iris-8"
    assert chosen["evidence"] == "real-public-holdout"

    threshold = recommend_verified_lane(8, candidates_path=ledger, min_recall=0.95)
    assert threshold["selected_lane"] == accurate.lane_id()
    assert threshold["candidate_count"] == 1


def test_verified_selection_tie_breaks_recall_mse_spec_hash(tmp_path):
    a = LaneSpec("d4", 8, 4)
    b = LaneSpec("d4", 8, 5)
    c = LaneSpec("e8", 8, 4, 3)
    d = LaneSpec("e8", 8, 5, 3)
    ledger = _write_ledger(
        tmp_path / "ledger.json",
        [
            _row(a, bytes_per_code=8, recall=0.95, mse=0.02),
            _row(b, bytes_per_code=8, recall=0.95, mse=0.01),
            _row(c, bytes_per_code=8, recall=0.96, mse=0.03),
            _row(d, bytes_per_code=8, recall=0.96, mse=0.03),
        ],
    )
    expected = min((c, d), key=lambda spec: spec.spec_hash())
    chosen = recommend_verified_lane(8, candidates_path=ledger)
    assert chosen["selected_lane"] == expected.lane_id()
    assert chosen["spec_hash"] == expected.spec_hash()
    assert chosen["candidate_count"] == 4


def test_verified_selection_filters_unverified_synthetic_low_recall_and_dim(tmp_path):
    real = LaneSpec("d4", 8, 4)
    other_dim = LaneSpec("d4", 16, 4)
    synthetic = LaneSpec("d4", 8, 5)
    unverified = LaneSpec("d4", 8, 6)
    tampered = LaneSpec("e8", 8, 4, 3)
    rows = [
        _row(real, recall=0.5),
        _row(other_dim, profile="uci-wine-16", recall=0.99),
        _row(
            synthetic,
            profile="fixed-64",
            kind="synthetic-fixed",
            recall=0.99,
        ),
        _row(unverified, recall=0.99, status="measured"),
        _row(tampered, recall=0.99, spec_hash="0" * 64),
        _row(real, recall=0.97, corpus_hash="b" * 64),
        {
            "lane_id": real.lane_id(),
            "spec": real.to_dict(),
            "spec_hash": real.spec_hash(),
            "corpus_profile": "uci-iris-8",
            "corpus_kind": "real-public-holdout",
            "metrics": {"bytes_per_code": 4, "mse": 0.01},
            "verified_status": "reproduced",
        },
    ]
    ledger = _write_ledger(tmp_path / "ledger.json", rows)
    assert len(load_verified_candidate_rows(ledger)) == 3
    assert len(load_verified_candidate_rows(ledger, dim=8)) == 2
    chosen = recommend_verified_lane(8, candidates_path=ledger)
    assert chosen["selected_lane"] == real.lane_id()
    assert chosen["candidate_count"] == 1
    assert chosen["metrics"]["recall_at_10"] == 0.97

    selector = LaneSelector.from_verified_candidates(ledger)
    choice = selector.select_verified(8)
    assert choice.lane_id == real.lane_id()
    assert choice.source == "verified-candidate-ledger"
    assert choice.corpus_profile == "uci-iris-8"
    assert choice.evidence == "real-public-holdout"
    assert choice.candidate_count == 1
    payload = choice.to_dict()
    assert payload["corpus_profile"] == "uci-iris-8"
    assert payload["candidate_count"] == 1
    with pytest.raises(ValueError, match="no verified lane"):
        selector.select_verified(32)


def test_verified_selection_missing_and_malformed_ledger_fail_safe(tmp_path):
    missing = tmp_path / "missing.json"
    assert load_verified_candidate_rows(missing) == []
    result = recommend_verified_lane(8, candidates_path=missing)
    assert result["found"] is False
    assert result["reason"] == "no_verified_candidate"
    assert result["candidate_count"] == 0
    assert result["source"] == "default"
    assert result["candidates_path"] is None

    malformed = tmp_path / "malformed.json"
    malformed.write_text("{not json", encoding="utf-8")
    assert load_verified_candidate_rows(malformed) == []
    assert recommend_verified_lane(8, candidates_path=malformed)["found"] is False

    wrong_shape = tmp_path / "wrong.json"
    wrong_shape.write_text('{"rows": {"not": "a list"}}', encoding="utf-8")
    assert load_verified_candidate_rows(wrong_shape) == []

    nan_file = tmp_path / "nan.json"
    nan_file.write_text('{"rows": [{"recall_at_10": NaN}]}', encoding="utf-8")
    assert load_verified_candidate_rows(nan_file) == []


def test_verified_candidates_path_resolution_cwd_then_repo(tmp_path, monkeypatch):
    spec = LaneSpec("d4", 8, 4)
    default_ledger = tmp_path / "default.json"
    cwd_ledger = tmp_path / "labs" / "data" / "codec_candidates.json"
    cwd_ledger.parent.mkdir(parents=True)
    _write_ledger(default_ledger, [_row(spec, corpus_hash="d" * 64)])
    _write_ledger(cwd_ledger, [_row(spec, corpus_hash="c" * 64)])
    monkeypatch.setattr(lane_select_module, "DEFAULT_CANDIDATES", default_ledger)
    monkeypatch.chdir(tmp_path)
    chosen = recommend_verified_lane(8)
    assert chosen["corpus_hash"] == "c" * 64
    explicit = tmp_path / "explicit.json"
    _write_ledger(explicit, [_row(spec, corpus_hash="e" * 64)])
    chosen = recommend_verified_lane(8, candidates_path=explicit)
    assert chosen["corpus_hash"] == "e" * 64


def test_compact_codec_mapping_fails_closed_for_unsupported_lanes():
    assert compact_codec_for_lane(LaneSpec("d4", 8, 4)) == {
        "compact_codec": "packed-d4",
        "compact_bits": 4,
        "residual_bits": 0,
    }
    assert compact_codec_for_lane(LaneSpec("e8", 8, 4, 3)) == {
        "compact_codec": "packed-residual-e8",
        "compact_bits": 4,
        "residual_bits": 3,
    }
    assert compact_codec_for_lane(LaneSpec("e8", 8, 4, 2)) == {
        "compact_codec": "packed-residual-e8",
        "compact_bits": 4,
        "residual_bits": 2,
    }
    assert compact_codec_for_lane(
        LaneSpec("e8", 8, 4, 3, transform="hadamard", transform_seed=123)
    ) is None
    assert compact_codec_for_lane(
        LaneSpec("d4", 8, 4, search=SearchSpec(policy="exact"))
    ) is None


def test_compact_select_lane_new_collection_applies_and_persists(tmp_path):
    spec = LaneSpec("e8", 8, 4, 3)
    ledger = _write_ledger(tmp_path / "ledger.json", [_row(spec)])
    path = tmp_path / "db.npz"
    with MyceliumDB.open(
        path, dim=8, compact=True, auto_flush=False, fsync=False
    ) as db:
        db.put_many(["a", "b", "c"], _db_vectors(8, 3), [{"i": 0}, {"i": 1}, {"i": 2}])
        info = db.compact(select_lane=True, candidates_path=ledger)
        record = info["lane_selection"]
        assert record["schema"] == "mycelium-lane-selection@1"
        assert record["applied"] is True
        assert record["selected_lane"] == spec.lane_id()
        assert record["candidate_lane"] == spec.lane_id()
        assert record["default_lane"] is False
        assert record["reason"] == "verified_candidate_selected"
        assert record["candidate_spec_hash"] == spec.spec_hash()
        assert record["corpus_profile"] == "uci-iris-8"
        assert record["evidence"] == "real-public-holdout"
        assert record["candidate_count"] == 1
        assert record["source"] == "verified-candidate-ledger"
        assert db.store.compact_codec == "packed-residual-e8"
        assert db.store.compact_bits == 4
        assert db.store.residual_bits == 3
        assert db.lane_selection == record
        assert db.stats()["lane_selection"] == record

    with np.load(path, allow_pickle=False) as archive:
        meta = json.loads(str(archive["meta"]))
        compact_meta = meta["compact"]
        assert compact_meta["codec"] == "packed-residual-e8"
        assert compact_meta["base_bits"] == 4
        assert compact_meta["residual_bits"] == 3
        assert compact_meta["lane_selection"]["reason"] == "verified_candidate_selected"

    with MyceliumDB.open(path, dim=8, fsync=False) as reopened:
        assert reopened.stats()["codec"] == "packed-residual-e8"
        assert reopened.stats()["lane_selection"] == record
        assert reopened.lane_selection == record
        hits = reopened.search(_db_vectors(8, 3)[0], k=2)
        assert len(hits) == 2


def test_compact_select_lane_maps_d4_and_no_candidate_keeps_default(tmp_path):
    d4 = LaneSpec("d4", 8, 4)
    ledger = _write_ledger(tmp_path / "d4.json", [_row(d4)])
    path = tmp_path / "d4.npz"
    with MyceliumDB.open(
        path, dim=8, compact=True, auto_flush=False, fsync=False
    ) as db:
        db.put("a", _db_vectors(8, 1)[0])
        info = db.compact(select_lane=True, candidates_path=ledger)
        assert info["lane_selection"]["selected_lane"] == d4.lane_id()
        assert db.store.compact_codec == "packed-d4"
        assert db.store.compact_bits == 4
        assert db.store.residual_bits == 0
    with MyceliumDB.open(path, dim=8, fsync=False) as reopened:
        assert reopened.stats()["lane_selection"]["selected_lane"] == d4.lane_id()

    empty = _write_ledger(tmp_path / "empty.json", [])
    default_path = tmp_path / "default.npz"
    with MyceliumDB.open(
        default_path, dim=8, compact=True, auto_flush=False, fsync=False
    ) as db:
        default_codec = db.store.compact_codec
        default_bits = db.store.compact_bits
        default_residual = db.store.residual_bits
        db.put("a", _db_vectors(8, 1)[0])
        info = db.compact(select_lane=True, candidates_path=empty)
        record = info["lane_selection"]
        assert record["applied"] is False
        assert record["selected_lane"] is None
        assert record["default_lane"] is True
        assert record["reason"] == "no_verified_candidate"
        assert record["source"] == "default"
        assert record["candidate_count"] == 0
        assert db.store.compact_codec == default_codec
        assert db.store.compact_bits == default_bits
        assert db.store.residual_bits == default_residual
    with MyceliumDB.open(default_path, dim=8, fsync=False) as reopened:
        assert reopened.stats()["lane_selection"]["reason"] == "no_verified_candidate"
        assert reopened.stats()["codec"] == default_codec


def test_compact_select_lane_unsupported_candidate_stays_default(tmp_path):
    spec = LaneSpec(
        "e8", 8, 4, 3, transform="hadamard", transform_seed=123
    )
    ledger = _write_ledger(tmp_path / "ledger.json", [_row(spec)])
    path = tmp_path / "db.npz"
    with MyceliumDB.open(
        path, dim=8, compact=True, auto_flush=False, fsync=False
    ) as db:
        default_codec = db.store.compact_codec
        db.put("a", _db_vectors(8, 1)[0])
        info = db.compact(select_lane=True, candidates_path=ledger)
        record = info["lane_selection"]
        assert record["applied"] is False
        assert record["selected_lane"] is None
        assert record["default_lane"] is True
        assert record["reason"] == "candidate_unsupported"
        assert record["candidate_lane"] == spec.lane_id()
        assert record["candidate_spec_hash"] == spec.spec_hash()
        assert record["source"] == "default"
        assert db.store.compact_codec == default_codec
    with MyceliumDB.open(path, dim=8, fsync=False) as reopened:
        assert reopened.stats()["lane_selection"]["reason"] == "candidate_unsupported"
        assert reopened.stats()["codec"] == default_codec


def test_compact_select_lane_existing_collection_is_never_rewritten(tmp_path):
    new_spec = LaneSpec("d4", 8, 4)
    ledger = _write_ledger(tmp_path / "ledger.json", [_row(new_spec)])
    path = tmp_path / "existing.npz"
    with MyceliumDB.open(
        path, dim=8, compact=True, auto_flush=False, fsync=False
    ) as db:
        db.put_many(
            ["a", "b"],
            _db_vectors(8, 2),
            [{"i": 0}, {"i": 1}],
        )
        db.compact()
        original_codec = db.store.compact_codec
        original_bits = db.store.compact_bits
        original_residual = db.store.residual_bits

    with MyceliumDB.open(path, dim=8, fsync=False) as db:
        # Even with pending changes, the existing collection keeps its lane.
        original_a = db.get("a")[0].copy()
        db.put("c", _db_vectors(8, 3)[2], {"i": 2})
        info = db.compact(select_lane=True, candidates_path=ledger)
        record = info["lane_selection"]
        assert record["applied"] is False
        assert record["selected_lane"] is None
        assert record["default_lane"] is True
        assert record["reason"] == "existing_collection_unchanged"
        assert record["source"] == "default"
        assert db.store.compact_codec == original_codec
        assert db.store.compact_bits == original_bits
        assert db.store.residual_bits == original_residual
        assert db.lane_selection is None
        assert np.allclose(db.get("a")[0], original_a)
        assert db.stats()["lane_selection"] is None

    with np.load(path, allow_pickle=False) as archive:
        meta = json.loads(str(archive["meta"]))
        assert meta["compact"]["codec"] == original_codec
        assert meta["compact"]["base_bits"] == original_bits
        assert meta["compact"]["residual_bits"] == original_residual
        assert "lane_selection" not in meta["compact"]


def test_compact_select_lane_preserves_existing_selection_record(tmp_path):
    first_spec = LaneSpec("e8", 8, 4, 3)
    other_spec = LaneSpec("d4", 8, 4)
    first_ledger = _write_ledger(tmp_path / "first.json", [_row(first_spec)])
    other_ledger = _write_ledger(tmp_path / "other.json", [_row(other_spec)])
    path = tmp_path / "selected.npz"
    with MyceliumDB.open(
        path, dim=8, compact=True, auto_flush=False, fsync=False
    ) as db:
        db.put("a", _db_vectors(8, 1)[0])
        first = db.compact(select_lane=True, candidates_path=first_ledger)[
            "lane_selection"
        ]
        assert first["applied"] is True

    with MyceliumDB.open(path, dim=8, fsync=False) as db:
        info = db.compact(select_lane=True, candidates_path=other_ledger)
        record = info["lane_selection"]
        assert record["applied"] is False
        assert record["reason"] == "existing_collection_unchanged"
        assert record["selected_lane"] == first_spec.lane_id()
        assert db.store.compact_codec == "packed-residual-e8"
        assert db.store.compact_bits == 4
        assert db.store.residual_bits == 3
    with np.load(path, allow_pickle=False) as archive:
        meta = json.loads(str(archive["meta"]))
        stored = meta["compact"]["lane_selection"]
        assert stored == first


def test_compact_select_lane_disabled_and_default_opt_out(tmp_path):
    spec = LaneSpec("d4", 8, 4)
    ledger = _write_ledger(tmp_path / "ledger.json", [_row(spec)])
    non_compact_path = tmp_path / "plain.npz"
    with MyceliumDB.open(
        non_compact_path,
        dim=8,
        compact=False,
        auto_flush=False,
        fsync=False,
    ) as db:
        db.put("a", _db_vectors(8, 1)[0])
        info = db.compact(select_lane=True, candidates_path=ledger)
        record = info["lane_selection"]
        assert record["applied"] is False
        assert record["reason"] == "compact_disabled"
        assert record["selected_lane"] is None
        assert record["default_lane"] is True
        assert db.store.compact is False
        assert db.lane_selection is None

    opt_out_path = tmp_path / "optout.npz"
    with MyceliumDB.open(
        opt_out_path, dim=8, compact=True, auto_flush=False, fsync=False
    ) as db:
        db.put("a", _db_vectors(8, 1)[0])
        info = db.compact()
        assert "lane_selection" not in info
        assert db.lane_selection is None
        assert db.stats()["lane_selection"] is None
    with np.load(opt_out_path, allow_pickle=False) as archive:
        meta = json.loads(str(archive["meta"]))
        assert "lane_selection" not in meta["compact"]


def test_compact_select_lane_rejects_bad_min_recall(tmp_path):
    ledger = _write_ledger(tmp_path / "ledger.json", [])
    path = tmp_path / "db.npz"
    with MyceliumDB.open(
        path, dim=8, compact=True, auto_flush=False, fsync=False
    ) as db:
        for bad in (-0.1, 1.1, float("nan"), True):
            with pytest.raises(ValueError, match="min_recall"):
                db.compact(
                    select_lane=True,
                    candidates_path=ledger,
                    min_recall=bad,
                )
        with pytest.raises(ValueError, match="min_recall"):
            recommend_verified_lane(8, candidates_path=ledger, min_recall=True)


def test_compact_select_lane_after_empty_init_snapshot_applies(tmp_path):
    spec = LaneSpec("d4", 8, 6)
    ledger = _write_ledger(tmp_path / "ledger.json", [_row(spec)])
    path = tmp_path / "init-empty.npz"
    with MyceliumDB.open(
        path, dim=8, compact=True, auto_flush=False, fsync=False
    ):
        pass
    assert path.exists()
    with MyceliumDB.open(
        path, dim=8, compact=True, auto_flush=False, fsync=False
    ) as db:
        db.put_many(
            ["a", "b"],
            _db_vectors(8, 2),
            [{"i": 0}, {"i": 1}],
        )
        info = db.compact(select_lane=True, candidates_path=ledger)
        record = info["lane_selection"]
        assert record["applied"] is True
        assert record["selected_lane"] == spec.lane_id()
        assert db.store.compact_codec == "packed-d4"
        assert db.store.compact_bits == 6
    with MyceliumDB.open(path, dim=8, fsync=False) as reopened:
        assert reopened.stats()["lane_selection"]["selected_lane"] == spec.lane_id()
        assert len(reopened) == 2


def test_compact_select_lane_skips_unsupported_best_for_compatible(tmp_path):
    unsupported = LaneSpec(
        "d4", 8, 4, search=SearchSpec(policy="ivf", candidate_budget=64, nprobe=4, rerank="exact")
    )
    compatible = LaneSpec("e8", 8, 4, 3)
    ledger = _write_ledger(
        tmp_path / "mixed.json",
        [
            _row(unsupported, bytes_per_code=4, recall=0.99),
            _row(compatible, bytes_per_code=12, recall=0.96),
        ],
    )
    path = tmp_path / "mixed.npz"
    with MyceliumDB.open(
        path, dim=8, compact=True, auto_flush=False, fsync=False
    ) as db:
        db.put("a", _db_vectors(8, 1)[0])
        info = db.compact(select_lane=True, candidates_path=ledger)
        record = info["lane_selection"]
        assert record["applied"] is True
        assert record["selected_lane"] == compatible.lane_id()
        assert record["candidate_count"] == 1
        assert db.store.compact_codec == "packed-residual-e8"
