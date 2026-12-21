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
        "| T255-OPS-W4ERA | done |\n"
        "| T248 | done |\n"
    )
    assert [(row.number, row.lane, row.nonce) for row in rows] == [
        (249, "SQL", None),
        (250, "PERF", None),
        (255, "OPS", "W4ERA"),
        (248, None, None),
    ]
    assert rows[0].key == "T249-SQL"
    assert rows[1].key == "T250-PERF"
    assert rows[2].base_key == "T255-OPS"
    assert rows[2].key == "T255-OPS-W4ERA"


def test_collect_local_reads_reports_and_receipts(tmp_path: Path):
    (tmp_path / "labs/reports").mkdir(parents=True)
    (tmp_path / "labs/data").mkdir(parents=True)
    (tmp_path / "labs/TASKS.md").write_text("| T249-SQL | done |\n")
    (tmp_path / "labs/reports/T250_PERF_FILTERED.md").write_text("# T250-PERF\n")
    (tmp_path / "labs/data/bulk_delete_t251.json").write_text("{}")

    state = collect_local(tmp_path)

    assert state.ids == {249, 250, 251}
    assert state.artifacts[251] == ["labs/data/bulk_delete_t251.json"]


def test_collect_local_accepts_a_custom_task_log(tmp_path: Path):
    tasks = tmp_path / "TASKS.md"
    tasks.write_text("| T255-OPS-W4ERA | done |\n")

    state = collect_local(tmp_path, tasks_path=tasks)

    assert state.ids == {255}
    assert state.keys == {"T255-OPS-W4ERA"}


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
            TaskRow(255, "OPS", 4),
        ],
    )

    errors = check_local(state)

    assert any("duplicate task key T250-PERF" in error for error in errors)
    assert any("T251 at line 3 lacks a lane suffix" in error for error in errors)
    assert any("T255-OPS at line 4 lacks a nonce suffix" in error for error in errors)


def test_check_local_rejects_duplicate_base_with_distinct_nonces():
    state = LocalState(
        tasks_text="",
        rows=[
            TaskRow(255, "OPS", 1, "W4ERA"),
            TaskRow(255, "OPS", 2, "C8FXQ"),
        ],
    )

    errors = check_local(state)

    assert any("duplicate task base T255-OPS" in error for error in errors)


def test_next_key_uses_a_unique_nonce_and_skips_used_bases():
    state = LocalState(
        ids={249, 253},
        rows=[TaskRow(249, "SQL", 1)],
        keys={"T254-SQL-R6ZDC"},
    )

    assert next_key(state, "SQL", nonce_factory=lambda: "ABCDE") == (
        "T255-SQL-ABCDE"
    )

    state.rows.append(TaskRow(255, "SQL", 2, "ABCDE"))
    assert next_key(state, "SQL", nonce_factory=lambda: "FGHJK") == (
        "T256-SQL-FGHJK"
    )


def test_next_key_rejects_an_invalid_nonce():
    state = LocalState(ids={254})

    try:
        next_key(state, "SQL", nonce_factory=lambda: "ABCD")
    except ValueError as error:
        assert "Crockford Base32" in str(error)
    else:
        raise AssertionError("invalid nonce was accepted")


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


def test_check_github_requires_a_nonce_for_new_keys():
    state = LocalState(rows=[TaskRow(255, "OPS", 1, "W4ERA")], ids={255})
    scan = GitHubScan(
        prs=[
            {
                "number": 152,
                "title": "ops: missing nonce (T255-OPS)",
                "body": "",
                "files": [],
            }
        ]
    )

    errors = check_github(state, scan)

    assert any("without a nonce suffix" in error for error in errors)


def test_check_github_accepts_a_new_full_key():
    state = LocalState(rows=[TaskRow(255, "OPS", 1, "W4ERA")], ids={255})
    scan = GitHubScan(
        prs=[
            {
                "number": 153,
                "title": "ops: next key (T256-OPS-ABCDE)",
                "body": "",
                "files": [],
            }
        ]
    )

    assert check_github(state, scan) == []


def test_check_on_an_empty_tree_passes_without_a_key(tmp_path: Path, capsys):
    """A tree that adopted the protocol but logged no key yet must pass (#151).

    The summary line used `max(state.ids)` unguarded, so the first `check` in a
    fresh repo raised ValueError: max() iterable argument is empty.
    """
    from scripts.task_ids import main

    assert main(["--root", str(tmp_path), "check"]) == 0
    out = capsys.readouterr().out
    assert "task keys ok (0 rows, no keys yet)" in out
