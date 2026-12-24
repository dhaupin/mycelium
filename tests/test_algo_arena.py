"""Data-only community algorithm registry and deterministic arena tests."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest

from experiments.algo_arena import (
    _squared_l2,
    _topk_indices,
    evaluate_codec,
    run_arena,
)
from mycelium.store.algo_registry import (
    ALGORITHM_SCHEMA,
    SCHEMA_PATH,
    AlgorithmEntry,
    ManifestError,
    all_entries,
    load_submission,
    register_algorithm,
    registry_manifest,
    submission_codec_entry,
    validate_submission,
)
from mycelium.store.codecs import make_codec

ROOT = Path(__file__).resolve().parent.parent


def _good_submission() -> dict:
    return {
        "schema": ALGORITHM_SCHEMA,
        "id": "e8.community-example",
        "version": 1,
        "family": "e8",
        "codec_id": "packed-residual-e8",
        "params": {"base_bits": 6, "residual_bits": 5},
        "description": "Data-only test proposal for the residual E8 lane.",
        "notes": "Unit test proposal; no executable content.",
        "self_reported": {"bytes_per_code": 93},
    }


def test_registry_manifest_is_json_safe_and_namespaced():
    entries = all_entries()
    for name in ("d4.packed", "e8.packed", "e8.residual", "scalar.int8"):
        assert name in entries
    manifest = registry_manifest()
    json.dumps(manifest, allow_nan=False)
    for item in manifest:
        assert item["id"].split(".", 1)[0] == item["family"]
        assert item["version"] >= 1
        assert item["configs"]
        assert item["dim_multiple"] >= 1
        assert item["source"] in {"builtin", "optional", "submission"}


def test_registry_rejects_duplicate_and_bad_entries():
    entry = AlgorithmEntry(
        id="demo.custom",
        version=1,
        family="demo",
        codec_id="packed-d4",
        status="experimental",
        description="Demo entry.",
        bytes_formula="dim",
        dim_multiple=4,
        configs=({"bits": 6},),
    )
    register_algorithm(entry, replace=True)
    with pytest.raises(ManifestError, match="already registered"):
        register_algorithm(entry)
    with pytest.raises(ManifestError, match="must start with its family"):
        register_algorithm(
            AlgorithmEntry(
                id="other.custom",
                version=1,
                family="demo",
                codec_id="packed-d4",
                status="experimental",
                description="Bad family.",
                bytes_formula="dim",
            ),
            replace=True,
        )
    with pytest.raises(ManifestError, match="forbidden data-only field"):
        register_algorithm(
            AlgorithmEntry(
                id="demo.bad",
                version=1,
                family="demo",
                codec_id="packed-d4",
                status="experimental",
                description="Bad metadata.",
                bytes_formula="dim",
                configs=({},),
                metadata={"exec": "os.system"},
            ),
            replace=True,
        )


def test_submission_validates_and_resolves_registered_codec(tmp_path):
    submission = validate_submission(_good_submission())
    assert submission["id"] == "e8.community-example"
    assert submission["params"] == {"base_bits": 6, "residual_bits": 5}

    entry = submission_codec_entry(submission)
    assert isinstance(entry, AlgorithmEntry)
    assert entry.codec_id == "packed-residual-e8"
    assert entry.status == "submission"
    assert entry.source == "submission"
    assert entry.dim_multiple == 8

    path = tmp_path / "proposal.json"
    path.write_text(json.dumps(_good_submission()), encoding="utf-8")
    assert load_submission(path)["id"] == submission["id"]
    loaded = load_submission(path, require_registered=True)
    assert submission_codec_entry(loaded).codec_id == "packed-residual-e8"


@pytest.mark.parametrize(
    "field",
    [
        "code",
        "source",
        "import",
        "imports",
        "module",
        "script",
        "command",
        "exec",
        "eval",
        "path",
        "url",
        "callable",
        "factory",
        "hook",
    ],
)
def test_submission_rejects_data_only_forbidden_fields(field):
    submission = _good_submission()
    submission["self_reported"] = {field: "anything"}
    with pytest.raises(ManifestError, match="forbidden data-only field"):
        validate_submission(submission)

    top_level = _good_submission()
    top_level[field] = "anything"
    with pytest.raises(ManifestError):
        validate_submission(top_level)


def test_submission_rejects_bad_shape_and_unknown_codec(tmp_path):
    bad = _good_submission()
    bad["schema"] = "wrong"
    with pytest.raises(ManifestError, match="schema"):
        validate_submission(bad)

    bad = _good_submission()
    bad["id"] = "bad"
    with pytest.raises(ManifestError, match="namespaced"):
        validate_submission(bad)

    bad = _good_submission()
    bad["version"] = True
    with pytest.raises(ManifestError, match="version"):
        validate_submission(bad)

    bad = _good_submission()
    bad["params"] = {"base_bits": float("nan")}
    with pytest.raises(ManifestError, match="finite"):
        validate_submission(bad)

    bad = _good_submission()
    bad["params"] = {"nested": {"x": 1}}
    with pytest.raises(ManifestError, match="JSON scalar"):
        validate_submission(bad)

    bad = _good_submission()
    bad["codec_id"] = "not-registered"
    with pytest.raises(ManifestError, match="not registered"):
        submission_codec_entry(bad)

    path = tmp_path / "bad.json"
    path.write_text(
        json.dumps({"schema": ALGORITHM_SCHEMA, "id": "e8.bad", "code": "x"}),
        encoding="utf-8",
    )
    with pytest.raises(ManifestError):
        load_submission(path)


def test_schema_file_matches_validator_contract():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["additionalProperties"] is False
    for key in ("schema", "id", "version", "family", "codec_id", "params", "description"):
        assert key in schema["required"]
    assert "code" not in schema["properties"]
    assert "module" not in schema["properties"]
    assert "import" not in schema["properties"]
    assert schema["properties"]["schema"]["const"] == ALGORITHM_SCHEMA
    assert schema["properties"]["codec_id"]["pattern"]


def test_topk_is_deterministic_with_index_ties():
    distances = np.array([[1.0, 0.5, 0.5, 2.0], [3.0, 3.0, 3.0, 3.0]])
    order = _topk_indices(distances, 2)
    assert order.tolist() == [[1, 2], [0, 1]]
    assert _squared_l2(np.array([[0.0, 0.0]]), np.array([[3.0, 4.0], [1.0, 0.0]])).tolist() == [[25.0, 1.0]]


def test_evaluate_codec_is_deterministic_without_timings():
    rng = np.random.default_rng(7)
    train = rng.normal(size=(80, 64))
    queries = rng.normal(size=(20, 64))
    truth = _topk_indices(_squared_l2(queries, train), 10)
    first = evaluate_codec(
        make_codec("scalar-int8", 64),
        train,
        queries,
        truth,
        k=10,
        include_timings=False,
    )
    second = evaluate_codec(
        make_codec("scalar-int8", 64),
        train,
        queries,
        truth,
        k=10,
        include_timings=False,
    )
    assert first == second
    assert first["bytes_per_code"] == 64
    assert first["compression_ratio"] == 4.0
    assert 0.0 <= first["recall_at_1"] <= 1.0
    assert 0.0 <= first["recall_at_k"] <= 1.0
    assert 0.0 <= first["exact_query_rate"] <= 1.0
    assert first["mse"] >= 0.0


def test_quick_arena_is_deterministic_and_runs_submissions(tmp_path):
    receipt_a = run_arena(
        profile="quick",
        corpora=["synthetic"],
        algorithms=["scalar.int8"],
        submissions=[_good_submission()],
        include_timings=False,
        task_key="T269-API-8ATSD",
    )
    receipt_b = run_arena(
        profile="quick",
        corpora=["synthetic"],
        algorithms=["scalar.int8"],
        submissions=[_good_submission()],
        include_timings=False,
        task_key="T269-API-8ATSD",
    )
    assert receipt_a["schema"] == "mycelium-algo-arena@1"
    assert receipt_a["task_key"] == "T269-API-8ATSD"
    assert receipt_a["corpora"][0]["id"] == "synthetic"
    assert receipt_a["submissions"][0]["validated"] is True
    assert receipt_a["submissions"][0]["executed"] is True
    ids = {(row["algorithm_id"], row["status"]) for row in receipt_a["results"]}
    assert ("scalar.int8", "ok") in ids
    assert ("e8.community-example", "ok") in ids
    json.dumps(receipt_a, allow_nan=False)
    # Ignore generated_at and the command string when comparing deterministic runs.
    def stable(receipt):
        data = copy.deepcopy(receipt)
        data.pop("generated_at", None)
        data.pop("command", None)
        return data

    assert stable(receipt_a) == stable(receipt_b)
    assert receipt_a["pareto"]["synthetic"]
    assert "0.99" in receipt_a["high_recall_shelf"]["synthetic"]

    submission_path = tmp_path / "proposal.json"
    submission_path.write_text(json.dumps(_good_submission()), encoding="utf-8")
    receipt_path = tmp_path / "receipt.json"
    report_path = tmp_path / "report.md"
    from experiments import algo_arena

    exit_code = algo_arena.main(
        [
            "--profile",
            "quick",
            "--corpora",
            "synthetic",
            "--algorithms",
            "scalar.int8",
            "--submission",
            str(submission_path),
            "--no-timings",
            "--out",
            str(receipt_path),
            "--report",
            str(report_path),
            "--task-key",
            "T269-API-8ATSD",
        ]
    )
    assert exit_code == 0
    assert receipt_path.is_file()
    assert "algorithm arena" in report_path.read_text(encoding="utf-8").lower()


def test_example_proposal_matches_schema_and_site_copy():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    example_path = ROOT / "labs/data/algo_submission_example.json"
    example = json.loads(example_path.read_text(encoding="utf-8"))
    assert example == schema["examples"][0]
    assert load_submission(example_path, require_registered=True) == example
    site_copy = ROOT / "web/public/data/algo_submission_example.json"
    assert site_copy.read_text(encoding="utf-8") == example_path.read_text(encoding="utf-8")


def test_check_submission_reports_registration_without_running(tmp_path, capsys):
    from experiments import algo_arena

    example = json.loads(
        (ROOT / "labs/data/algo_submission_example.json").read_text(encoding="utf-8")
    )
    proposal = tmp_path / "proposal.json"
    proposal.write_text(json.dumps(example), encoding="utf-8")
    assert algo_arena.main(["--check-submission", str(proposal)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["schema"] == ALGORITHM_SCHEMA
    assert output["valid"] is True
    assert output["proposals"][0]["id"] == "e8.community-example"
    assert output["proposals"][0]["codec_registered"] is True
    assert "--submission" in output["proposals"][0]["next"]

    future = copy.deepcopy(example)
    future.update(
        {
            "id": "demo.future-codec",
            "family": "demo",
            "codec_id": "packed-future-codec",
            "params": {"bits": 7},
        }
    )
    future_path = tmp_path / "future.json"
    future_path.write_text(json.dumps(future), encoding="utf-8")
    assert algo_arena.main(["--check-submission", str(future_path)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["proposals"][0]["codec_registered"] is False
    assert "not registered" in output["proposals"][0]["note"]

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({**example, "code": "print(1)"}), encoding="utf-8")
    assert algo_arena.main(["--check-submission", str(bad)]) == 2
    assert "ERROR:" in capsys.readouterr().err


def test_codec_proposal_template_names_the_check_and_schema():
    template = (ROOT / ".github/ISSUE_TEMPLATE/codec_proposal.md").read_text(
        encoding="utf-8"
    )
    assert ALGORITHM_SCHEMA in template
    assert "--check-submission" in template
    assert "schemas/algo_submission.schema.json" in template
    assert "docs/CODEC_PROPOSALS.md" in template
    assert "docs/CODECS.md" in template
    assert "docs/PROMOTION.md" in template
