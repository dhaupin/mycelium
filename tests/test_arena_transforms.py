"""Reviewed arena-only transforms and fit studies (T361)."""

from __future__ import annotations

import builtins
import copy
import json

import numpy as np
import pytest

from experiments.algo_arena import _evaluate_proposal_codec, run_arena
from mycelium.store.algo_registry import (
    ALGORITHM_SCHEMA,
    FIT_NAMES,
    SCHEMA_PATH,
    TRANSFORM_NAMES,
    ManifestError,
    proposal_axes,
    validate_submission,
)
from mycelium.store.codecs import make_codec
from mycelium.store.lane_spec import LaneSpec
from mycelium.store.transforms import (
    OrthogonalTransform,
    PermutationTransform,
    make_arena_transform,
    make_transform,
    permutation_order,
)


def _base_proposal(identifier: str = "d4.t361-base") -> dict:
    return {
        "schema": ALGORITHM_SCHEMA,
        "id": identifier,
        "version": 1,
        "family": "d4",
        "codec_id": "packed-d4",
        "params": {"bits": 6},
        "description": "Data-only test proposal for reviewed transforms and fits.",
    }


def _axis_proposal(
    identifier: str,
    *,
    proposal_type: str,
    transform: str = "identity",
    transform_seed: int = 0,
    fit: str = "per-block-center-scale",
) -> dict:
    proposal = _base_proposal(identifier)
    proposal.update(
        {
            "proposal_type": proposal_type,
            "transform": transform,
            "transform_seed": transform_seed,
            "fit": fit,
            "description": "Reviewed arena proposal for T361.",
        }
    )
    return proposal


def _submission_rows(receipt: dict, algorithm_id: str) -> list[dict]:
    return [row for row in receipt["results"] if row["algorithm_id"] == algorithm_id]


def test_reviewed_transforms_round_trip_and_are_orthonormal():
    dim = 16
    rng = np.random.default_rng(31)
    values = rng.normal(size=(7, dim))
    cases = [
        ("identity", 0),
        ("hadamard", 13),
        ("orthogonal", 7),
        ("permutation", 11),
        ("dct", 0),
    ]
    for name, seed in cases:
        if name == "dct":
            pytest.importorskip("scipy.fft")
        transform = make_arena_transform(name, dim, seed)
        transformed = transform.forward(values)
        assert transformed.shape == values.shape
        assert np.isfinite(transformed).all()
        restored = transform.inverse(transformed)
        assert np.allclose(restored, values, atol=1e-10, rtol=1e-10)
        matrix = transform.forward(np.eye(dim))
        assert np.allclose(matrix.T @ matrix, np.eye(dim), atol=1e-9)
        if name != "identity":
            with pytest.raises(ValueError, match="last dimension"):
                transform.forward(np.zeros((3, dim + 1)))


def test_seeded_transforms_are_deterministic_and_seed_sensitive():
    dim = 12
    orth_a = OrthogonalTransform(dim, 7)
    orth_b = OrthogonalTransform(dim, 7)
    orth_c = OrthogonalTransform(dim, 8)
    assert np.array_equal(orth_a.matrix, orth_b.matrix)
    assert not np.allclose(orth_a.matrix, orth_c.matrix)

    order_a = permutation_order(dim, 5)
    order_b = permutation_order(dim, 5)
    order_c = permutation_order(dim, 6)
    assert sorted(order_a.tolist()) == list(range(dim))
    assert np.array_equal(order_a, order_b)
    assert not np.array_equal(order_a, order_c)
    perm_a = PermutationTransform(dim, 5).forward(np.eye(dim))
    assert np.array_equal(perm_a, np.eye(dim)[:, order_a])
    assert np.array_equal(
        PermutationTransform(dim, 5).inverse(perm_a), np.eye(dim)
    )


