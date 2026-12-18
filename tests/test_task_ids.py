from __future__ import annotations

from pathlib import Path

from scripts.task_ids import (
    GitHubScan,
    LocalState,
    TaskRow,
    canonical_lane,
    check_github,
    check_local,
    collect_local,
    next_key,
    parse_task_rows,
)


def test_canonical_lane_accepts_legacy_labels():
    assert canonical_lane("SQL") == "SQL"
    assert canonical_lane("Performance") == "PERF"
    assert canonical_lane("perf") == "PERF"
    assert canonical_lane("Reliability") == "REL"
    assert canonical_lane("Routing") == "ROUTING"
    assert canonical_lane(None) is None


def test_parse_task_rows_reads_lane_suffixes():
    rows = parse_task_rows(
        "| T249-SQL | done |\n"
        "| T250 - Performance | done |\n"
        "| T248 | done |\n"
    )
    assert [(row.number, row.lane) for row in rows] == [
        (249, "SQL"),
        (250, "PERF"),
        (248, None),
    ]
    assert rows[0].key == "T249-SQL"
    assert rows[1].key == "T250-PERF"


def test_collect_local_reads_reports_and_receipts(tmp_path: Path):
    (tmp_path / "labs/reports").mkdir(parents=True)
    (tmp_path / "labs/data").mkdir(parents=True)
    (tmp_path / "labs/TASKS.md").write_text("| T249-SQL | done |\n")
    (tmp_path / "labs/reports/T250_PERF_FILTERED.md").write_text("# T250-PERF\n")
    (tmp_path / "labs/data/bulk_delete_t251.json").write_text("{}")

    state = collect_local(tmp_path)

    assert state.ids == {249, 250, 251}
    assert state.artifacts[251] == ["labs/data/bulk_delete_t251.json"]


def test_check_local_rejects_artifacts_missing_from_tasks(tmp_path: Path):
    (tmp_path / "labs/reports").mkdir(parents=True)
    (tmp_path / "labs/TASKS.md").write_text("| T249-SQL | done |\n")
    (tmp_path / "labs/reports/T253_PERF_HIDDEN.md").write_text("# hidden\n")

    errors = check_local(collect_local(tmp_path))

    assert any("T253" in error and "TASKS.md" in error for error in errors)


def test_check_local_rejects_duplicate_key_and_missing_lane():
    state = LocalState(
        tasks_text="",
        rows=[
            TaskRow(250, "PERF", 1),
            TaskRow(250, "PERF", 2),
            TaskRow(251, None, 3),
        ],
    )

    errors = check_local(state)

    assert any("duplicate task key T250-PERF" in error for error in errors)
    assert any("T251 at line 3 lacks a lane suffix" in error for error in errors)


def test_next_key_skips_used_numbers():
    state = LocalState(ids={249, 253}, rows=[TaskRow(249, "SQL", 1)])

    assert next_key(state, "SQL") == "T254-SQL"

    state.rows.append(TaskRow(254, "SQL", 2))
    assert next_key(state, "SQL") == "T255-SQL"


def test_check_github_rejects_an_undeclared_artifact():
    state = LocalState(rows=[TaskRow(249, "SQL", 1)], ids={249})
    scan = GitHubScan(
        prs=[
            {
                "number": 149,
                "title": "perf: filtered search (T250-PERF)",
                "body": "",
                "files": [
                    {"path": "labs/reports/T250_PERF_FILTERED.md"},
                    {"path": "labs/reports/T251_PERF_HIDDEN.md"},
                ],
            }
        ]
    )

    errors = check_github(state, scan)

    assert any("PR #149 adds a T251 artifact" in error for error in errors)


def test_check_github_rejects_a_key_already_in_tasks():
    state = LocalState(rows=[TaskRow(249, "SQL", 1)], ids={249})
    scan = GitHubScan(
        prs=[
            {
                "number": 151,
                "title": "sql: duplicate (T249-SQL)",
                "body": "",
                "files": [],
            }
        ]
    )

    errors = check_github(state, scan)

    assert any("already used in TASKS.md" in error for error in errors)
