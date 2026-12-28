#!/usr/bin/env python3
"""Check the issue-triage workflows for pinned actions and least privilege.

The intake workflow is a security boundary: it runs on untrusted issue text.
This gate checks that actions are pinned to full commit SHAs, permissions are
least-privilege, the workflow never checks out pull-request code, untrusted
issue fields are not interpolated into shell blocks, and only the fixed triage
labels can be applied. It also covers verify-lane-result.yml, the other
issue-triggered workflow (it holds issues: write, id-token: write, and
attestations: write). It performs local static checks only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PINNED_ACTION = re.compile(
    r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?@[0-9a-f]{40}$"
)
UNTRIATED_CONTEXT = re.compile(
    r"\$\{\{[^}]*github\.(?:event\.(?:issue|comment|pull_request|head_ref)|head_ref)[^}]*\}\}"
)
UNSAFE_SHELL_COMMAND = re.compile(
    r"(?<![\w-])(?:eval|curl|wget|nc|ncat)(?![\w-])"
)
ALLOWED_LABELS = (
    "submission-valid",
    "submission-invalid",
    "submission-needs-json",
    "negative-result",
)

import yaml


def parse_workflow(text: str) -> dict[str, Any]:
    try:
        data = yaml.safe_load(text)
    except Exception as error:
        raise ValueError(f"invalid workflow YAML: {error}") from error
    if not isinstance(data, dict):
        raise ValueError("workflow must be a YAML mapping")
    return data


def _trigger_block(data: dict[str, Any]) -> Any:
    if "on" in data:
        return data["on"]
    return data.get(True)


def _iter_steps(data: dict[str, Any]):
    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        return
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        for index, step in enumerate(steps):
            if isinstance(step, dict):
                yield str(job_name), index, job, step


def _permission_errors(label: str, permissions: Any, *, allow_issues_write: bool) -> list[str]:
    errors: list[str] = []
    if not isinstance(permissions, dict):
        return [f"{label}: permissions must be a mapping"]
    for scope, level in permissions.items():
        if level not in {"read", "write", "none"}:
            errors.append(f"{label}: invalid permission level {level!r} for {scope}")
            continue
        if level == "write":
            if scope == "issues" and allow_issues_write:
                continue
            errors.append(f"{label}: write permission is not allowed for {scope}")
    return errors


def check_workflow_text(name: str, text: str) -> dict[str, Any]:
    """Return check results for one issue-triggered workflow document."""
    errors: list[str] = []
    uses_seen: list[str] = []
    if "selftest" in name:
        kind = "selftest"
    elif name.startswith("verify-lane-result"):
        kind = "verify"
    else:
        kind = "validate"
    if "pull_request_target" in text:
        errors.append("workflow must not use pull_request_target")
    try:
        data = parse_workflow(text)
    except Exception as error:
        return {"name": name, "kind": kind, "ok": False, "errors": [str(error)], "uses": []}

    triggers = _trigger_block(data)
    if not isinstance(triggers, dict):
        errors.append("workflow triggers must be a mapping")
        trigger_names: set[str] = set()
    else:
        trigger_names = {str(key) for key in triggers}
    if kind == "validate":
        if trigger_names != {"issues"}:
            errors.append(
                "validate-issue workflow must be triggered only by issues events"
            )
        issue_trigger = triggers.get("issues") if isinstance(triggers, dict) else None
        types = issue_trigger.get("types") if isinstance(issue_trigger, dict) else None
        if not isinstance(types, list) or not {"opened", "edited"} <= {
            str(item) for item in types
        }:
            errors.append("issues trigger must include opened and edited types")
        if "secrets." in text:
            errors.append("validate-issue workflow must not reference repository secrets")
    elif kind == "verify":
        if trigger_names != {"issues", "workflow_dispatch"}:
            errors.append(
                "verify-lane-result workflow must be triggered only by issues events and workflow_dispatch"
            )
        issue_trigger = triggers.get("issues") if isinstance(triggers, dict) else None
        types = issue_trigger.get("types") if isinstance(issue_trigger, dict) else None
        if not isinstance(types, list) or not {"labeled", "edited"} <= {
            str(item) for item in types
        }:
            errors.append("issues trigger must include labeled and edited types")
        if "secrets." in text:
            errors.append(
                "verify-lane-result workflow must not reference repository secrets"
            )
    else:
        if "pull_request_target" in trigger_names:
            errors.append("selftest workflow must not use pull_request_target")
        if not trigger_names or not trigger_names <= {"pull_request", "push"}:
            errors.append("selftest workflow may only use pull_request and push triggers")
        if "pull_request" not in trigger_names and "pull_request" not in text:
            errors.append("selftest workflow should run on pull_request")

    top_permissions = data.get("permissions", "missing")
    if top_permissions == "missing":
        errors.append("workflow must declare explicit top-level permissions")
    elif kind == "validate":
        if top_permissions != {}:
            errors.append(
                "validate-issue top-level permissions must be empty {} so the job is least-privilege"
            )
    elif kind == "verify":
        if top_permissions != {}:
            errors.append(
                "verify-lane-result top-level permissions must be empty {} so each job is least-privilege"
            )
    else:
        if not isinstance(top_permissions, dict):
            errors.append("selftest permissions must be a mapping")
        else:
            errors.extend(
                _permission_errors(
                    "top-level", top_permissions, allow_issues_write=False
                )
            )
            if top_permissions != {"contents": "read"}:
                errors.append("selftest top-level permissions must be contents: read only")

    jobs = data.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        errors.append("workflow must define at least one job")
        jobs = {}

    if kind == "validate":
        triage_job = jobs.get("triage")
        if not isinstance(triage_job, dict):
            errors.append("validate-issue workflow must define a triage job")
        else:
            job_permissions = triage_job.get("permissions")
            if job_permissions != {"contents": "read", "issues": "write"}:
                errors.append(
                    "triage job permissions must be exactly contents: read and issues: write"
                )
    elif kind == "verify":
        if set(jobs) != {"verify", "selftest"}:
            errors.append(
                "verify-lane-result workflow must define exactly the verify and selftest jobs"
            )
        verify_job = jobs.get("verify")
        if not isinstance(verify_job, dict):
            errors.append("verify-lane-result workflow must define a verify job")
        elif verify_job.get("permissions") != {
            "contents": "read",
            "issues": "write",
            "id-token": "write",
            "attestations": "write",
        }:
            errors.append(
                "verify job permissions must be exactly contents: read, issues: write, "
                "id-token: write, and attestations: write"
            )
        selftest_job = jobs.get("selftest")
        if not isinstance(selftest_job, dict):
            errors.append("verify-lane-result workflow must define a selftest job")
        elif selftest_job.get("permissions") != {
            "contents": "read",
            "id-token": "write",
            "attestations": "write",
        }:
            errors.append(
                "selftest job permissions must be exactly contents: read, id-token: write, "
                "and attestations: write"
            )

    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        job_permissions = job.get("permissions")
        if kind == "selftest" and job_permissions is not None:
            if not isinstance(job_permissions, dict):
                errors.append(f"job {job_name}: permissions must be a mapping")
            else:
                errors.extend(
                    _permission_errors(
                        f"job {job_name}",
                        job_permissions,
                        allow_issues_write=False,
                    )
                )
        job_uses = job.get("uses")
        if isinstance(job_uses, str):
            uses_seen.append(job_uses)
            if not job_uses.startswith("./") and not PINNED_ACTION.match(job_uses):
                errors.append(f"job {job_name}: action is not pinned to a 40-char SHA: {job_uses}")

    saw_checkout = False
    for job_name, index, _job, step in _iter_steps(data):
        where = f"{job_name}.steps[{index}]"
        uses = step.get("uses")
        if isinstance(uses, str):
            uses_seen.append(uses)
            if not uses.startswith("./") and not PINNED_ACTION.match(uses):
                errors.append(f"{where}: action is not pinned to a 40-char SHA: {uses}")
            if uses.startswith("actions/checkout@"):
                saw_checkout = True
                with_block = step.get("with")
                if not isinstance(with_block, dict) or with_block.get("persist-credentials") is not False:
                    errors.append(
                        f"{where}: checkout must set persist-credentials: false"
                    )
        run_block = step.get("run")
        if isinstance(run_block, str):
            if UNSAFE_SHELL_COMMAND.search(run_block):
                errors.append(f"{where}: run block uses a disallowed network/eval command")
            for match in UNTRIATED_CONTEXT.finditer(run_block):
                errors.append(
                    f"{where}: untrusted expression interpolated into run block: {match.group(0)}"
                )
            if kind == "validate" and "${{" in run_block:
                errors.append(f"{where}: validate-issue run blocks must not interpolate expressions")
            if kind == "verify" and "${{" in run_block:
                errors.append(
                    f"{where}: verify-lane-result run blocks must not interpolate expressions"
                )
            if kind == "validate" and "github.event.issue.body" in run_block:
                errors.append(f"{where}: issue body is interpolated into a run block")
            if kind == "validate" and "github.event.issue.title" in run_block:
                errors.append(f"{where}: issue title is interpolated into a run block")
    if not saw_checkout:
        errors.append("workflow must pin actions/checkout with persist-credentials: false")

    if kind == "validate":
        triage_steps = {}
        label_steps = []
        for _job_name, _index, _job, step in _iter_steps(data):
            step_id = step.get("id")
            if isinstance(step_id, str):
                triage_steps[step_id] = step
            if step.get("name") == "Apply triage label":
                label_steps.append(step)
        triage = triage_steps.get("triage")
        if not isinstance(triage, dict):
            errors.append("validate-issue workflow must have a step with id: triage")
        else:
            script = str(triage.get("run") or "")
            if "--event-file" not in script or "GITHUB_EVENT_PATH" not in script:
                errors.append("triage step must pass --event-file \"$GITHUB_EVENT_PATH\"")
        if not label_steps:
            errors.append("validate-issue workflow must have an Apply triage label step")
        else:
            label_step = label_steps[0]
            label_script = str(label_step.get("run") or "")
            for expected in ALLOWED_LABELS:
                if expected not in label_script:
                    errors.append(
                        f"label step must allowlist triage label {expected}"
                    )
            if 'case "$LABEL"' not in label_script:
                errors.append("label step must allowlist the label with a case statement")
            if 'case "$ISSUE_NUMBER"' not in label_script:
                errors.append("label step must validate ISSUE_NUMBER is numeric")
            env = label_step.get("env")
            if not isinstance(env, dict) or "github.token" not in str(env.get("GH_TOKEN", "")):
                errors.append("label step must use github.token through env")
        if "GH_TOKEN" in text and "secrets." in text:
            errors.append("label step must use github.token, not a repository secret")

    return {
        "name": name,
        "kind": kind,
        "ok": not errors,
        "errors": errors,
        "uses": uses_seen,
    }


def default_paths() -> list[Path]:
    workflows = ROOT / ".github" / "workflows"
    paths = sorted(workflows.glob("validate-issue*.yml"))
    verify = workflows / "verify-lane-result.yml"
    if verify.is_file():
        paths.append(verify)
    return sorted(paths)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="workflow files (default: validate-issue*.yml)")
    parser.add_argument("--json", action="store_true", help="print JSON report")
    args = parser.parse_args(argv)
    paths = [Path(value) for value in args.paths] if args.paths else default_paths()
    if not paths:
        print("no validate-issue workflows found", file=sys.stderr)
        return 2
    reports = []
    failed = False
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            reports.append(
                {
                    "name": str(path),
                    "kind": "unknown",
                    "ok": False,
                    "errors": [f"cannot read workflow: {error}"],
                    "uses": [],
                }
            )
            failed = True
            continue
        report = check_workflow_text(path.name, text)
        reports.append(report)
        failed = failed or not report["ok"]
    if args.json:
        print(json.dumps({"schema": "mycelium-issue-actions@1", "ok": not failed, "workflows": reports}, indent=2))
    else:
        for report in reports:
            status = "ok" if report["ok"] else "FAIL"
            print(f"{status}: {report['name']} ({len(report['uses'])} action uses)")
            for error in report["errors"]:
                print(f"  error: {error}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
