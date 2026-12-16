#!/usr/bin/env python3
"""Run a reproducible Mycelium scale or soak audit on this host.

The official profiles are explicit; the long profiles are opt-in. Every run
writes to a durable work directory, never to ``/tmp`` by default, and keeps the
raw runner receipt alongside a host/audit envelope.

    python scripts/ops/audit.py doctor
    python scripts/ops/audit.py scale --profile sift100k --data-dir /data/sift.hdf5
    python scripts/ops/audit.py scale --profile sift1m --data-dir /data/sift.hdf5
    python scripts/ops/audit.py soak --level smoke
    python scripts/ops/audit.py --work-dir /srv/mycelium/audit soak --level 24h --resume
    python scripts/ops/audit.py solve --jobs 20
    python scripts/ops/audit.py soak --level smoke --solve-jobs 20
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
from argparse import Namespace
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WORK = Path(
    os.environ.get(
        "MYCELIUM_AUDIT_DIR",
        Path.home() / ".local" / "share" / "mycelium" / "audit",
    )
)
LEVELS = {
    "smoke": 60.0,
    "1h": 3600.0,
    "6h": 21600.0,
    "24h": 86400.0,
}
DEFAULT_LANES = ("d4.v1.d64.b4.q2", "d4.v1.d64.b4.q4", "e8.v1.d64.b8.q6.r5")
LANE_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _lane_ids(limit: int) -> list[str]:
    """Pick measured Pareto lanes from the committed sweep report."""
    report = ROOT / "labs" / "data" / "lane_sweep_report.json"
    lanes: list[str] = []
    if report.exists():
        try:
            data = json.loads(report.read_text(encoding="utf-8"))
            rows = data.get("pareto") or data.get("candidates") or []
            lanes = [
                str(row["lane_id"])
                for row in rows
                if isinstance(row, dict) and row.get("lane_id")
            ]
        except (OSError, ValueError, KeyError):
            lanes = []
    if not lanes:
        lanes = list(DEFAULT_LANES)
    return lanes[: max(1, limit)]


PROFILES = {
    "synthetic100k": {
        "corpus": "synthetic",
        "count": 100_000,
        "dim": 64,
        "queries": 200,
        "index": "flat",
        "compact": False,
    },
    "sift100k": {
        "corpus": "sift1m",
        "limit": 100_000,
        "queries": 200,
        "index": "e8ivf",
        "nprobe": 8,
        "compact": True,
    },
    "sift1m": {
        "corpus": "sift1m",
        "limit": 0,
        "queries": 200,
        "index": "e8ivf",
        "nprobe": 8,
        "compact": True,
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _ram_gb() -> float | None:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                return round(int(line.split()[1]) / 1024 / 1024, 1)
    except OSError:
        pass
    return None


def _disk_free_gb(path: Path) -> float:
    try:
        return round(shutil.disk_usage(path).free / 1024**3, 1)
    except OSError:
        return 0.0


def _container_hint() -> str | None:
    if Path("/.dockerenv").exists():
        return "docker"
    try:
        text = Path("/proc/1/cgroup").read_text(encoding="utf-8")
    except OSError:
        return None
    for marker in ("kubepods", "docker", "containerd", "podman"):
        if marker in text:
            return marker
    return None


def host_record(work: Path) -> dict:
    return {
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or "unknown",
        "cpu_count": os.cpu_count() or 1,
        "ram_gb": _ram_gb(),
        "disk_free_gb": _disk_free_gb(work),
        "python": platform.python_version(),
        "git_sha": _git_sha(),
        "native": os.environ.get("MYCELIUM_NATIVE", "auto"),
        "container": _container_hint(),
    }


def _run(command: list[str], *, dry_run: bool) -> None:
    print("+ " + " ".join(command), flush=True)
    if dry_run:
        return
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    subprocess.run(command, cwd=ROOT, env=env, check=True)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.replace(temporary, path)


def _receipt_digest(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _envelope(
    *,
    kind: str,
    profile: str,
    work: Path,
    receipt: Path,
    command: list[str],
    started: float,
    extra: dict | None = None,
) -> dict:
    return {
        "schema": "mycelium-audit@1",
        "kind": kind,
        "profile": profile,
        "generated": _now(),
        "elapsed_s": round(time.perf_counter() - started, 3),
        "host": host_record(work),
        "command": command,
        "receipt": str(receipt),
        "receipt_sha256": _receipt_digest(receipt),
        **(extra or {}),
    }


def _scale_command(args, out: Path, db: Path) -> list[str]:
    profile = PROFILES[args.profile]
    command = [
        sys.executable,
        "-m",
        "experiments.scale_run",
        "--corpus",
        profile["corpus"],
        "--queries",
        str(args.queries or profile["queries"]),
        "--index",
        profile["index"],
        "--batch",
        "10000",
        "--warm-index",
        "--reopen",
        "--path",
        str(db),
        "--out",
        str(out),
        "--disk",
        args.disk or "unknown",
    ]
    if profile.get("nprobe") is not None:
        command.extend(["--nprobe", str(profile["nprobe"])])
    if profile.get("compact"):
        command.append("--compact")
    if profile["corpus"] == "synthetic":
        command.extend(
            ["--count", str(profile["count"]), "--dim", str(profile["dim"])]
        )
    else:
        if not args.data_dir:
            raise SystemExit(
                f"--data-dir is required for profile {args.profile}; "
                "pass the SIFT HDF5 file or fvecs directory"
            )
        command.extend(["--data-dir", str(Path(args.data_dir).expanduser())])
        if profile.get("limit"):
            command.extend(["--limit", str(profile["limit"])])
    if args.max_rss_mb:
        command.extend(["--max-rss-mb", str(args.max_rss_mb)])
    return command


def _soak_command(args, out: Path) -> tuple[list[str], float, Path]:
    seconds = LEVELS[args.level]
    if args.soak_seconds is not None:
        seconds = args.soak_seconds
    soak_dir = (
        Path(args.soak_dir).expanduser()
        if args.soak_dir
        else Path(args.work_dir).expanduser() / "soak"
    )
    command = [
        sys.executable,
        "-m",
        "experiments.reliability",
        "--soak-only",
        "--soak-dir",
        str(soak_dir),
        "--soak-seconds",
        str(seconds),
        "--out",
        str(out),
        "--seed",
        str(args.seed),
        "--rss-interval",
        str(args.rss_interval),
        "--window-seconds",
        str(args.window_seconds),
        "--checkpoint-interval",
        str(args.checkpoint_interval),
    ]
    retain = args.retain_cycles
    if retain is None:
        retain = 100 if seconds >= 3600 else 0
    command.extend(["--retain-cycles", str(retain)])
    if args.max_rss_mb:
        command.extend(["--max-rss-mb", str(args.max_rss_mb)])
    if args.segment_seconds:
        command.extend(["--segment-seconds", str(args.segment_seconds)])
    if args.resume:
        command.append("--resume")
    return command, seconds, soak_dir


def _solve(args) -> int:
    """Run opt-in, data-only lane solves and estimate this host's throughput."""
    if args.jobs < 1:
        raise SystemExit("--jobs must be at least 1")
    work = Path(args.work_dir).expanduser()
    out_dir = Path(args.out_dir).expanduser() if args.out_dir else work / "solves"
    work.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    lanes = [lane.strip() for lane in args.lanes.split(",") if lane.strip()]
    if not lanes:
        lanes = _lane_ids(args.jobs)
    if any(not LANE_RE.fullmatch(lane) for lane in lanes):
        raise SystemExit("--lanes contains an unsafe lane id")
    jobs = []
    started = time.perf_counter()
    for index in range(args.jobs):
        lane = lanes[index % len(lanes)]
        output = out_dir / f"solve-{index:04d}-{lane}.json"
        command = [
            sys.executable,
            "-m",
            "experiments.lane_worker",
            "--lane",
            lane,
            "--submitter",
            args.submitter,
            "--notes",
            "opt-in community audit; no network",
            "--output",
            str(output),
        ]
        job_started = time.perf_counter()
        _run(command, dry_run=args.dry_run)
        jobs.append(
            {
                "lane": lane,
                "elapsed_s": round(time.perf_counter() - job_started, 3),
                "output": str(output),
                "dry_run": bool(args.dry_run),
            }
        )
    elapsed = time.perf_counter() - started
    if args.dry_run:
        return 0
    per_hour = round(len(jobs) / max(elapsed, 1e-9) * 3600, 1)
    cores = os.cpu_count() or 1
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    raw = {
        "schema": "mycelium-solve-run@1",
        "generated": _now(),
        "jobs": jobs,
        "measured_solves": len(jobs),
        "elapsed_s": round(elapsed, 3),
        "measured_per_hour": per_hour,
        "estimated_per_day": round(per_hour * 24, 0),
        "estimated_parallel_per_hour": round(per_hour * cores, 1),
        "estimate_note": (
            "measured sequentially on this host; the parallel figure is an "
            "upper-bound estimate from CPU count, not a measured run"
        ),
        "network": False,
        "marginal_cost": "owned hardware and electricity only; no upload",
    }
    receipt = out_dir / f"solve-{stamp}.json"
    _write_json(receipt, raw)
    envelope = _envelope(
        kind="solve",
        profile=f"{len(jobs)} lanes",
        work=work,
        receipt=receipt,
        command=["python scripts/ops/audit.py solve"],
        started=started,
        extra={
            "measured_per_hour": per_hour,
            "estimated_per_day": raw["estimated_per_day"],
            "network": False,
        },
    )
    audit_out = receipt.with_name(receipt.stem + ".audit.json")
    _write_json(audit_out, envelope)
    print(f"solve envelope: {audit_out}")
    print(
        f"{len(jobs)} solves in {elapsed:.2f}s: {per_hour}/h measured; "
        f"~{per_hour * cores:.0f}/h if all {cores} cores were used"
    )
    return 0