@pytest.mark.parametrize(
    ("name", "seed", "message"),
    [
        ("identity", 1, "identity transform does not take a seed"),
        ("identity", -1, "identity transform does not take a seed"),
        ("dct", 1, "dct transform cannot take a nonzero transform_seed"),
        ("dct", -1, "transform_seed must be an unsigned 32-bit integer"),
        ("orthogonal", -1, "transform_seed must be an unsigned 32-bit integer"),
        ("orthogonal", True, "transform_seed must be an unsigned 32-bit integer"),
        ("permutation", 2**32, "transform_seed must be an unsigned 32-bit integer"),
        ("random-matrix", 0, "unsupported transform"),
    ],
)
def test_arena_transform_factory_fails_closed(name, seed, message):
    with pytest.raises(ValueError, match=message):
        make_arena_transform(name, 8, seed)


def test_portable_lane_transform_allowlist_is_not_widened():
    for name in ("orthogonal", "permutation", "dct"):
        with pytest.raises(ValueError, match="unsupported transform"):
            make_transform(name, 16, 0)
        with pytest.raises(ValueError, match="unsupported transform"):
            LaneSpec("d4", 16, 4, transform=name)
    assert LaneSpec("d4", 16, 4, transform="hadamard", transform_seed=3).dim == 16


def test_registry_and_schema_expose_the_reviewed_allowlist():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert tuple(schema["properties"]["transform"]["enum"]) == TRANSFORM_NAMES
    assert tuple(schema["properties"]["fit"]["enum"]) == FIT_NAMES
    assert TRANSFORM_NAMES == (
        "identity",
        "hadamard",
        "orthogonal",
        "permutation",
        "dct",
    )
    assert FIT_NAMES == (
        "per-block-center-scale",
        "coordinate-standardize",
        "global-standardize",
        "per-block-standardize",
    )
    for name in TRANSFORM_NAMES:
        proposal = _axis_proposal(
            "d4.t361-transform",
            proposal_type="transform",
            transform=name,
            transform_seed=0,
        )
        validated = validate_submission(proposal)
        assert validated["transform"] == name
        assert proposal_axes(validated)["transform"] == name
    for name in FIT_NAMES:
        proposal = _axis_proposal(
            "d4.t361-fit", proposal_type="fit", fit=name
        )
        validated = validate_submission(proposal)
        assert validated["fit"] == name
        assert proposal_axes(validated)["fit"] == name

    for name in ("orthogonal", "permutation"):
        proposal = _axis_proposal(
            "d4.t361-seeded",
            proposal_type="transform",
            transform=name,
            transform_seed=4294967295,
        )
        assert validate_submission(proposal)["transform_seed"] == 4294967295
    with pytest.raises(ManifestError, match="dct transform cannot"):
        validate_submission(
            _axis_proposal(
                "d4.t361-dct",
                proposal_type="transform",
                transform="dct",
                transform_seed=4,
            )
        )
    with pytest.raises(ManifestError, match="transform must be one of"):
        validate_submission(
            _axis_proposal(
                "d4.t361-bad",
                proposal_type="transform",
                transform="fft-free",
            )
        )
    with pytest.raises(ManifestError, match="fit must be one of"):
        validate_submission(
            _axis_proposal("d4.t361-bad", proposal_type="fit", fit="auto-tune")
        )


def test_arena_runs_reviewed_transforms_on_synthetic():
    pytest.importorskip("scipy.fft")
    base = _base_proposal("d4.t361-transform-base")
    proposals = [
        _axis_proposal(
            "d4.t361-orthogonal",
            proposal_type="transform",
            transform="orthogonal",
            transform_seed=7,
        ),
        _axis_proposal(
            "d4.t361-permutation",
            proposal_type="transform",
            transform="permutation",
            transform_seed=9,
        ),
        _axis_proposal(
            "d4.t361-dct",
            proposal_type="transform",
            transform="dct",
            transform_seed=0,
        ),
    ]
    receipt = run_arena(
        profile="quick",
        corpora=["synthetic"],
        algorithms=["scalar.int8"],
        submissions=[base, *proposals],
        include_timings=False,
    )
    base_row = _submission_rows(receipt, "d4.t361-transform-base")[0]
    assert base_row["status"] == "ok"
    rows = [base_row]
    for proposal in proposals:
        row = _submission_rows(receipt, proposal["id"])[0]
        assert row["status"] == "ok", row.get("error")
        assert row["proposal_type"] == "transform"
        assert row["transform"] == proposal["transform"]
        assert row["transform_seed"] == proposal["transform_seed"]
        assert row["fit"] == "per-block-center-scale"
        assert row["metrics"]["bytes_per_code"] == base_row["metrics"]["bytes_per_code"]
        assert np.isfinite(row["metrics"]["mse"])
        assert 0.0 <= row["metrics"]["recall_at_k"] <= 1.0
        rows.append(row)
    assert len({row["run_id"] for row in rows}) == len(rows)
    assert len({json.dumps(row["metrics"], sort_keys=True) for row in rows}) > 1


