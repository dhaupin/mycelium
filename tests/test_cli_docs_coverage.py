"""CLI commands, options, defaults, and lane profiles stay documented."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
from pathlib import Path

from mycelium import cli
from mycelium.cli import build_parser
from mycelium.lane_lab import profile_names

ROOT = Path(__file__).resolve().parents[1]
CLI_DOC = (ROOT / "docs" / "CLI.md").read_text(encoding="utf-8")
LANES_DOC = (ROOT / "docs" / "LANES.md").read_text(encoding="utf-8")
PROPOSALS_DOC = (ROOT / "docs" / "CODEC_PROPOSALS.md").read_text(encoding="utf-8")
NODE_CLI = (ROOT / "integrations" / "vant" / "bin" / "mycelium-db.js").read_text(encoding="utf-8")
PY_DOC = CLI_DOC.split("## Node CLI", 1)[0]
GROUP_PATHS = {("lane",), ("forage",)}


def _commands(parser, path=()):
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        for name, subparser in action.choices.items():
            child = path + (name,)
            yield child, subparser
            yield from _commands(subparser, child)


def _parsers():
    return {(): build_parser(), **dict(_commands(build_parser()))}


def _leaf_paths(parsers):
    return {path for path in parsers if path and path not in GROUP_PATHS}


def _synopsis_entries():
    block = re.search(r"## Synopsis\s*\n\s*```text\n(.*?)\n```", CLI_DOC, re.S).group(1)
    entries = {}
    current = None
    for line in block.splitlines():
        if not line.strip() or line.startswith("mycelium "):
            continue
        if not line[0].isspace():
            words = line.split()
            if words[0] in {"lane", "forage"}:
                path = (words[0], words[1])
                rest = " ".join(words[2:])
            else:
                path = (words[0],)
                rest = " ".join(words[1:])
            assert path not in entries, f"duplicate synopsis entry: {path}"
            entries[path] = rest
            current = path
        else:
            assert current is not None
            entries[current] += " " + line.strip()
    return entries


def _documented_flags(text):
    longs = set(re.findall(r"(?<![\w-])--[a-z][a-z0-9-]*", text))
    shorts = set(re.findall(r"(?<![\w-])-[a-z](?![\w-])", text))
    return longs, shorts


def _help_output(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        status = cli.main([*argv, "--help"])
    assert status == 0, f"--help failed for {argv}: {status}"
    return out.getvalue()


def test_help_synopsis_matches_parser_commands_and_flags():
    parsers = _parsers()
    synopsis = _synopsis_entries()
    leaf = _leaf_paths(parsers)
    missing = sorted(set(synopsis) - leaf)
    extra = sorted(leaf - set(synopsis))
    assert missing == [], f"documented commands missing from parser: {missing}"
    assert extra == [], f"parser commands missing from docs synopsis: {extra}"

    errors = []
    for path, text in synopsis.items():
        parser = parsers[path]
        doc_long, doc_short = _documented_flags(text)
        documented = doc_long | doc_short
        options = set()
        for action in parser._actions:
            if not action.option_strings:
                continue
            if "-h" in action.option_strings or "--json" in action.option_strings:
                continue
            options.update(action.option_strings)
            if not documented.intersection(action.option_strings):
                errors.append(
                    f"parser option missing from synopsis for {' '.join(path)}: "
                    f"{', '.join(action.option_strings)}"
                )
        for flag in sorted(documented):
            if flag not in options:
                errors.append(
                    f"documented flag missing from parser for {' '.join(path)}: {flag}"
                )
    assert errors == []


def test_help_runs_for_every_command_and_publishes_docs_link():
    parsers = _parsers()
    root = _help_output(())
    assert root.splitlines()[0].startswith("usage: mycelium ")
    assert "Local Mycelium vector database CLI" in root
    assert "Docs: https://docs.creadev.org/mycelium/cli" in root
    assert "Exit codes: 0 ok, 2 usage, 3 not found, 4 locked or conflict, 5 integrity." in root
    for path in parsers:
        if not path:
            continue
        output = _help_output(path)
        first = output.splitlines()[0]
        assert first.startswith("usage: mycelium"), f"{path}: {first}"
        assert " ".join(path) in first


def _logical_blocks(text):
    blocks = []
    pending = []

    def flush():
        if pending:
            blocks.append(" ".join(part.strip() for part in pending))
            pending.clear()

    in_code = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            flush()
            in_code = not in_code
            continue
        if in_code or not stripped:
            flush()
            continue
        if stripped.startswith(("#", "|", "- ", "* ")) or re.match(r"\d+\. ", stripped):
            flush()
            if stripped.startswith("|") or stripped.startswith(("- ", "* ")):
                blocks.append(stripped)
            continue
        pending.append(line)
    flush()
    return blocks


def _table_command(text):
    match = re.match(r"\|\s*`([^`]+)`\s*\|", text)
    if not match:
        return None
    words = tuple(match.group(1).split())
    if len(words) == 2 and words[0] in {"lane", "forage"}:
        return words
    if len(words) == 1:
        return words
    return None


def _flag_owners(parsers):
    owners = {}
    for path in _leaf_paths(parsers):
        for action in parsers[path]._actions:
            if not action.option_strings:
                continue
            for option in action.option_strings:
                if option.startswith("--") and option not in {"--help", "--json"}:
                    owners.setdefault(option, set()).add(path)
    return owners


def _documented_defaults():
    parsers = _parsers()
    owners = _flag_owners(parsers)
    claims = []
    for block in _logical_blocks(PY_DOC):
        context = _table_command(block)
        for match in re.finditer(
            r"`(--[a-z][a-z0-9-]*)`\s+defaults to\s+`?([A-Za-z0-9_.*'-]+)`?", block
        ):
            claims.append(
                (context, block, match.group(1), match.group(2).rstrip(".'"))
            )
        for match in re.finditer(
            r"defaults to `(--[a-z][a-z0-9-]*) '([^']+)'`", block
        ):
            claims.append((context, block, match.group(1), match.group(2)))
        for match in re.finditer(
            r"`(--[a-z][a-z0-9-]*)`[^`.()]*?\(default:?\s*`?([^`)]+?)`?\)", block
        ):
            claims.append((context, block, match.group(1), match.group(2).strip()))
        for match in re.finditer(
            r"reads `([A-Z][A-Z0-9_]*)` \(default `([^`]+)`\)", block
        ):
            claims.append((context, block, match.group(1), match.group(2)))
        for match in re.finditer(
            r"Default token, passphrase, and signing-key variables are "
            r"`([^`]+)`, `([^`]+)`, and `([^`]+)`",
            block,
        ):
            for flag, value in zip(
                ("--token-env", "--passphrase-env", "--signing-key-env"),
                match.groups(),
            ):
                claims.append((context, block, flag, value))
    return claims, parsers, owners


def _claim_owner(context, block, flag, parsers, owners):
    if context in parsers:
        return context
    mentioned = set(re.findall(r"--[a-z][a-z0-9-]*", block)) & owners.keys()
    common = set.intersection(*(owners[name] for name in mentioned)) if mentioned else set()
    if len(common) == 1:
        return next(iter(common))
    if flag in owners and len(owners[flag]) == 1:
        return next(iter(owners[flag]))
    return None


def test_documented_defaults_exist_in_parser_or_help():
    claims, parsers, owners = _documented_defaults()
    assert len(claims) >= 10, f"expected documented defaults, got {claims}"
    errors = []
    for context, block, flag, value in claims:
        owner = _claim_owner(context, block, flag, parsers, owners)
        if owner is None:
            errors.append(f"cannot resolve command for {flag} default {value!r}")
            continue
        parser = parsers[owner]
        if flag.startswith("-"):
            actions = [
                action
                for action in parser._actions
                if flag in action.option_strings
            ]
            if not actions:
                errors.append(f"documented default flag missing from parser: {owner} {flag}")
                continue
            action = actions[0]
            if action.default is not None:
                if str(action.default) != value:
                    errors.append(
                        f"{' '.join(owner)} {flag}: default {action.default!r} != documented {value!r}"
                    )
            elif value not in (action.help or ""):
                errors.append(
                    f"{' '.join(owner)} {flag}: default {value!r} not in parser default or help"
                )
        else:
            positionals = [
                action for action in parser._actions if not action.option_strings
            ]
            matches = [
                action
                for action in positionals
                if action.dest.upper() == flag or (action.metavar or "") == flag
            ]
            if not matches:
                errors.append(f"documented default positional missing: {owner} {flag}")
                continue
            action = matches[0]
            if str(action.default) != value:
                errors.append(
                    f"{' '.join(owner)} {flag}: default {action.default!r} != documented {value!r}"
                )
    assert errors == []


def test_init_documented_codec_defaults(tmp_path):
    outputs = []

    def run(argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = cli.main([*argv, "--json"])
        assert status == 0
        outputs.append(json.loads(out.getvalue()))

    run(["init", str(tmp_path / "default.npz"), "--dim", "64"])
    assert outputs[-1]["codec"] == "packed-residual-e8"
    run(["init", str(tmp_path / "d4.npz"), "--dim", "12", "--compact"])
    assert outputs[-1]["codec"] == "packed-d4"


def test_every_node_cli_command_and_option_is_documented():
    usage = re.search(r"const USAGE = `(.*?)`;", NODE_CLI, re.S).group(1)
    assert usage.splitlines()[0] == "mycelium-db - portable MYCS snapshot CLI"
    assert "Docs: https://docs.creadev.org/mycelium/cli" in usage
    commands = sorted(set(re.findall(r"mycelium-db ([a-z][a-z-]*)\b", usage)))
    commands = [name for name in commands if name not in {"help"}]
    options = sorted(set(re.findall(r"--[a-z][a-z-]*", usage)))
    missing = [name for name in commands + options if name not in CLI_DOC]
    assert missing == []

    node_doc = CLI_DOC.split("## Node CLI", 1)[1]
    usage_default = re.search(r"search --k defaults to (\d+)", usage)
    code_default = re.search(
        r"function parseTopK\(raw\) \{\s*if \(raw === undefined\) return (\d+);",
        NODE_CLI,
    )
    doc_default = re.search(r"`search --k` defaults to (\d+)", node_doc)
    assert usage_default and code_default and doc_default
    assert usage_default.group(1) == code_default.group(1) == doc_default.group(1)


def test_every_lane_profile_is_documented():
    missing = []
    for name in profile_names():
        if name not in LANES_DOC:
            missing.append(f"docs/LANES.md: {name}")
        if name not in PROPOSALS_DOC:
            missing.append(f"docs/CODEC_PROPOSALS.md: {name}")
    assert missing == []