def _doctor(args) -> int:
    work = Path(args.work_dir).expanduser()
    record = host_record(work)
    print(json.dumps(record, indent=2, sort_keys=True))
    checks = []
    try:
        import numpy

        checks.append(("numpy", True, numpy.__version__))
    except Exception as error:  # noqa: BLE001
        checks.append(("numpy", False, str(error)))
    try:
        import mycelium

        checks.append(("mycelium", True, mycelium.__version__))
    except Exception as error:  # noqa: BLE001
        checks.append(("mycelium", False, str(error)))
    for name, ok, detail in checks:
        print(f"{name}: {'ok' if ok else 'FAIL'} ({detail})")
    return 0 if all(ok for _, ok, _ in checks) else 1


def _scale(args) -> int:
    if args.queries is not None and args.queries < 1:
        raise SystemExit("--queries must be at least 1")
    if args.max_rss_mb < 0:
        raise SystemExit("--max-rss-mb must not be negative")
    work = Path(args.work_dir).expanduser()
    out_dir = Path(args.out_dir).expanduser() if args.out_dir else work / "receipts"
    db_dir = work / "databases"
    work.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    db_dir.mkdir(parents=True, exist_ok=True)
    out = (
        Path(args.out).expanduser()
        if args.out
        else out_dir / f"scale-{args.profile}.json"
    )
    db = db_dir / f"{args.profile}.db"
    command = _scale_command(args, out, db)
    started = time.perf_counter()
    _run(command, dry_run=args.dry_run)
    if args.dry_run:
        return 0
    envelope = _envelope(
        kind="scale",
        profile=args.profile,
        work=work,
        receipt=out,
        command=command,
        started=started,
        extra={"queries": args.queries, "db": str(db)},
    )
    audit_out = out.with_name(out.stem + ".audit.json")
    _write_json(audit_out, envelope)
    print(f"audit envelope: {audit_out}")
    return 0