def test_arena_runs_reviewed_fits_on_synthetic():
    base = _base_proposal("d4.t361-fit-base")
    proposals = [
        _axis_proposal(
            "d4.t361-coordinate",
            proposal_type="fit",
            fit="coordinate-standardize",
        ),
        _axis_proposal(
            "d4.t361-global",
            proposal_type="fit",
            fit="global-standardize",
        ),
        _axis_proposal(
            "d4.t361-per-block",
            proposal_type="fit",
            fit="per-block-standardize",
        ),
    ]
    receipt = run_arena(
        profile="quick",
        corpora=["synthetic"],
        algorithms=["scalar.int8"],
        submissions=[base, *proposals],
        include_timings=False,
    )
    base_row = _submission_rows(receipt, "d4.t361-fit-base")[0]
    assert base_row["status"] == "ok"
    rows = [base_row]
    for proposal in proposals:
        row = _submission_rows(receipt, proposal["id"])[0]
        assert row["status"] == "ok", row.get("error")
        assert row["proposal_type"] == "fit"
        assert row["fit"] == proposal["fit"]
        assert row["transform"] == "identity"
        assert row["transform_seed"] == 0
        assert row["metrics"]["bytes_per_code"] == base_row["metrics"]["bytes_per_code"]
        assert np.isfinite(row["metrics"]["mse"])
        assert 0.0 <= row["metrics"]["recall_at_k"] <= 1.0
        rows.append(row)
    assert len({row["run_id"] for row in rows}) == len(rows)
    assert len({json.dumps(row["metrics"], sort_keys=True) for row in rows}) > 1


class _RecordingCodec:
    """Wrap a codec and record the matrix passed to fit."""

    def __init__(self, inner):
        self.inner = inner
        self.fitted = None

    @property
    def nbytes(self):
        return self.inner.nbytes

    @property
    def n_blocks(self):
        return getattr(self.inner, "n_blocks", None)

    def fit(self, values):
        self.fitted = np.asarray(values, dtype=np.float64).copy()
        self.inner.fit(values)
        return self

    def encode_batch(self, values):
        return self.inner.encode_batch(values)

    def decode_batch(self, codes):
        return self.inner.decode_batch(codes)


