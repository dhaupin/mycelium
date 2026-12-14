"""Fit lifecycle: receipts, explicit refit, and pre-encode fit policy."""

from __future__ import annotations

import warnings

import numpy as np
import pytest

from mycelium import FitSaturationError, FitSaturationWarning, MyceliumDB
from mycelium.portable import read_manifest
from mycelium.store.kv import MyceliumKV


def test_fit_threshold_overflow_is_rejected():
    with pytest.raises(ValueError, match="fit_saturation_threshold"):
        MyceliumKV(8, fit_saturation_threshold=10**400)


def _two_scale(dim: int = 8, count: int = 200, seed: int = 0):
    rng = np.random.default_rng(seed)
    tight = rng.normal(0.05, 0.05, size=(count, dim))
    far = rng.normal(1.0, 0.005, size=(count, dim))
    return np.vstack([tight, far]), tight, far


def _keys(count: int) -> list[str]:
    return [f"a{index}" for index in range(count)] + [
        f"b{index}" for index in range(count)
    ]


def _recall(db, matrix, k: int = 5, source=None) -> float:
    keys = db.store.keys()
    position = {key: index for index, key in enumerate(keys)}
    truth = np.argsort(
        ((matrix[:, None, :] - matrix[None, :, :]) ** 2).sum(axis=-1), axis=1
    )[:, :k]
    if source is None:
        found = [[match.key for match in db.search(query, k=k)] for query in matrix]
    else:
        found = [
            [match.key for match in db.search(query, k=k, source=source)]
            for query in matrix
        ]
    return float(
        np.mean(
            [
                len(set(expected) & {position[key] for key in actual}) / k
                for expected, actual in zip(truth, found)
            ]
        )
    )


def _open(path, dim=8, **options):
    return MyceliumDB.open(
        path,
        dim=dim,
        compact=True,
        auto_flush=False,
        compact_codec="packed-residual-e8",
        **options,
    )


def _put_split(db, matrix, tight, far):
    db.put_many(_keys(len(tight))[: len(tight)], tight, [{} for _ in tight])
    db.flush()
    db.put_many(_keys(len(tight))[len(tight) :], far, [{} for _ in far])
    db.flush()


def test_fit_receipt_survives_reload_and_export(tmp_path):
    matrix, tight, far = _two_scale()
    db = _open(tmp_path / "receipt.myc", fit_policy="ignore")
    _put_split(db, matrix, tight, far)

    stats = db.stats()
    assert stats["fit_generation"] == 0
    assert stats["fit_basis"] == "original"
    assert stats["saturation"]["coordinates"] > 0
    assert stats["reconstruction"]["rmse"] > 0
    assert len(stats["fit_sha256"]) == 64

    snapshot = tmp_path / "receipt.mycs"
    db.export_portable(snapshot)
    manifest = read_manifest(snapshot)
    assert manifest["fit_generation"] == 0
    assert manifest["fit_basis"] == "original"
    assert manifest["saturation"]["coordinates"] > 0
    assert manifest["reconstruction"]["rmse"] > 0
    db.close()

    reopened = MyceliumDB.open(tmp_path / "receipt.myc")
    assert reopened.stats()["fit_generation"] == 0
    assert reopened.stats()["fit_basis"] == "original"
    assert reopened.stats()["saturation"]["coordinates"] > 0
    assert reopened.stats()["reconstruction"]["rmse"] > 0
    reopened.close()

    portable = MyceliumDB.open_portable(snapshot)
    assert portable.stats()["fit_generation"] == 0
    assert portable.stats()["fit_basis"] == "original"
    assert portable.stats()["saturation"]["coordinates"] > 0
    assert portable.stats()["reconstruction"]["rmse"] > 0
    portable.close()


def test_refit_recovers_two_scale_from_raw_vectors(tmp_path):
    matrix, tight, far = _two_scale()
    db = _open(tmp_path / "refit.myc", fit_policy="ignore")
    _put_split(db, matrix, tight, far)
    stale = _recall(db, matrix, source="codes")
    before = db.verify()["saturation"]
    digest = db.stats()["fit_sha256"]

    report = db.refit()

    assert report["fit_generation"] == 1
    assert report["fit_basis"] == "original"
    assert report["before"]["saturation"]["coordinates"] > 0
    assert report["after"]["saturation"]["coordinates"] == 0
    assert report["fit_sha256"] != digest
    assert db.stats()["fit_generation"] == 1
    assert db.stats()["fit_basis"] == "original"
    assert db.stats()["saturation"]["coordinates"] == 0
    assert _recall(db, matrix, source="codes") > 0.9
    assert before["coordinates"] > 0
    assert db.store.log_path.stat().st_size == 0
    db.close()