def _soak(args) -> int:
    if args.solve_jobs < 0:
        raise SystemExit("--solve-jobs must not be negative")
    if args.segment_seconds < 0:
        raise SystemExit("--segment-seconds must not be negative")
    if args.max_rss_mb < 0:
        raise SystemExit("--max-rss-mb must not be negative")
    work = Path(args.work_dir).expanduser()
    out_dir = Path(args.out_dir).expanduser() if args.out_dir else work / "receipts"
    work.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = (
        Path(args.out).expanduser()
        if args.out
        else out_dir / f"soak-{args.level}.json"
    )
    command, seconds, soak_dir = _soak_command(args, out)
    started = time.perf_counter()
    _run(command, dry_run=args.dry_run)
    if args.dry_run:
        return 0
    envelope = _envelope(
        kind="soak",
        profile=args.level,
        work=work,
        receipt=out,
        command=command,
        started=started,
        extra={
            "target_seconds": seconds,
            "resume": args.resume,
            "segment_seconds": args.segment_seconds,
            "soak_dir": str(soak_dir),
        },
    )
    audit_out = out.with_name(out.stem + ".audit.json")
    _write_json(audit_out, envelope)
    print(f"audit envelope: {audit_out}")
    if args.solve_jobs:
        solve_args = Namespace(
            work_dir=args.work_dir,
            out_dir=args.out_dir,
            jobs=args.solve_jobs,
            lanes=args.lanes,
            submitter="community-audit",
            dry_run=args.dry_run,
        )
        return _solve(solve_args)
    print(
        "tip: add --solve-jobs 5 to contribute data-only lane solves after the "
        "soak; it uses the same fixed corpus and never uploads"
    )
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--work-dir",
        default=str(DEFAULT_WORK),
        help="durable working directory; defaults to ~/.local/share/mycelium/audit",
    )
    parser.add_argument("--out-dir")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="print host metadata and dependency checks")
    doctor.set_defaults(func=_doctor)

    solve = sub.add_parser(
        "solve", help="opt in to data-only lane solves and estimate throughput"
    )
    solve.add_argument("--jobs", type=int, default=5)
    solve.add_argument("--lanes", default="")
    solve.add_argument("--submitter", default="community-audit")
    solve.add_argument("--dry-run", action="store_true")
    solve.set_defaults(func=_solve)

    scale = sub.add_parser("scale", help="run an official scale profile")
    scale.add_argument("--profile", choices=sorted(PROFILES), required=True)
    scale.add_argument("--data-dir", help="SIFT HDF5 file or fvecs directory")
    scale.add_argument("--queries", type=int)
    scale.add_argument("--max-rss-mb", type=float, default=0.0)
    scale.add_argument("--disk", default="unknown")
    scale.add_argument("--out")
    scale.add_argument("--dry-run", action="store_true")
    scale.set_defaults(func=_scale)

    soak = sub.add_parser("soak", help="run a community soak level")
    soak.add_argument("--level", choices=sorted(LEVELS), default="smoke")
    soak.add_argument("--soak-seconds", type=float)
    soak.add_argument("--soak-dir")
    soak.add_argument("--resume", action="store_true")
    soak.add_argument("--segment-seconds", type=float, default=0.0)
    soak.add_argument("--seed", type=int, default=5)
    soak.add_argument("--rss-interval", type=float, default=5.0)
    soak.add_argument("--window-seconds", type=float, default=60.0)
    soak.add_argument("--checkpoint-interval", type=float, default=60.0)
    soak.add_argument("--retain-cycles", type=int)
    soak.add_argument("--max-rss-mb", type=float, default=0.0)
    soak.add_argument("--solve-jobs", type=int, default=0)
    soak.add_argument("--lanes", default="")
    soak.add_argument("--out")
    soak.add_argument("--dry-run", action="store_true")
    soak.set_defaults(func=_soak)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
