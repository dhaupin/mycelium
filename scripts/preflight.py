#!/usr/bin/env python3
"""One-command preflight for a contributor or an outside agent.

The script maps changed repository paths to focused checks so a contributor can
run the right local gates before opening a pull request:

    python scripts/preflight.py --changed
    python scripts/preflight.py --changed --dry-run --json
    python scripts/preflight.py --paths experiments/lane_sweep.py scripts/lane_rate_floor.py

By default the selected checks run in order and the first failure is reported.
Use ``--dry-run`` (or ``--list``) to print the plan without executing anything.
Unknown paths are listed as skipped and do not fail the command. Commands are
fixed argument lists (never shell strings), so path names are only data.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "mycelium-preflight@1"


def _py(*args: str) -> list[str]:
    return [sys.executable, *args]


def _display(argv: list[str]) -> str:
    if argv and argv[0] == sys.executable:
        return "python " + " ".join(argv[1:])
    return " ".join(argv)


def _normalize_path(value: str, root: Path) -> str | None:
    text = value.strip()
    if not text or "\x00" in text or "\n" in text or "\r" in text:
        return None
    candidate = Path(text)
    if candidate.is_absolute():
        try:
            candidate = candidate.resolve().relative_to(root.resolve())
        except (OSError, ValueError):
            return None
    parts = candidate.as_posix()
    while parts.startswith("./"):
        parts = parts[2:]
    if not parts or parts in {".", ".."} or parts.startswith("../") or "/../" in parts:
        return None
    return parts


def _match(path: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatch(path, pattern) for pattern in patterns)


def _add(
    checks: list[dict[str, Any]],
    seen: set[str],
    *,
    name: str,
    argv: list[str],
    path: str,
) -> None:
    if name in seen:
        for check in checks:
            if check["name"] == name and path not in check["paths"]:
                check["paths"].append(path)
        return
    seen.add(name)
    checks.append(
        {
            "name": name,
            "display": _display(argv),
            "argv": argv,
            "paths": [path],
            "status": "planned",
        }
    )


def plan(paths: list[str], root: Path = ROOT) -> dict[str, Any]:
    """Return the selected checks and unknown paths for the given paths."""
    normalized: list[str] = []
    skipped: list[dict[str, str]] = []
    for raw in paths:
        path = _normalize_path(raw, root)
        if path is None:
            skipped.append({"path": raw, "reason": "invalid or outside repository"})
        elif path not in normalized:
            normalized.append(path)

    checks: list[dict[str, Any]] = []
    seen: set[str] = set()
    _add(
        checks,
        seen,
        name="environment-doctor",
        argv=_py("-m", "experiments.doctor"),
        path="(environment)",
    )

    for path in normalized:
        matched = False

        def add(name: str, argv: list[str]) -> None:
            nonlocal matched
            matched = True
            _add(checks, seen, name=name, argv=argv, path=path)

        if _match(
            path,
            (".github/workflows/verify-lane-result.yml", "scripts/verify_lane_issue.py"),
        ):
            add("lane-attestation", _py("-m", "pytest", "-q", "tests/test_lane_attestation.py"))
        if _match(
            path,
            (
                ".github/workflows/validate-issue*.yml",
                "scripts/validate_issue.py",
                "scripts/check_issue_actions.py",
            ),
        ):
            add(
                "issue-intake",
                _py(
                    "-m",
                    "pytest",
                    "-q",
                    "tests/test_issue_validation.py",
                    "tests/test_issue_workflow.py",
                ),
            )
            add("issue-actions", _py("scripts/check_issue_actions.py"))
        if _match(
            path,
            (".github/workflows/pr-contract.yml", "scripts/pr_contract.py"),
        ):
            add("pr-contract", _py("-m", "pytest", "-q", "tests/test_pr_contract.py"))
        if path == "scripts/run_gate.py":
            add("run-gate", _py("-m", "pytest", "-q", "tests/test_run_gate.py"))
        if path == "scripts/preflight.py":
            add("preflight", _py("-m", "pytest", "-q", "tests/test_preflight.py"))
        if _match(
            path,
            (
                ".github/workflows/*.yml",
            ),
        ):
            add(
                "workflow-yaml",
                _py(
                    "-c",
                    "import pathlib, yaml; "
                    "[yaml.safe_load(p.read_text(encoding='utf-8')) "
                    "for p in sorted(pathlib.Path('.github/workflows').glob('*.yml'))]",
                ),
            )
        if _match(
            path,
            (
                ".github/workflows/scale-gate.yml",
                "experiments/search_perf.py",
                "experiments/search_gate.py",
                "experiments/reference_hardware.py",
                "labs/data/search_perf_baseline_20k.json",
            ),
        ):
            add(
                "search-gate",
                _py(
                    "-m",
                    "pytest",
                    "-q",
                    "tests/test_search_perf.py",
                    "tests/test_search_gate.py",
                    "tests/test_scale_gate.py",
                    "tests/test_reference_hardware.py",
                ),
            )
        if path == "experiments/lane_control.py":
            add("lane-control", _py("-m", "pytest", "-q", "tests/test_lane_control.py"))
        if path == "experiments/lane_sweep.py":
            add(
                "lane-sweep",
                _py(
                    "-m",
                    "pytest",
                    "-q",
                    "tests/test_timing_free_report.py",
                    "tests/test_lane_worker.py",
                    "tests/test_lane_sweep_profile.py",
                ),
            )
        if path == "mycelium/forage.py":
            add("forage", _py("-m", "pytest", "-q", "tests/test_forage.py"))
        if path == "mycelium/gistory.py":
            add("gistory", _py("-m", "pytest", "-q", "tests/test_gistory.py"))
        if path == "mycelium/colony.py":
            add("colony", _py("-m", "pytest", "-q", "tests/test_colony.py"))
        if path == "experiments/lane_plan.py":
            add("lane-plan", _py("-m", "pytest", "-q", "tests/test_lane_plan.py"))
        if path == "scripts/lane_rate_floor.py":
            add(
                "lane-rate-floor",
                _py("-m", "pytest", "-q", "tests/test_lane_rate_floor.py"),
            )
        if _match(
            path,
            (
                "experiments/lane_*.py",
                "mycelium/lane_*.py",
                "mycelium/store/lane_spec.py",
                "experiments/lane_worker.py",
                "experiments/lane_submit.py",
            ),
        ):
            add(
                "lane-core",
                _py(
                    "-m",
                    "pytest",
                    "-q",
                    "tests/test_lane_lab_core.py",
                    "tests/test_lane_submit.py",
                    "tests/test_lane_worker.py",
                ),
            )
        if _match(
            path,
            (
                "mycelium/store/packed.py",
                "shared/codec-core.js",
                "web/public/js/lane-codec.mjs",
            ),
        ):
            add(
                "codec-parity",
                _py(
                    "-m",
                    "pytest",
                    "-q",
                    "tests/test_codec_golden.py",
                    "tests/test_codec_scaffold.py",
                ),
            )
            add("codec-node", ["node", "--test", "tests/codec_golden.test.mjs"])
        if _match(path, ("web/src/*", "web/public/*", "web/public/data/*")):
            if _match(
                path,
                (
                    "web/public/data/codec_ideas.json",
                    "web/public/data/codec_negative_results.json",
                ),
            ):
                add(
                    "ideas-archive",
                    _py("-m", "pytest", "-q", "tests/test_ideas_archive.py"),
                )
            add("web-build", ["npm", "run", "build"])
            add(
                "web-contract",
                _py("-m", "pytest", "-q", "tests/test_web_contract.py"),
            )
        if _match(path, ("site.config.js", "packs/*")):
            add("sync-check", ["npm", "run", "sync:check"])
            add("lint-packs", ["npm", "run", "lint:packs"])
        if _match(
            path,
            (
                "docs/*",
                "README.md",
                "HUMANS.md",
                "AGENTS.md",
                "CONTRIBUTING.md",
                ".github/ISSUE_TEMPLATE/*",
                "schemas/*",
            ),
        ):
            add("docs-check", _py("scripts/check_docs.py"))
        if _match(path, ("labs/TASKS.md", "labs/reports/*")):
            add("task-ids", _py("scripts/task_ids.py", "check"))
        if _match(
            path,
            (
                "CHANGELOG.md",
                "pyproject.toml",
                "Cargo.toml",
                "Cargo.lock",
                "package.json",
                "package-lock.json",
                "crates/mycelium-core/pyproject.toml",
                "crates/mycelium-core/Cargo.toml",
                "capi/Cargo.toml",
                "srv/rust/Cargo.toml",
            ),
        ):
            add("release-check", _py("scripts/check_release.py"))
        if _match(
            path,
            (
                "mycelium_ext/adapters/sql/*",
                "experiments/sql_*.py",
                "tests/test_sql_*.py",
            ),
        ):
            sql_tests = [
                candidate
                for candidate in (
                    "tests/test_sql_corpus.py",
                    "tests/test_sql_dialects.py",
                    "tests/test_sql_planner.py",
                    "tests/test_sql_insert_floor.py",
                )
                if (root / candidate).is_file()
            ]
            if path.startswith("tests/test_sql_") and (root / path).is_file():
                selected = [path]
            else:
                selected = sql_tests
            if selected:
                add("sql-focused", _py("-m", "pytest", "-q", *selected))
        if _match(path, ("labs/data/*",)):
            if path.endswith("search_perf_baseline_20k.json"):
                pass
            else:
                add("live-frame", _py("-m", "pytest", "-q", "tests/test_live_frame.py"))

        if not matched:
            skipped.append({"path": path, "reason": "no focused check mapping"})

    return {
        "schema": SCHEMA,
        "ok": True,
        "dry_run": False,
        "paths": normalized,
        "checks": checks,
        "skipped": skipped,
    }


def _git_lines(root: Path, args: list[str]) -> list[str]:
    completed = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        return []
    return [line.strip() for line in completed.stdout.splitlines() if line.strip()]


def changed_paths(root: Path, base: str) -> list[str]:
    """Collect committed branch changes, staged changes, unstaged changes, and untracked files."""
    inside = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        raise ValueError(f"not a git repository: {root}")
    paths: list[str] = []
    base_ok = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    ).returncode == 0
    diff_range = f"{base}...HEAD" if base_ok else "HEAD"
    commands = [
        ["diff", "--name-only", diff_range],
        ["diff", "--name-only"],
        ["diff", "--name-only", "--cached"],
        ["ls-files", "--others", "--exclude-standard"],
    ]
    for args in commands:
        for line in _git_lines(root, args):
            if line not in paths:
                paths.append(line)
    return paths


def run_plan(plan_data: dict[str, Any], *, root: Path = ROOT, json_output: bool = False) -> int:
    ok = True
    for check in plan_data["checks"]:
        if not json_output:
            print(f"preflight: running {check['name']}: {check['display']}", flush=True)
        try:
            completed = subprocess.run(
                check["argv"],
                cwd=root,
                capture_output=json_output,
                text=json_output,
                check=False,
            )
            returncode = completed.returncode
            if json_output:
                check["stdout"] = (completed.stdout or "")[-8000:]
                check["stderr"] = (completed.stderr or "")[-8000:]
        except FileNotFoundError:
            returncode = 127
            check["stderr"] = f"command not found: {check['argv'][0]}"
            if not json_output:
                print(f"preflight: {check['stderr']}", file=sys.stderr)
        except OSError as error:
            returncode = 126
            check["stderr"] = str(error)
            if not json_output:
                print(f"preflight: cannot run {check['name']}: {error}", file=sys.stderr)
        check["returncode"] = returncode
        check["status"] = "passed" if returncode == 0 else "failed"
        if returncode != 0:
            ok = False
            stream = sys.stderr if json_output else sys.stdout
            print(
                f"::error title=preflight:{check['name']}::"
                f"preflight check {check['name']} failed with exit code {returncode}",
                file=stream,
            )
            if not json_output:
                break
    plan_data["ok"] = ok
    plan_data["dry_run"] = False
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--changed", action="store_true", help="collect changed paths from git")
    parser.add_argument(
        "--base",
        default="origin/staging",
        help="git base ref for --changed (default: origin/staging)",
    )
    parser.add_argument(
        "--paths",
        nargs="+",
        action="append",
        default=[],
        metavar="PATH",
        help="explicit repo-relative paths (may be repeated)",
    )
    parser.add_argument(
        "--dry-run",
        "--list",
        dest="dry_run",
        action="store_true",
        help="print the selected checks without running them",
    )
    parser.add_argument("--json", action="store_true", help="emit a JSON receipt")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=ROOT,
        help="repository root (default: repository containing this script)",
    )
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    explicit = [path for group in args.paths for path in group]
    if not args.changed and not explicit:
        parser.error("pass --changed or at least one --paths entry")
    paths = list(explicit)
    if args.changed:
        try:
            paths.extend(changed_paths(root, args.base))
        except ValueError as error:
            print(f"preflight: {error}", file=sys.stderr)
            return 2

    result = plan(paths, root=root)
    result["dry_run"] = bool(args.dry_run)
    result["base"] = args.base if args.changed else None
    result["repo_root"] = str(root)
    result["ok"] = True

    if args.dry_run:
        if args.json:
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            print(f"Preflight plan for {len(result['paths'])} path(s):")
            for check in result["checks"]:
                print(f"  - {check['name']}: {check['display']}")
            for item in result["skipped"]:
                print(f"  skipped {item['path']}: {item['reason']}")
        return 0

    if args.json:
        code = run_plan(result, root=root, json_output=True)
        print(json.dumps(result, indent=2, sort_keys=True))
        return code
    return run_plan(result, root=root, json_output=False)


if __name__ == "__main__":
    raise SystemExit(main())