def test_fit_policy_refit_prevents_clipping_before_encoding(tmp_path):
    matrix, tight, far = _two_scale()
    db = _open(tmp_path / "auto.myc", fit_policy="refit")
    db.put_many(_keys(len(tight))[: len(tight)], tight, [{} for _ in tight])
    db.flush()
    db.put_many(_keys(len(tight))[len(tight) :], far, [{} for _ in far])

    assert db.stats()["fit_generation"] == 1
    assert db.stats()["saturation"]["coordinates"] == 0
    assert _recall(db, matrix, source="codes") > 0.9
    db.close()


def test_fit_policy_error_refuses_before_write(tmp_path):
    matrix, tight, far = _two_scale(count=20)
    db = _open(tmp_path / "error.myc", fit_policy="error")
    db.put_many(_keys(len(tight))[: len(tight)], tight, [{} for _ in tight])
    db.flush()
    before = db.store.log_path.stat().st_size

    with pytest.raises(FitSaturationError, match="fit_policy=error"):
        db.put_many(_keys(len(tight))[len(tight) :], far, [{} for _ in far])

    assert len(db) == len(tight)
    assert db.store.log_path.stat().st_size == before
    assert db.stats()["fit_generation"] == 0
    db.close()


def test_fit_policy_warn_reports_once_per_generation(tmp_path):
    matrix, tight, far = _two_scale(count=20)
    db = _open(
        tmp_path / "warn.myc",
        fit_policy="warn",
        fit_saturation_threshold=0.0,
    )
    db.put_many(_keys(len(tight))[: len(tight)], tight, [{} for _ in tight])
    db.flush()

    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        db.put_many(_keys(len(tight))[len(tight) :], far, [{} for _ in far])
        db.put_many(["extra"], far[:1], [{}])

    assert sum(isinstance(item.message, FitSaturationWarning) for item in seen) == 1
    assert db.stats()["fit_generation"] == 0
    db.close()


def test_refit_after_reopen_is_explicitly_best_effort(tmp_path):
    matrix, tight, far = _two_scale(count=100)
    path = tmp_path / "reopen.myc"
    db = _open(path, fit_policy="ignore")
    _put_split(db, matrix, tight, far)
    db.close()

    reopened = MyceliumDB.open(path)
    report = reopened.refit()
    assert report["fit_basis"] == "decoded"
    assert report["after"]["basis"] == "decoded"
    reopened.close()


def test_refit_accepts_original_vectors_after_reopen(tmp_path):
    matrix, tight, far = _two_scale(count=100)
    path = tmp_path / "original.myc"
    db = _open(path, fit_policy="ignore")
    _put_split(db, matrix, tight, far)
    db.close()

    reopened = MyceliumDB.open(path)
    report = reopened.refit(vectors=matrix)
    assert report["fit_basis"] == "original"
    assert report["after"]["saturation"]["coordinates"] == 0
    assert _recall(reopened, matrix, source="codes") > 0.9
    reopened.close()


def test_write_batch_honours_refit_policy(tmp_path):
    matrix, tight, far = _two_scale(count=50)
    db = _open(tmp_path / "batch.myc", fit_policy="refit")
    db.put_many(_keys(len(tight))[: len(tight)], tight, [{} for _ in tight])
    db.flush()
    result = db.write_batch(
        [
            {"op": "put", "key": f"b{index}", "vector": far[index], "payload": {}}
            for index in range(len(far))
        ]
    )
    assert result.written == len(far)
    assert db.stats()["fit_generation"] == 1
    assert db.stats()["saturation"]["coordinates"] == 0
    assert _recall(db, matrix, source="codes") > 0.9
    db.close()


def test_old_compact_meta_reads_as_generation_zero(tmp_path):
    import json

    matrix, tight, far = _two_scale(count=20)
    path = tmp_path / "old.myc"
    db = _open(path, fit_policy="ignore")
    _put_split(db, matrix, tight, far)
    db.close()

    with np.load(path, allow_pickle=False) as data:
        arrays = {key: data[key] for key in data.files}
    meta = json.loads(str(arrays["meta"]))
    for field in (
        "fit_generation",
        "fit_sha256",
        "fit_basis",
        "saturation",
        "reconstruction",
    ):
        meta["compact"].pop(field, None)
    arrays["meta"] = np.array(json.dumps(meta))
    np.savez_compressed(path, **arrays)

    reopened = MyceliumDB.open(path)
    assert reopened.stats()["fit_generation"] == 0
    assert len(reopened.stats()["fit_sha256"]) == 64
    assert reopened.verify()["fit_generation"] == 0
    assert reopened.verify()["saturation"]["coordinates"] > 0
    reopened.close()
