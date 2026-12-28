"""Fenced and inline docs samples match real imports and CLI --help output."""

from __future__ import annotations

import argparse
import ast
import contextlib
import importlib
import io
import re
import shlex
import subprocess
import sys
import textwrap
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

from mycelium import cli
from mycelium.cli import build_parser

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {"mycelium", "mycelium_ext"}
PYTHON_IMPORT_RE = re.compile(
    r"^\s*(?:import\s+mycelium(?:_ext)?\b"
    r"|from\s+mycelium(?:_ext)?(?:\.\w+)*\s+import\b)",
    re.MULTILINE,
)
FENCE_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<fence>`{3,}|~{3,})(?P<info>[^\n]*)\n"
    r"(?P<body>.*?)^(?P=indent)(?P=fence)[ \t]*$",
    re.MULTILINE | re.DOTALL,
)
ENV_PREFIX = r"(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)*"
START_RE = re.compile(
    rf"^{ENV_PREFIX}(?:mycelium\s"
    r"|python3?\s+-m\s+(?:mycelium|mycelium_ext\.connectors\.sql)\s)"
)
FLAG_RE = re.compile(r"^--?[A-Za-z][A-Za-z0-9-]*$")
GROUP_COMMANDS = {"lane", "forage"}


def _doc_paths() -> list[Path]:
    paths = sorted((ROOT / "docs").rglob("*.md"))
    for relative in (
        "README.md",
        "HUMANS.md",
        "DEPLOY.md",
        "CONTRIBUTING.md",
        "integrations/vant/README.md",
    ):
        path = ROOT / relative
        if path.exists():
            paths.append(path)
    shared = ROOT / "web" / "src" / "shared"
    if shared.exists():
        paths.extend(sorted(shared.glob("*.md")))
    return paths


def _fenced_blocks(text: str) -> Iterable[str]:
    for match in FENCE_RE.finditer(text):
        yield textwrap.dedent(match.group("body"))


def _label(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _commands_from_block(body: str) -> Iterable[str]:
    current: str | None = None
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if current is None:
            if START_RE.match(line):
                current = line
            else:
                continue
        elif line:
            current += " " + line
        else:
            yield current
            current = None
            continue

        if current.endswith("\\"):
            current = current[:-1].rstrip() + " "
        else:
            yield current
            current = None
    if current is not None:
        yield current


def _inline_commands(text: str) -> Iterable[str]:
    fence: str | None = None
    for line in text.splitlines():
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence is not None:
            continue
        for span in re.findall(r"`([^`\n]+)`", line):
            raw = span.strip()
            if START_RE.match(raw):
                yield raw


def _all_parser_paths() -> set[tuple[str, ...]]:
    paths: set[tuple[str, ...]] = {()}

    def walk(parser, prefix=()):
        for action in parser._actions:
            if not isinstance(action, argparse._SubParsersAction):
                continue
            for name, subparser in action.choices.items():
                child = prefix + (name,)
                paths.add(child)
                walk(subparser, child)

    walk(build_parser())
    return paths


VALID_PATHS = _all_parser_paths()


def _parse_help_flags(text: str) -> frozenset[str]:
    flags: set[str] = set()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("-"):
            continue
        header = re.split(r"\s{2,}", stripped, maxsplit=1)[0]
        flags.update(re.findall(r"(?<![\w-])--?[A-Za-z][A-Za-z0-9-]*", header))
    return frozenset(flags)


@lru_cache(maxsize=None)
def _help_flags(path: tuple[str, ...]) -> frozenset[str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        status = cli.main([*path, "--help"])
    assert status == 0, f"--help failed for {path}: {status}"
    return _parse_help_flags(out.getvalue())


@lru_cache(maxsize=1)
def _sql_help_flags() -> frozenset[str]:
    result = subprocess.run(
        [sys.executable, "-m", "mycelium_ext.connectors.sql", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return _parse_help_flags(result.stdout)


def _parse_invocation(raw: str) -> tuple[str, list[str]] | None:
    try:
        tokens = shlex.split(raw, comments=True)
    except ValueError:
        return None
    while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
        tokens.pop(0)
    if not tokens:
        return None
    if tokens[0] == "mycelium":
        return "mycelium", tokens[1:]
    if tokens[0] in {"python", "python3"} and len(tokens) >= 3 and tokens[1] == "-m":
        if tokens[2] == "mycelium":
            return "mycelium", tokens[3:]
        if tokens[2] == "mycelium_ext.connectors.sql":
            return "sql", tokens[3:]
    return None


def _flags(tokens: Iterable[str]) -> list[str]:
    flags: list[str] = []
    for token in tokens:
        if token == "--" or not token.startswith("-"):
            continue
        name = token.split("=", 1)[0]
        if FLAG_RE.match(name):
            flags.append(name)
    return flags


def _shell_command_issues(label: str, raw: str) -> tuple[list[str], bool]:
    parsed = _parse_invocation(raw)
    if parsed is None:
        return [], False
    module, args = parsed
    if args and args[0].startswith("["):
        return [], False
    if module == "sql":
        allowed = _sql_help_flags()
        issues = [
            f"{label}: `{raw}` uses flag {flag!r} missing from --help"
            for flag in _flags(args)
            if flag not in allowed
        ]
        return issues, True

    nonflags = [token for token in args if not token.startswith("-")]
    command_index = next(
        (index for index, token in enumerate(args) if not token.startswith("-")), None
    )
    if not nonflags:
        path: tuple[str, ...] = ()
        before, after = args, []
    else:
        first = nonflags[0]
        path = (first,)
        if first in GROUP_COMMANDS and len(nonflags) > 1:
            path = (first, nonflags[1])
        if any("/" in token for token in path):
            return [], False
        before = args[:command_index]
        after = args[command_index + 1 :]

    if path not in VALID_PATHS:
        return [f"{label}: `{raw}` names unknown command {path!r}"], True

    root_flags = _help_flags(())
    path_flags = _help_flags(path)
    issues = []
    for flag in _flags(before):
        if flag not in root_flags:
            issues.append(f"{label}: `{raw}` uses flag {flag!r} missing from --help")
    for flag in _flags(after):
        if flag not in path_flags:
            issues.append(f"{label}: `{raw}` uses flag {flag!r} missing from --help")
    return issues, True


def code_sample_issues(paths: Iterable[Path]) -> tuple[list[str], int, int]:
    issues: list[str] = []
    import_blocks = 0
    commands = 0

    for path in paths:
        label = _label(path)
        text = path.read_text(encoding="utf-8")
        for body in _fenced_blocks(text):
            if PYTHON_IMPORT_RE.search(body):
                import_blocks += 1
                try:
                    tree = ast.parse(body)
                except SyntaxError as exc:
                    issues.append(f"{label}: Python sample does not parse: {exc}")
                else:
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Import):
                            for alias in node.names:
                                if alias.name.split(".")[0] not in PACKAGES:
                                    continue
                                try:
                                    importlib.import_module(alias.name)
                                except Exception as exc:
                                    issues.append(
                                        f"{label}: `import {alias.name}` failed: {exc}"
                                    )
                        elif isinstance(node, ast.ImportFrom):
                            module_name = node.module or ""
                            if node.level or module_name.split(".")[0] not in PACKAGES:
                                continue
                            try:
                                module = importlib.import_module(module_name)
                            except Exception as exc:
                                issues.append(
                                    f"{label}: `from {module_name} import ...` failed: {exc}"
                                )
                                continue
                            for alias in node.names:
                                if alias.name == "*":
                                    issues.append(
                                        f"{label}: star import from {module_name} cannot be checked"
                                    )
                                elif not hasattr(module, alias.name):
                                    issues.append(
                                        f"{label}: `from {module_name} import {alias.name}` "
                                        "names a missing attribute"
                                    )

            for raw in _commands_from_block(body):
                found, checked = _shell_command_issues(label, raw)
                issues.extend(found)
                commands += int(checked)

        for raw in _inline_commands(text):
            found, checked = _shell_command_issues(label, raw)
            issues.extend(found)
            commands += int(checked)

    return issues, import_blocks, commands


def test_docs_code_samples_match_code_and_cli_help():
    issues, import_blocks, commands = code_sample_issues(_doc_paths())
    assert import_blocks >= 20, f"expected many Python import samples, saw {import_blocks}"
    assert commands >= 100, f"expected many CLI command samples, saw {commands}"
    assert issues == [], "\n".join(issues)


def test_docs_code_sample_checker_reports_missing_import_and_flag(tmp_path: Path):
    sample = tmp_path / "sample.md"
    sample.write_text(
        "# Sample\n\n"
        "```python\n"
        "from mycelium import DefinitelyNotARealName\n"
        "```\n\n"
        "```sh\n"
        "mycelium init demo.npz --definitely-not-a-flag\n"
        "```\n",
        encoding="utf-8",
    )
    issues, import_blocks, commands = code_sample_issues([sample])
    assert import_blocks == 1
    assert commands == 1
    assert any(
        "from mycelium import DefinitelyNotARealName" in issue
        and "missing attribute" in issue
        for issue in issues
    ), issues
    assert any(
        "--definitely-not-a-flag" in issue and "missing from --help" in issue
        for issue in issues
    ), issues
