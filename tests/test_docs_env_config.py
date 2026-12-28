"""T472: documented MYCELIUM_* variables and site config keys match code."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SITE_CONFIG_DOC = ROOT / "docs" / "SITE_CONFIG.md"

# Coreforge-owned site config keys that this tree does not set in
# web/src/site.config.js. Keep this list in step with the pinned coreforge
# package; every entry is documented in docs/SITE_CONFIG.md.
OPTIONAL_COREFORGE_KEYS = {
    "release.binProbe",
    "release.packages",
    "docs.packages",
    "theme.overrides",
    "web.root",
    "web.dist",
    "web.build",
    "web.identityView",
    "web.tokens",
    "web.apps",
    "build.postbuild",
    "integrations",
}

ENV_TOKEN = re.compile(r"MYCELIUM_[A-Z0-9_]+(?:\*)?")
CODE_TOKEN = re.compile(r"MYCELIUM_[A-Z0-9_]+")
INLINE_CODE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
DOTTED_PATH = re.compile(
    r"(?<![A-Za-z0-9_.])([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)"
)

ENV_PATTERNS = [
    re.compile(r"os\.environ\.get\(\s*[\"'](MYCELIUM_[A-Z0-9_]+)[\"']"),
    re.compile(r"os\.environ\[\s*[\"'](MYCELIUM_[A-Z0-9_]+)[\"']"),
    re.compile(r"os\.environ\.pop\(\s*[\"'](MYCELIUM_[A-Z0-9_]+)[\"']"),
    re.compile(r"os\.environ\.setdefault\(\s*[\"'](MYCELIUM_[A-Z0-9_]+)[\"']"),
    re.compile(r"os\.getenv\(\s*[\"'](MYCELIUM_[A-Z0-9_]+)[\"']"),
    re.compile(r"(?:default|env)\s*=\s*[\"'](MYCELIUM_[A-Z0-9_]+)[\"']"),
    re.compile(r"process\.env\.(MYCELIUM_[A-Z0-9_]+)"),
    re.compile(r"process\.env\[\s*[\"'](MYCELIUM_[A-Z0-9_]+)[\"']"),
    re.compile(r"env::var\(\s*[\"'](MYCELIUM_[A-Z0-9_]+)[\"']"),
    re.compile(r"get\(\s*ENV\s*,\s*[\"'](MYCELIUM_[A-Z0-9_]+)[\"']"),
    re.compile(r"\$\{?(MYCELIUM_[A-Z0-9_]+)"),
    re.compile(r"getenv\(\s*[\"'](MYCELIUM_[A-Z0-9_]+)[\"']"),
]

SOURCE_DIRS = (
    "mycelium",
    "mycelium_ext",
    "capi",
    "srv",
    "integrations",
    "web/functions",
    "web/src",
    "scripts",
    "experiments",
)
SYMBOL_DIRS = SOURCE_DIRS + ("tests", ".github/workflows")
SOURCE_SUFFIXES = {
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".jsx",
    ".ts",
    ".tsx",
    ".c",
    ".h",
    ".rs",
    ".jl",
    ".sh",
    ".yml",
    ".yaml",
    ".json",
}
SKIP_PARTS = {"node_modules", "dist", "target", "_site", ".git", "__pycache__"}
FILE_OR_HOST_SUFFIXES = (
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".md",
    ".json",
    ".yml",
    ".yaml",
    ".txt",
    ".css",
    ".html",
    ".toml",
    ".py",
    ".sh",
    ".c",
    ".h",
    ".rs",
    ".jl",
    ".npz",
    ".db",
    ".hdf5",
    ".wasm",
    ".org",
    ".com",
    ".dev",
    ".net",
    ".io",
    ".ai",
    ".app",
)


def _doc_files() -> list[Path]:
    files = [
        path
        for path in DOCS.rglob("*.md")
        if not any(part.startswith(("_", ".")) for part in path.parts)
    ]
    for name in (
        "README.md",
        "HUMANS.md",
        "DEPLOY.md",
        "CONTRIBUTING.md",
        "AGENTS.md",
        "SECURITY.md",
        "LEGAL.md",
    ):
        path = ROOT / name
        if path.exists():
            files.append(path)
    for pattern in (
        "integrations/**/README.md",
        "web/functions/**/*.md",
        "web/src/shared/*.md",
    ):
        files.extend(path for path in ROOT.glob(pattern) if path.is_file())
    return sorted(set(files))


def _source_files(roots: tuple[str, ...]) -> list[Path]:
    files = []
    for root in roots:
        base = ROOT / root
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix not in SOURCE_SUFFIXES:
                continue
            if any(part in SKIP_PARTS for part in path.parts):
                continue
            files.append(path)
    return files


def _documented_env_tokens() -> dict[str, set[str]]:
    found: dict[str, set[str]] = defaultdict(set)
    for path in _doc_files():
        text = path.read_text(encoding="utf-8")
        for match in ENV_TOKEN.finditer(text):
            found[match.group(0)].add(path.relative_to(ROOT).as_posix())
    return dict(found)


def _code_tokens() -> set[str]:
    tokens: set[str] = set()
    for path in _source_files(SYMBOL_DIRS):
        text = path.read_text(encoding="utf-8", errors="ignore")
        tokens.update(match.group(0) for match in CODE_TOKEN.finditer(text))
    return tokens


def _code_env_reads() -> dict[str, set[str]]:
    found: dict[str, set[str]] = defaultdict(set)
    for path in _source_files(SOURCE_DIRS):
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pattern in ENV_PATTERNS:
            for match in pattern.finditer(text):
                found[match.group(1)].add(path.relative_to(ROOT).as_posix())
    return dict(found)


def test_documented_mycelium_env_vars_exist_in_code():
    code_tokens = _code_tokens()
    missing = {}
    for token, paths in sorted(_documented_env_tokens().items()):
        if token.endswith("*"):
            prefix = token[:-1]
            if not any(name.startswith(prefix) for name in code_tokens):
                missing[token] = sorted(paths)
        elif token not in code_tokens:
            missing[token] = sorted(paths)
    assert not missing, (
        "docs name MYCELIUM_* variables that do not exist in code:\n"
        + "\n".join(f"  {name}: {', '.join(paths)}" for name, paths in missing.items())
    )


def test_code_env_reads_are_documented():
    documented = _documented_env_tokens()
    wildcards = [token[:-1] for token in documented if token.endswith("*")]
    missing = {}
    for name, paths in sorted(_code_env_reads().items()):
        if name in documented or any(name.startswith(prefix) for prefix in wildcards):
            continue
        missing[name] = sorted(paths)
    assert not missing, (
        "code reads MYCELIUM_* variables that the docs do not name:\n"
        + "\n".join(f"  {name}: {', '.join(paths)}" for name, paths in missing.items())
    )


def _tracked_config_paths() -> tuple[set[str], set[str]]:
    source = (ROOT / "web" / "src" / "site.config.js").read_text(encoding="utf-8")
    config = json.loads(source[source.index("{") : source.rindex("}") + 1])
    leaves: set[str] = set()
    parents: set[str] = set()

    def walk(value: object, prefix: str = "") -> None:
        if not isinstance(value, dict) or not value:
            leaves.add(prefix)
            return
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(child, dict) and child:
                parents.add(path)
                walk(child, path)
            else:
                leaves.add(path)

    walk(config)
    return leaves, parents


def _known_config_paths() -> set[str]:
    leaves, parents = _tracked_config_paths()
    return leaves | parents | OPTIONAL_COREFORGE_KEYS


def _looks_like_file_or_host(token: str) -> bool:
    return token.lower().endswith(FILE_OR_HOST_SUFFIXES)


def _documented_config_candidates() -> dict[str, set[str]]:
    all_paths = _known_config_paths()
    roots = {path.split(".", 1)[0] for path in all_paths}
    found: dict[str, set[str]] = defaultdict(set)
    for path in _doc_files():
        text = path.read_text(encoding="utf-8")
        for inline in INLINE_CODE.findall(text):
            for match in DOTTED_PATH.finditer(inline):
                token = match.group(1)
                if token == "site.config.js":
                    continue
                normalized = (
                    token[len("site.config.") :]
                    if token.startswith("site.config.")
                    else token
                )
                if normalized.split(".", 1)[0] not in roots:
                    continue
                if _looks_like_file_or_host(normalized):
                    continue
                found[normalized].add(path.relative_to(ROOT).as_posix())
    return dict(found)


def test_documented_config_keys_exist_in_code():
    known = _known_config_paths()
    missing = {}
    for key, paths in sorted(_documented_config_candidates().items()):
        if key not in known:
            missing[key] = sorted(paths)
    assert not missing, (
        "docs name config keys unknown to site.config.js/coreforge:\n"
        + "\n".join(f"  {key}: {', '.join(paths)}" for key, paths in missing.items())
    )


def test_config_reference_covers_tracked_and_optional_keys():
    text = SITE_CONFIG_DOC.read_text(encoding="utf-8")
    leaves, _ = _tracked_config_paths()
    expected = leaves | OPTIONAL_COREFORGE_KEYS
    missing = sorted(key for key in expected if f"`{key}`" not in text)
    assert not missing, (
        "docs/SITE_CONFIG.md is missing config keys: " + ", ".join(missing)
    )