def test_fit_statistics_are_learned_from_train_only():
    dim = 16
    rng = np.random.default_rng(17)
    train = rng.normal(loc=3.0, scale=2.0, size=(24, dim))
    queries_a = rng.normal(size=(5, dim))
    queries_b = rng.normal(loc=-4.0, scale=0.5, size=(5, dim))
    for fit_mode in (
        "coordinate-standardize",
        "global-standardize",
        "per-block-standardize",
    ):
        codecs = []
        for queries in (queries_a, queries_b):
            wrapper = _RecordingCodec(make_codec("packed-d4", dim, 4))
            proposal = proposal_axes(
                {"proposal_type": "fit", "fit": fit_mode}
            )
            metrics = _evaluate_proposal_codec(
                wrapper,
                train,
                queries,
                np.zeros((len(queries), 3), dtype=int),
                proposal,
                k=3,
                trials=1,
                include_timings=False,
            )
            assert np.isfinite(metrics["mse"])
            assert wrapper.fitted is not None
            codecs.append(wrapper)
        assert np.array_equal(codecs[0].fitted, codecs[1].fitted)
        fitted = codecs[0].fitted
        if fit_mode == "coordinate-standardize":
            assert np.allclose(fitted.mean(axis=0), 0.0, atol=1e-10)
            assert np.allclose(fitted.std(axis=0), 1.0, atol=1e-10)
        elif fit_mode == "global-standardize":
            assert abs(float(fitted.mean())) < 1e-10
            assert abs(float(fitted.std()) - 1.0) < 1e-10
        else:
            blocks = fitted.reshape(len(fitted), dim // 4, 4)
            assert np.allclose(blocks.mean(axis=(0, 2)), 0.0, atol=1e-10)
            assert np.allclose(blocks.std(axis=(0, 2)), 1.0, atol=1e-10)


@pytest.mark.parametrize(
    "fit_mode", ["coordinate-standardize", "global-standardize", "per-block-standardize"]
)
def test_new_fit_modes_handle_constant_coordinates(fit_mode):
    dim = 8
    rng = np.random.default_rng(23)
    train = rng.normal(size=(16, dim))
    train[:, 0] = 2.0
    train[:, 4] = -1.0
    queries = train[:4].copy()
    codec = make_codec("packed-d4", dim, 4)
    proposal = proposal_axes({"proposal_type": "fit", "fit": fit_mode})
    metrics = _evaluate_proposal_codec(
        codec,
        train,
        queries,
        np.zeros((len(queries), 2), dtype=int),
        proposal,
        k=2,
        trials=1,
        include_timings=False,
    )
    assert np.isfinite(metrics["mse"])
    assert metrics["bytes_per_code"] > 0
    assert 0.0 <= metrics["recall_at_k"] <= 1.0


def test_arena_evaluation_fails_closed_for_unknown_axes():
    codec = make_codec("scalar-int8", 8, 6)
    train = np.random.default_rng(3).normal(size=(12, 8))
    queries = train[:2].copy()
    truth = np.zeros((2, 2), dtype=int)
    bad_transform = proposal_axes({})
    bad_transform["transform"] = "random-matrix"
    with pytest.raises(ValueError, match="unsupported transform"):
        _evaluate_proposal_codec(
            codec,
            train,
            queries,
            truth,
            bad_transform,
            k=2,
            trials=1,
            include_timings=False,
        )
    bad_fit = proposal_axes({})
    bad_fit["fit"] = "auto-tune"
    with pytest.raises(ValueError, match="unsupported fit mode"):
        _evaluate_proposal_codec(
            codec,
            train,
            queries,
            truth,
            bad_fit,
            k=2,
            trials=1,
            include_timings=False,
        )
    bad_seed = proposal_axes({})
    bad_seed["transform"] = "dct"
    bad_seed["transform_seed"] = 3
    with pytest.raises(ValueError, match="dct transform cannot"):
        _evaluate_proposal_codec(
            codec,
            train,
            queries,
            truth,
            bad_seed,
            k=2,
            trials=1,
            include_timings=False,
        )


def test_dct_without_scipy_fails_closed(monkeypatch):
    real_import = builtins.__import__

    def block_scipy(name, *args, **kwargs):
        if name == "scipy" or name.startswith("scipy."):
            raise ImportError("blocked scipy for this test")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", block_scipy)
    with pytest.raises(RuntimeError, match="dct transform requires scipy"):
        make_arena_transform("dct", 8, 0)


def test_reviewed_proposals_are_data_only_after_copy():
    proposal = _axis_proposal(
        "d4.t361-copy",
        proposal_type="transform",
        transform="orthogonal",
        transform_seed=7,
        fit="global-standardize",
    )
    original = copy.deepcopy(proposal)
    validated = validate_submission(proposal)
    assert validated == original
    assert _axis_proposal(
        "d4.t361-bad-copy",
        proposal_type="codec",
    )["schema"] == ALGORITHM_SCHEMA
