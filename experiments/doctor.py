"""Preflight for an agent: the imports, profiles, and Node the lane path needs.

    python -m experiments.doctor
    python -m experiments.doctor --json

Exits non-zero when a required import or Node is missing, and prints the install line.
"""

from __future__ import annotations

import argparse
import importlib
import json
import shutil
import sys

CHECKS = (
    ("numpy", 'pip install -e ".[dev,experiments]"'),
    ("sklearn", 'pip install -e ".[experiments]"'),
)


def collect() -> dict:
    report = {
        "python": sys.version.split()[0],
        "node": shutil.which("node"),
        "imports": {},
        "profiles": [],
    }
    for name, fix in CHECKS:
        try:
            importlib.import_module(name)
            report["imports"][name] = {"ok": True}
        except Exception as error:
            report["imports"][name] = {"ok": False, "fix": fix, "error": str(error)}
    try:
        from mycelium.lane_lab import PROFILES

        report["profiles"] = sorted(PROFILES)
    except Exception as error:
        report["profiles_error"] = str(error)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit JSON")
    args = parser.parse_args(argv)
    report = collect()
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        for name, state in report["imports"].items():
            suffix = "" if state["ok"] else " -> " + state["fix"]
            print(("ok   " if state["ok"] else "MISS ") + name + suffix)
        suffix = "" if report["node"] else " -> install Node 20+"
        print(("ok   " if report["node"] else "MISS ") + "node" + suffix)
        if report["profiles"]:
            print("profiles: " + ", ".join(report["profiles"]))
        else:
            print("profiles: (lane_lab import failed: %s)" % report.get("profiles_error"))
    missing = any(not state["ok"] for state in report["imports"].values())
    return 1 if missing or not report["node"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
