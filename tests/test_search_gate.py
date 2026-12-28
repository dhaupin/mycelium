"""Search gate provenance and regression checks stay fail-closed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from experiments.search_gate import GateError, compare, load_receipt, main
from experiments.search_perf import (
    PROVENANCE_SCHEMA,
    PROVENANCE_SOURCES,
    normalized_config,
    source_fingerprint,
)

ROOT = Path(__file__).resolve().parent.parent
COMMIT = "a" * 40
CORPUS_HASH = "c" * 64


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    for relative in PROVENANCE_SOURCES:
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, destination)
    return root


def _base_receipt(**chosen):
    return {
        "schema": "mycelium-search-perf@1",
        "harness_version": "1",
        "corpus": {
            "name": "synthetic",
            "dim": 16,
            "count": 1000,
            "seed": 20261214,
            "hash": CORPUS_HASH,
        },
        "runtime": {"native": "off"},
        "config": {
            "k": 10,
            "index": "e8ivf",
            "nlist": 32,
            "cell_scale": 1.0,
            "affine": True,
            "train_sample": 10000,
            "index_seed": 0,
            "batch": 10000,
            "queries": 50,
            "matrix": "quick",
        },
        "chosen": {
            "plan": {"kind": "flat"},
            "recall_at_10": 0.99,
            "p50_ms": 1.0,
            "p95_ms": 1.2,
            "p99_ms": 1.5,
            "qps": 100.0,
            "bytes_per_query": 1000.0,
            **chosen,
        },
    }


def _refresh(data, repo, *, commit=COMMIT, git_dirty=False):
    data["provenance"] = {
        "schema": PROVENANCE_SCHEMA,
        "git_commit": commit,
        "git_dirty": git_dirty,
        "harness_version": data.get("harness_version", "1"),
        "corpus_hash": data["corpus"]["hash"],
        "config": normalized_config(
            data["corpus"], data.get("config") or {}, runtime=data.get("runtime")
        ),
        "source": source_fingerprint(repo),
    }
    return data


def receipt(repo, *, commit=COMMIT, **chosen):
    return _refresh(_base_receipt(**chosen), repo, commit=commit)


def test_compare_passes_within_thresholds(repo):
    result = compare(
        receipt(repo),
        receipt(repo, p99_ms=2.0, qps=60.0),
        repo_root=repo,
    )
    assert result["ok"] is True
    assert result["failures"] == []
    assert result["provenance"]["baseline_commit"] == COMMIT
    assert result["provenance"]["source_sha256"] == source_fingerprint(repo)["sha256"]


def test_compare_reports_recall_latency_qps_and_bytes(repo):
    result = compare(
        receipt(repo),
        receipt(repo, recall_at_10=0.90, p99_ms=4.0, qps=20.0, bytes_per_query=2000.0),
        repo_root=repo,
    )
    assert result["ok"] is False
    assert {item["name"] for item in result["failures"]} == {
        "recall_at_10",
        "p99_ms",
        "qps",
        "bytes_per_query",
    }


def test_compare_reports_a_plan_change_but_passes_by_default(repo):
    result = compare(
        receipt(repo),
        receipt(repo, plan={"kind": "adaptive", "nprobe": 2, "candidates": 150}),
        repo_root=repo,
    )
    assert result["ok"] is True
    assert result["plan_changed"] is True
    assert {item["name"] for item in result["failures"]} == set()


def test_compare_can_require_the_same_plan(repo):
    with pytest.raises(GateError, match="chosen plan changed"):
        compare(
            receipt(repo),
            receipt(repo, plan={"kind": "adaptive", "nprobe": 2, "candidates": 150}),
            require_same_plan=True,
            repo_root=repo,
        )
    same = compare(
        receipt(repo), receipt(repo), require_same_plan=True, repo_root=repo
    )
    assert same["ok"] is True
    assert same["plan_changed"] is False


def test_compare_rejects_corpus_mismatch(repo):
    other = receipt(repo)
    other["corpus"]["count"] = 2000
    with pytest.raises(GateError, match="corpus.count"):
        compare(receipt(repo), other, repo_root=repo)


def test_missing_provenance_fails_closed(repo):
    baseline = receipt(repo)
    del baseline["provenance"]
    with pytest.raises(GateError, match="missing provenance"):
        compare(baseline, receipt(repo), repo_root=repo)


def test_invalid_provenance_commit_fails_closed(repo):
    baseline = receipt(repo)
    baseline["provenance"]["git_commit"] = "not-a-sha"
    with pytest.raises(GateError, match="git_commit"):
        compare(baseline, receipt(repo), repo_root=repo)


def test_stale_baseline_names_changed_source_and_regen_command(repo):
    baseline = receipt(repo)
    candidate = receipt(repo)
    changed = repo / "mycelium/store/ivf.py"
    changed.write_text(changed.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    with pytest.raises(GateError) as error:
        compare(baseline, candidate, repo_root=repo)
    message = str(error.value)
    assert "stale baseline" in message
    assert "mycelium/store/ivf.py" in message
    assert "python -m experiments.search_perf" in message
    assert "labs/data/search_perf_baseline_20k.json" in message


def test_corpus_hash_mismatch_fails_closed(repo):
    baseline = receipt(repo)
    candidate = _base_receipt()
    candidate["corpus"]["hash"] = "d" * 64
    _refresh(candidate, repo)
    with pytest.raises(GateError, match="corpus hash mismatch"):
        compare(baseline, candidate, repo_root=repo)


def test_result_config_mismatch_fails_closed(repo):
    baseline = receipt(repo)
    candidate = _base_receipt()
    candidate["config"]["batch"] = 32
    _refresh(candidate, repo)
    with pytest.raises(GateError, match="result-affecting config differs"):
        compare(baseline, candidate, repo_root=repo)


def test_provenance_config_must_match_receipt(repo):
    baseline = receipt(repo)
    baseline["provenance"]["config"]["benchmark"]["k"] = 99
    with pytest.raises(GateError, match="provenance.config does not match"):
        compare(baseline, receipt(repo), repo_root=repo)


def test_baseline_commit_must_be_ancestor_in_git_repo(repo):
    if shutil.which("git") is None:  # pragma: no cover - git is in CI
        pytest.skip("git is required for the ancestry check")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"], cwd=repo, check=True
    )
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "source tree"], cwd=repo, check=True)
    head = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo, text=True
    ).strip()

    valid = compare(
        receipt(repo, commit=head),
        receipt(repo, commit=head),
        repo_root=repo,
    )
    assert valid["ok"] is True
    with pytest.raises(GateError, match="not an ancestor"):
        compare(
            receipt(repo, commit="0" * 40),
            receipt(repo, commit=head),
            repo_root=repo,
        )


def test_load_receipt_validates_schema_fields_and_provenance(repo, tmp_path):
    path = tmp_path / "receipt.json"
    good = receipt(repo)
    path.write_text(json.dumps(good), encoding="utf-8")
    assert load_receipt(path)["chosen"]["qps"] == 100.0

    broken = receipt(repo)
    broken["schema"] = "other"
    path.write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(GateError, match="schema"):
        load_receipt(path)

    missing = receipt(repo)
    del missing["provenance"]
    path.write_text(json.dumps(missing), encoding="utf-8")
    with pytest.raises(GateError, match="provenance"):
        load_receipt(path)


def test_cli_fails_closed_with_exit_2_on_stale_baseline(repo, tmp_path, capsys):
    baseline_path = tmp_path / "baseline.json"
    candidate_path = tmp_path / "candidate.json"
    baseline_path.write_text(json.dumps(receipt(repo)), encoding="utf-8")
    candidate_path.write_text(json.dumps(receipt(repo)), encoding="utf-8")
    changed = repo / "mycelium/store/ivf.py"
    changed.write_text(changed.read_text(encoding="utf-8") + "\n# stale\n", encoding="utf-8")

    code = main(
        [
            "--baseline",
            str(baseline_path),
            "--candidate",
            str(candidate_path),
            "--repo-root",
            str(repo),
        ]
    )
    output = capsys.readouterr().out
    assert code == 2
    assert "search gate:" in output
    assert "stale baseline" in output
    assert "mycelium/store/ivf.py" in output
    assert "python -m experiments.search_perf" in output


def test_compare_reports_the_hardware_classes(repo):
    baseline = receipt(repo)
    baseline["hardware"] = {"cpu": "AMD EPYC 9B14", "cores": 4, "ram_gb": 15.6}
    candidate = receipt(repo)
    candidate["hardware"] = {"cpu": "AMD EPYC 7763", "cores": 4, "ram_gb": 16.0}
    result = compare(baseline, candidate, repo_root=repo)
    assert result["hardware"]["comparable"] is True
    assert result["hardware"]["mismatch"] is None
    assert "AMD EPYC 9B14" in result["hardware"]["baseline"]


def test_compare_rejects_a_cross_class_pair_only_when_required(repo):
    baseline = receipt(repo)
    baseline["hardware"] = {"cpu": "AMD Ryzen 7 3800X", "cores": 4, "ram_gb": 7.8}
    candidate = receipt(repo)
    candidate["hardware"] = {"cpu": "AMD EPYC 9B14", "cores": 4, "ram_gb": 15.6}

    loose = compare(baseline, candidate, repo_root=repo)
    assert loose["ok"] is True
    assert "ram_gb differs" in loose["hardware"]["mismatch"]

    with pytest.raises(GateError, match="different hardware classes"):
        compare(baseline, candidate, require_same_hardware=True, repo_root=repo)


def test_cli_warns_about_cross_class_and_fails_when_required(repo, tmp_path, capsys):
    baseline = receipt(repo)
    baseline["hardware"] = {"cpu": "AMD Ryzen 7 3800X", "cores": 4, "ram_gb": 7.8}
    candidate = receipt(repo)
    candidate["hardware"] = {"cpu": "AMD EPYC 9B14", "cores": 4, "ram_gb": 15.6}
    baseline_path = tmp_path / "baseline.json"
    candidate_path = tmp_path / "candidate.json"
    baseline_path.write_text(json.dumps(baseline), encoding="utf-8")
    candidate_path.write_text(json.dumps(candidate), encoding="utf-8")
    argv = [
        "--baseline",
        str(baseline_path),
        "--candidate",
        str(candidate_path),
        "--repo-root",
        str(repo),
    ]

    assert main(argv) == 0
    assert "hardware class differs" in capsys.readouterr().err

    assert main([*argv, "--require-same-hardware"]) == 2
    captured = capsys.readouterr()
    assert "search gate:" in captured.out
    assert "different hardware classes" in captured.out
