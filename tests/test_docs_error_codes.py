"""Error-code tables in docs match the code constants."""

from __future__ import annotations

import re
from pathlib import Path

from mycelium import cli
from mycelium_ext.srv import contract

ROOT = Path(__file__).resolve().parents[1]
CLI_DOC = (ROOT / "docs" / "CLI.md").read_text(encoding="utf-8")
SRV_DOC = (ROOT / "docs" / "SRV.md").read_text(encoding="utf-8")


def _table_rows(text: str, heading: str) -> list[list[str]]:
    section = text.split(heading, 1)[1]
    lines = []
    started = False
    for line in section.splitlines():
        if line.startswith("|"):
            lines.append(line)
            started = True
        elif started:
            break
    assert len(lines) >= 3, f"no table after {heading!r}"
    rows = []
    for line in lines[2:]:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        rows.append(cells)
    return rows


def test_cli_exit_code_table_matches_constants_and_error_classes():
    documented = {}
    for code_cell, name_cell, _ in _table_rows(CLI_DOC, "## Exit codes"):
        code = int(code_cell.strip("`"))
        for name in name_cell.split(","):
            documented[name.strip().strip("`")] = code

    code_names = {
        "ok": cli.EXIT_OK,
        "validation": cli.EXIT_USAGE,
        "not_found": cli.EXIT_NOT_FOUND,
        "locked": cli.EXIT_LOCKED,
        "conflict": cli.EXIT_LOCKED,
        "integrity": cli.EXIT_INTEGRITY,
        "internal": cli.EXIT_INTEGRITY,
    }
    subclasses = {
        error.code: error.exit_code for error in cli.CliError.__subclasses__()
    }
    assert subclasses == {
        "validation": cli.EXIT_USAGE,
        "not_found": cli.EXIT_NOT_FOUND,
        "conflict": cli.EXIT_LOCKED,
        "locked": cli.EXIT_LOCKED,
        "integrity": cli.EXIT_INTEGRITY,
        "internal": cli.EXIT_INTEGRITY,
    }
    assert documented == {**code_names, **subclasses}


def test_srv_error_code_table_matches_constants_and_status_map():
    documented = {}
    for code_cell, status_cell, _ in _table_rows(SRV_DOC, "## Error codes"):
        documented[code_cell.strip("`")] = int(status_cell)

    constants = {
        name: getattr(contract, name)
        for name in dir(contract)
        if name.startswith("EFI_")
    }
    assert constants
    assert all(name == value for name, value in constants.items())
    assert {value for value in constants.values()} == set(documented)
    assert contract.SRV_ERROR_STATUS == documented
