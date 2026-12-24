"""Data-only transform and fit proposals in the algorithm arena."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest

from experiments import algo_arena
from experiments.algo_arena import (
    _evaluate_proposal_codec,
    _proposal_fields,
    check_submission,
    run_arena,
)
from mycelium.store.algo_registry import (
    ALGORITHM_SCHEMA,
    SCHEMA_PATH,
    AlgorithmEntry,
    ManifestError,
    submission_codec_entry,
    validate_submission,
)
from mycelium.store.codecs import make_codec

ROOT = Path(__file__).resolve().parent.parent


def _base_proposal() -> dict:
    return {
        "schema": ALGORITHM_SCHEMA,
        "id": "d4.proposal-probe",
        "version": 1,
        "family": "d4",
        "codec_id": "packed-d4",
        "params": {"bits": 6},
        "description": "Data-only test proposal for transform and fit studies.",
        "notes": "No executable content.",
        "self_reported": {"bytes_per_code": 48},
    }


def _transform_proposal(seed: int = 7, **extra) -> dict:
    proposal = _base_proposal()
    proposal.update(
        {
            "id": "d4.transform-probe",
            "proposal_type": "transform",
            "transform": "hadamard",
            "transform_seed": seed,
            "description": "Hadamard transform proposal for the D4 6-bit lane.",
        }
    )
    proposal.update(extra)
    return proposal


def _fit_proposal(**extra) -> dict:
    proposal = _base_proposal()
    proposal.update(
        {
            "id": "d4.fit-probe",
            "proposal_type": "fit",
            "fit": "coordinate-standardize",
            "description": "Coordinate-standardize fit study for the D4 6-bit lane.",
        }
    )
    proposal.update(extra)
    return proposal


def _submission_rows(receipt: dict, algorithm_id: str) -> list[dict]:
    return [row for row in receipt["results"] if row["algorithm_id"] == algorithm_id]


def test_schema_keeps_first_codec_example_and_adds_optional_axes():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["additionalProperties"] is False
    assert "proposal_type" not in schema["required"]
    assert "transform" not in schema["required"]
    assert "fit" not in schema["required"]
    assert schema["properties"]["proposal_type"]["enum"] == [
        "codec",
        "transform",
        "fit",
    ]
    assert schema["properties"]["transform"]["enum"] == [
        "identity",
        "hadamard",
        "orthogonal",
        "permutation",
        "dct",
    ]
    assert schema["properties"]["transform_seed"]["minimum"] == 0
    assert schema["properties"]["transform_seed"]["maximum"] == 4294967295
    assert schema["properties"]["fit"]["enum"] == [
        "per-block-center-scale",
        "coordinate-standardize",
        "global-standardize",
        "per-block-standardize",
    ]
    assert len(schema["allOf"]) >= 3
    assert len(schema["examples"]) >= 3

    example_path = ROOT / "labs/data/algo_submission_example.json"
    site_copy = ROOT / "web/public/data/algo_submission_example.json"
    assert example_path.read_text(encoding="utf-8") == site_copy.read_text(encoding="utf-8")
    assert json.loads(example_path.read_text(encoding="utf-8")) == schema["examples"][0]
    assert schema["examples"][0].get("proposal_type", "codec") == "codec"
    types = {example.get("proposal_type") for example in schema["examples"][1:]}
    assert {"transform", "fit"} <= types


def test_old_codec_submission_defaults_without_injecting_fields():
    proposal = _base_proposal()
    validated = validate_submission(proposal)
    assert validated == proposal
    entry = submission_codec_entry(validated)
    fields = _proposal_fields(entry.metadata)
    assert fields == {
        "proposal_type": "codec",
        "transform": "identity",
        "transform_seed": 0,
        "fit": "per-block-center-scale",
    }
    assert entry.source == "submission"
    assert entry.metadata["proposal_type"] == "codec"
    assert entry.metadata["self_reported"] == {"bytes_per_code": 48}


def test_transform_and_fit_proposals_validate_and_preserve_metadata():
    transform = validate_submission(_transform_proposal(seed=11))
    assert transform["proposal_type"] == "transform"
    assert transform["transform"] == "hadamard"
    assert transform["transform_seed"] == 11
    transform_entry = submission_codec_entry(transform)
    assert _proposal_fields(transform_entry.metadata) == {
        "proposal_type": "transform",
        "transform": "hadamard",
        "transform_seed": 11,
        "fit": "per-block-center-scale",
    }

    fit = validate_submission(_fit_proposal())
    assert fit["proposal_type"] == "fit"
    assert fit["fit"] == "coordinate-standardize"
    fit_entry = submission_codec_entry(fit)
    assert _proposal_fields(fit_entry.metadata) == {
        "proposal_type": "fit",
        "transform": "identity",
        "transform_seed": 0,
        "fit": "coordinate-standardize",
    }


def test_identity_transform_allows_zero_seed_and_hadamard_accepts_bounds():
    identity = _base_proposal()
    identity.update(
        {
            "proposal_type": "transform",
            "transform": "identity",
            "transform_seed": 0,
        }
    )
    assert validate_submission(identity)["transform"] == "identity"

    high = _transform_proposal(seed=4294967295)
    assert validate_submission(high)["transform_seed"] == 4294967295

    minimal = _transform_proposal(seed=0)
    assert validate_submission(minimal)["transform_seed"] == 0


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"proposal_type": "compiler"}, "proposal_type must be one of"),
        ({"proposal_type": True}, "proposal_type must be one of"),
        ({"proposal_type": "codec", "transform": "random-matrix"}, "transform must be one of"),
        ({"proposal_type": "codec", "fit": "global-rescale"}, "fit must be one of"),
        ({"proposal_type": "codec", "transform_seed": -1}, "transform_seed must be"),
        ({"proposal_type": "codec", "transform_seed": 4294967296}, "transform_seed must be"),
        ({"proposal_type": "codec", "transform_seed": True}, "transform_seed must be"),
        ({"proposal_type": "codec", "transform_seed": 1.5}, "transform_seed must be"),
        ({"proposal_type": "codec", "transform_seed": 5}, "identity transform cannot"),
        (
            {"proposal_type": "codec", "transform": "identity", "transform_seed": 5},
            "identity transform cannot",
        ),
        ({"proposal_type": "transform"}, "proposal_type 'transform' requires a transform"),
        ({"proposal_type": "fit"}, "proposal_type 'fit' requires a fit"),
    ],
)
def test_bad_proposal_axes_fail_closed(extra, message):
    proposal = _base_proposal()
    proposal.update(extra)
    with pytest.raises(ManifestError, match=message):
        validate_submission(proposal)


def test_forbidden_data_only_fields_stay_rejected_on_proposals():
    transform = _transform_proposal()
    transform["self_reported"] = {"code": "print(1)"}
    with pytest.raises(ManifestError, match="forbidden data-only field"):
        validate_submission(transform)

    fit = _fit_proposal()
    fit["metadata"] = {"import": "os"}
    with pytest.raises(ManifestError, match="forbidden data-only field"):
        validate_submission(fit)

    top_level = _fit_proposal()
    top_level["script"] = "run.sh"
    with pytest.raises(ManifestError, match="forbidden data-only field"):
        validate_submission(top_level)

    nested = _fit_proposal()
    nested["notes"] = "plain string is fine"
    assert validate_submission(nested)["notes"] == "plain string is fine"


def test_check_submission_reports_proposal_metadata(capsys, tmp_path):
    transform_path = tmp_path / "transform.json"
    transform_path.write_text(json.dumps(_transform_proposal(seed=9)), encoding="utf-8")
    fit_path = tmp_path / "fit.json"
    fit_path.write_text(json.dumps(_fit_proposal()), encoding="utf-8")
    future = _transform_proposal(seed=3)
    future.update(
        {
            "id": "e8.future-transform",
            "family": "e8",
            "codec_id": "packed-future-codec",
        }
    )
    future_path = tmp_path / "future.json"
    future_path.write_text(json.dumps(future), encoding="utf-8")

    records = check_submission([str(transform_path), str(fit_path), str(future_path)])
    assert records[0]["valid"] is True
    assert records[0]["codec_registered"] is True
    assert records[0]["proposal_type"] == "transform"
    assert records[0]["transform"] == "hadamard"
    assert records[0]["transform_seed"] == 9
    assert records[0]["fit"] == "per-block-center-scale"
    assert "--submission" in records[0]["next"]
    assert records[1]["proposal_type"] == "fit"
    assert records[1]["fit"] == "coordinate-standardize"
    assert records[2]["codec_registered"] is False
    assert records[2]["proposal_type"] == "transform"
    assert records[2]["transform_seed"] == 3

    assert algo_arena.main(["--check-submission", str(transform_path)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["proposals"][0]["proposal_type"] == "transform"
    assert output["proposals"][0]["transform_seed"] == 9


def test_arena_runs_transform_proposals_with_distinct_run_ids_and_deterministic_metrics():
    base = _base_proposal()
    transform_a = _transform_proposal(seed=7)
    transform_b = _transform_proposal(seed=8)
    submissions = [base, transform_a, transform_b]
    kwargs = dict(
        profile="quick",
        corpora=["synthetic"],
        algorithms=["scalar.int8"],
        submissions=submissions,
        include_timings=False,
    )
    first = run_arena(**kwargs)
    second = run_arena(**{**kwargs, "submissions": copy.deepcopy(submissions)})

    base_row = _submission_rows(first, "d4.proposal-probe")[0]
    transform_rows = _submission_rows(first, "d4.transform-probe")
    assert len(transform_rows) == 2
    assert base_row["status"] == "ok"
    assert all(row["status"] == "ok" for row in transform_rows)
    assert all(row["proposal_type"] == "transform" for row in transform_rows)
    assert all(row["transform"] == "hadamard" for row in transform_rows)
    assert {row["transform_seed"] for row in transform_rows} == {7, 8}
    assert len({base_row["run_id"], *(row["run_id"] for row in transform_rows)}) == 3
    assert len({row["run_id"] for row in transform_rows}) == 2
    assert base_row["metrics"]["bytes_per_code"] == 48
    assert all(row["metrics"]["bytes_per_code"] == 48 for row in transform_rows)
    assert all(
        np.isfinite(row["metrics"]["mse"]) for row in [base_row, *transform_rows]
    )
    assert all(
        0.0 <= row["metrics"]["recall_at_k"] <= 1.0
        for row in [base_row, *transform_rows]
    )
    assert transform_rows[0]["metrics"] != base_row["metrics"]

    record = next(
        row for row in first["submissions"] if row["id"] == "d4.transform-probe"
    )
    assert record["proposal_type"] == "transform"
    assert record["transform"] == "hadamard"
    assert record["transform_seed"] in {7, 8}
    assert record["fit"] == "per-block-center-scale"

    def stable(receipt):
        data = copy.deepcopy(receipt)
        data.pop("generated_at", None)
        data.pop("command", None)
        return data

    assert stable(first) == stable(second)


def test_arena_runs_standardize_fit_proposals_and_they_differ_from_default():
    base = _base_proposal()
    fit = _fit_proposal()
    receipt = run_arena(
        profile="quick",
        corpora=["synthetic"],
        algorithms=["scalar.int8"],
        submissions=[base, fit],
        include_timings=False,
    )
    base_row = _submission_rows(receipt, "d4.proposal-probe")[0]
    fit_row = _submission_rows(receipt, "d4.fit-probe")[0]
    assert base_row["status"] == "ok"
    assert fit_row["status"] == "ok"
    assert base_row["fit"] == "per-block-center-scale"
    assert fit_row["proposal_type"] == "fit"
    assert fit_row["fit"] == "coordinate-standardize"
    assert fit_row["run_id"] != base_row["run_id"]
    assert fit_row["metrics"]["bytes_per_code"] == base_row["metrics"]["bytes_per_code"]
    assert np.isfinite(fit_row["metrics"]["mse"])
    assert 0.0 <= fit_row["metrics"]["recall_at_k"] <= 1.0
    assert fit_row["metrics"] != base_row["metrics"]
    record = next(row for row in receipt["submissions"] if row["id"] == "d4.fit-probe")
    assert record["proposal_type"] == "fit"
    assert record["fit"] == "coordinate-standardize"
    assert record["transform"] == "identity"
    assert record["transform_seed"] == 0


def test_standardize_fit_handles_constant_coordinates_with_finite_floor():
    codec = make_codec("scalar-int8", 8)
    train = np.zeros((12, 8), dtype=np.float64)
    train[:, 0] = 2.0
    rng = np.random.default_rng(5)
    train[:, 1:] = rng.normal(size=(12, 7))
    queries = train[:3].copy()
    entry = AlgorithmEntry(
        id="scalar.standardize-floor",
        version=1,
        family="scalar",
        codec_id="scalar-int8",
        status="submission",
        description="Constant-coordinate floor test.",
        bytes_formula="dim",
        configs=({"bits": 6},),
        source="submission",
        metadata={
            "proposal_type": "fit",
            "transform": "identity",
            "transform_seed": 0,
            "fit": "coordinate-standardize",
        },
    )
    proposal = _proposal_fields(entry.metadata)
    truth = np.zeros((len(queries), 2), dtype=int)
    metrics = _evaluate_proposal_codec(
        codec,
        train,
        queries,
        truth,
        proposal,
        k=2,
        trials=1,
        include_timings=False,
    )
    assert np.isfinite(metrics["mse"])
    assert metrics["bytes_per_code"] == 8
    assert 0.0 <= metrics["recall_at_k"] <= 1.0


def test_submission_cli_runs_transform_proposal_with_registered_codec(tmp_path, capsys):
    path = tmp_path / "transform.json"
    path.write_text(json.dumps(_transform_proposal(seed=7)), encoding="utf-8")
    out = tmp_path / "receipt.json"
    exit_code = algo_arena.main(
        [
            "--profile",
            "quick",
            "--corpora",
            "synthetic",
            "--algorithms",
            "scalar.int8",
            "--submission",
            str(path),
            "--no-timings",
            "--out",
            str(out),
        ]
    )
    assert exit_code == 0
    receipt = json.loads(out.read_text(encoding="utf-8"))
    row = _submission_rows(receipt, "d4.transform-probe")[0]
    assert row["status"] == "ok"
    assert row["proposal_type"] == "transform"
    assert row["transform"] == "hadamard"
    assert row["transform_seed"] == 7
    assert receipt["submissions"][0]["proposal_type"] == "transform"
    assert "ok" in capsys.readouterr().out
