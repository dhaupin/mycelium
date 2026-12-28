"""Audit round 2: task-key lane grammar, workflow gate, and delta merge driver."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import check_issue_actions as actions  # noqa: E402
import task_ids  # noqa: E402
from mycelium.store import delta  # noqa: E402
from mycelium.store.delta import DeltaRecord  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"
VERIFY = WORKFLOWS / "verify-lane-result.yml"
MERGE_SCRIPT = SCRIPTS / "merge-myc-delta.sh"


def test_canonical_lane_produces_keys_the_parsers_accept():
    assert task_ids.canonical_lane("my-lane") == "MYLANE"
    assert task_ids.canonical_lane("my_lane") == "MYLANE"
    assert task_ids.canonical_lane("---") is None

    state = task_ids.LocalState()
    key = task_ids.next_key(state, "my-lane", nonce_factory=lambda: "ABC12")
    assert key == "T001-MYLANE-ABC12"
    assert task_ids.TASK_KEY.findall(key) == [("001", "MYLANE", "ABC12")]
    rows = task_ids.parse_task_rows(f"| {key} | work | done |")
    assert [row.key for row in rows] == [key]
    local = task_ids.LocalState(
        rows=rows,
        tasks_text=f"| {key} | work | done |",
        ids={1},
        keys={key},
    )
    assert task_ids.check_local(local) == []
    with pytest.raises(ValueError, match="lane must not be empty"):
        task_ids.next_key(state, "---")


def test_action_gate_covers_verify_lane_result_workflow():
    defaults = {path.name for path in actions.default_paths()}
    assert "verify-lane-result.yml" in defaults
    report = actions.check_workflow_text(
        VERIFY.name, VERIFY.read_text(encoding="utf-8")
    )
    assert report["kind"] == "verify"
    assert report["ok"] is True, report["errors"]

    original = VERIFY.read_text(encoding="utf-8")
    injected = original.replace(
        "          marker=$(python3 - \"$GITHUB_EVENT_PATH\" <<'PY'\n",
        "          echo ${{ github.event.issue.title }}\n"
        "          marker=$(python3 - \"$GITHUB_EVENT_PATH\" <<'PY'\n",
        1,
    )
    report = actions.check_workflow_text(VERIFY.name, injected)
    assert report["ok"] is False
    assert any("untrusted expression" in error for error in report["errors"])

    extra_expression = original.replace(
        "          python scripts/verify_lane_issue.py \\\n",
        "          echo ${{ steps.verify.outputs.comment_marker }}\n"
        "          python scripts/verify_lane_issue.py \\\n",
        1,
    )
    report = actions.check_workflow_text(VERIFY.name, extra_expression)
    assert report["ok"] is False
    assert any("must not interpolate expressions" in error for error in report["errors"])

    widened = original.replace(
        "      attestations: write\n    steps:\n      - uses: actions/checkout@",
        "      attestations: write\n      packages: write\n    steps:\n      - uses: actions/checkout@",
        1,
    )
    report = actions.check_workflow_text(VERIFY.name, widened)
    assert report["ok"] is False
    assert any("verify job permissions" in error for error in report["errors"])

    secret = original.replace(
        "          REPOSITORY: ${{ github.repository }}\n",
        "          REPOSITORY: ${{ github.repository }}\n"
        "          LEAK: ${{ secrets.GITHUB_TOKEN }}\n",
        1,
    )
    report = actions.check_workflow_text(VERIFY.name, secret)
    assert report["ok"] is False
    assert any("must not reference repository secrets" in error for error in report["errors"])

    top = original.replace("permissions: {}\n", "permissions: write-all\n", 1)
    report = actions.check_workflow_text(VERIFY.name, top)
    assert report["ok"] is False
    assert any("top-level permissions" in error for error in report["errors"])


def _journal(path: Path, records) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    delta.append_delta(path, records, fsync=False)
    return path


def _put(key: str, value: int) -> DeltaRecord:
    return DeltaRecord(
        op=1,
        key=key,
        vector=np.array([float(value), 1.0], dtype=float),
        payload={"v": value},
    )


def _delete(key: str) -> DeltaRecord:
    return DeltaRecord(op=2, key=key, vector=None, payload=None)


def test_merge_driver_does_not_replay_base_records_when_only_one_side_changed(tmp_path):
    base = _journal(tmp_path / "base.delta", [_put("k", 1)])
    ours = tmp_path / "ours.delta"
    theirs = tmp_path / "theirs.delta"
    shutil.copyfile(base, ours)
    shutil.copyfile(base, theirs)
    delta.append_delta(ours, [_delete("k")], fsync=False)

    completed = subprocess.run(
        ["sh", str(MERGE_SCRIPT), str(base), str(ours), str(theirs)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    journal = delta.read_delta(ours)
    assert [(record.op, record.key) for record in journal.records] == [
        (1, "k"),
        (2, "k"),
    ]
    assert journal.deletes == 1
    # The put and its later delete are one repeated key; the buggy driver
    # replayed the base put a second time (three records, duplicate_records 2).
    assert journal.duplicates == 1
    assert journal.duplicate_records == 1


def test_merge_driver_appends_only_records_added_after_the_common_base(tmp_path):
    base = _journal(tmp_path / "base.delta", [_put("k", 1)])
    ours = tmp_path / "ours.delta"
    theirs = tmp_path / "theirs.delta"
    shutil.copyfile(base, ours)
    shutil.copyfile(base, theirs)
    delta.append_delta(ours, [_delete("k")], fsync=False)
    delta.append_delta(theirs, [_put("k", 2)], fsync=False)

    completed = subprocess.run(
        ["sh", str(MERGE_SCRIPT), str(base), str(ours), str(theirs)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    journal = delta.read_delta(ours)
    assert [(record.op, record.key, record.payload) for record in journal.records] == [
        (1, "k", {"v": 1}),
        (2, "k", None),
        (1, "k", {"v": 2}),
    ]
    assert journal.duplicate_records == 2


def test_merge_driver_fails_closed_when_a_side_rewrote_the_base(tmp_path):
    base = _journal(tmp_path / "base.delta", [_put("k", 1)])
    ours = tmp_path / "ours.delta"
    theirs = tmp_path / "theirs.delta"
    delta.append_delta(ours, [_put("k", 9)], fsync=False)
    delta.append_delta(theirs, [_put("k", 2)], fsync=False)
    before = ours.read_bytes()

    completed = subprocess.run(
        ["sh", str(MERGE_SCRIPT), str(base), str(ours), str(theirs)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode != 0
    assert "diverged MYCD3 journals" in completed.stderr
    assert ours.read_bytes() == before
