"""CLI commands, options, and lane profiles stay documented."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from mycelium.cli import build_parser
from mycelium.lane_lab import profile_names

ROOT = Path(__file__).resolve().parents[1]
CLI_DOC = (ROOT / "docs" / "CLI.md").read_text(encoding="utf-8")
LANES_DOC = (ROOT / "docs" / "LANES.md").read_text(encoding="utf-8")
PROPOSALS_DOC = (ROOT / "docs" / "CODEC_PROPOSALS.md").read_text(encoding="utf-8")
NODE_CLI = (ROOT / "integrations" / "vant" / "bin" / "mycelium-db.js").read_text(encoding="utf-8")


def _commands(parser, path=()):
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        for name, subparser in action.choices.items():
            child = path + (name,)
            yield child, subparser
            yield from _commands(subparser, child)


def test_every_cli_command_and_option_is_documented():
    missing = []
    for path, parser in _commands(build_parser()):
        label = " ".join(path)
        if label not in CLI_DOC:
            missing.append(label)
        for action in parser._actions:
            if action.option_strings and action.option_strings[0] == "-h":
                continue
            for option in action.option_strings:
                if option.startswith("-") and option not in CLI_DOC:
                    missing.append(f"{label} {option}")
    assert missing == []


def test_every_node_cli_command_and_option_is_documented():
    usage = re.search(r"const USAGE = `(.*?)`;", NODE_CLI, re.S).group(1)
    commands = sorted(set(re.findall(r"mycelium-db ([a-z][a-z-]*)", usage)))
    options = sorted(set(re.findall(r"--[a-z][a-z-]*", usage)))
    missing = [name for name in commands + options if name not in CLI_DOC]
    assert missing == []


def test_every_lane_profile_is_documented():
    missing = []
    for name in profile_names():
        if name not in LANES_DOC:
            missing.append(f"docs/LANES.md: {name}")
        if name not in PROPOSALS_DOC:
            missing.append(f"docs/CODEC_PROPOSALS.md: {name}")
    assert missing == []
