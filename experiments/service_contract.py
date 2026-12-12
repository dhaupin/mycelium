"""Validate ``mycelium-service-slo@1`` query-service receipts.

    python -m experiments.service_contract validate labs/data/s4_service_slo.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCHEMA = "mycelium-service-slo@1"
REQUIRED = (
    "schema",
    "code_version",
    "corpus",
    "server",
    "config",
    "hardware",
    "runtime",
    "levels",
    "failures",
)
LEVEL_FIELDS = (
    "concurrency",
    "requests",
    "errors",
    "error_rate",
    "qps",
    "success_qps",
    "p50_ms",
    "p95_ms",
    "p99_ms",
    "max_ms",
    "recall_at_k",
    "bytes_per_query",
    "status_counts",
    "wall_s",
)


class ContractError(ValueError):
    pass


def _number(value, name, *, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractError(f"{name} must be a number")
    if minimum is not None and value < minimum:
        raise ContractError(f"{name} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ContractError(f"{name} must be <= {maximum}")


def _integer(value, name, *, minimum=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContractError(f"{name} must be an integer")
    if minimum is not None and value < minimum:
        raise ContractError(f"{name} must be >= {minimum}")


def validate_result(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ContractError("result must be an object")
    for field in REQUIRED:
        if field not in data:
            raise ContractError(f"missing {field}")
    if data["schema"] != SCHEMA:
        raise ContractError(f"schema must be {SCHEMA}")
    if not isinstance(data["code_version"], str) or not data["code_version"]:
        raise ContractError("code_version must be a non-empty string")

    corpus = data["corpus"]
    if not isinstance(corpus, dict):
        raise ContractError("corpus must be an object")
    if not isinstance(corpus.get("name"), str) or not corpus["name"]:
        raise ContractError("corpus.name must be a non-empty string")
    _integer(corpus.get("dim"), "corpus.dim", minimum=1)
    _integer(corpus.get("count"), "corpus.count", minimum=1)

    server = data["server"]
    if not isinstance(server, dict):
        raise ContractError("server must be an object")
    for field in ("host", "table", "index"):
        if not isinstance(server.get(field), str) or not server[field]:
            raise ContractError(f"server.{field} must be a non-empty string")
    if not isinstance(server.get("readonly"), bool):
        raise ContractError("server.readonly must be a boolean")
    _integer(server.get("max_concurrent"), "server.max_concurrent", minimum=1)
    if "workers" in server:
        _integer(server["workers"], "server.workers", minimum=1)
    if "mode" in server and (
        not isinstance(server["mode"], str) or not server["mode"]
    ):
        raise ContractError("server.mode must be a non-empty string")

    config = data["config"]
    if not isinstance(config, dict):
        raise ContractError("config must be an object")
    _integer(config.get("k"), "config.k", minimum=1)
    _integer(config.get("queries"), "config.queries", minimum=1)
    _integer(config.get("warmup"), "config.warmup", minimum=0)
    concurrency = config.get("concurrency")
    if not isinstance(concurrency, list) or not concurrency:
        raise ContractError("config.concurrency must be a non-empty array")
    for index, value in enumerate(concurrency):
        _integer(value, f"config.concurrency[{index}]", minimum=1)
    if len(set(concurrency)) != len(concurrency):
        raise ContractError("config.concurrency must not contain duplicates")

    hardware = data["hardware"]
    if not isinstance(hardware, dict):
        raise ContractError("hardware must be an object")
    if not isinstance(hardware.get("cpu"), str) or not hardware["cpu"]:
        raise ContractError("hardware.cpu must be a non-empty string")
    _integer(hardware.get("cores"), "hardware.cores", minimum=1)
    _number(hardware.get("ram_gb"), "hardware.ram_gb", minimum=0.1)

    runtime = data["runtime"]
    if not isinstance(runtime, dict) or not isinstance(runtime.get("python"), str):
        raise ContractError("runtime.python must be a string")

    levels = data["levels"]
    if not isinstance(levels, list) or not levels:
        raise ContractError("levels must be a non-empty array")
    seen = set()
    for index, level in enumerate(levels):
        prefix = f"levels[{index}]"
        if not isinstance(level, dict):
            raise ContractError(f"{prefix} must be an object")
        for field in LEVEL_FIELDS:
            if field not in level:
                raise ContractError(f"{prefix} missing {field}")
        _integer(level["concurrency"], f"{prefix}.concurrency", minimum=1)
        if level["concurrency"] in seen:
            raise ContractError(f"{prefix}.concurrency is duplicated")
        seen.add(level["concurrency"])
        _integer(level["requests"], f"{prefix}.requests", minimum=1)
        _integer(level["errors"], f"{prefix}.errors", minimum=0)
        if level["errors"] > level["requests"]:
            raise ContractError(f"{prefix}.errors must be <= requests")
        _number(level["error_rate"], f"{prefix}.error_rate", minimum=0, maximum=1)
        for field in (
            "qps",
            "success_qps",
            "p50_ms",
            "p95_ms",
            "p99_ms",
            "max_ms",
            "bytes_per_query",
            "wall_s",
        ):
            _number(level[field], f"{prefix}.{field}", minimum=0)
        _number(
            level["recall_at_k"],
            f"{prefix}.recall_at_k",
            minimum=0,
            maximum=1,
        )
        if not (
            level["p50_ms"] <= level["p95_ms"] <= level["p99_ms"] <= level["max_ms"]
        ):
            raise ContractError(
                f"{prefix} latency percentiles must be p50 <= p95 <= p99 <= max"
            )
        status_counts = level["status_counts"]
        if not isinstance(status_counts, dict):
            raise ContractError(f"{prefix}.status_counts must be an object")
        total = 0
        for status, count in status_counts.items():
            if not isinstance(status, str) or not status:
                raise ContractError(f"{prefix}.status_counts keys must be strings")
            _integer(count, f"{prefix}.status_counts[{status}]", minimum=0)
            total += count
        if total != level["requests"]:
            raise ContractError(f"{prefix}.status_counts must sum to requests")
    if seen != set(concurrency):
        raise ContractError("levels must cover config.concurrency")

    failures = data["failures"]
    if not isinstance(failures, list):
        raise ContractError("failures must be a list")
    for index, failure in enumerate(failures):
        if not isinstance(failure, dict):
            raise ContractError(f"failures[{index}] must be an object")
        for field in ("stage", "code", "error"):
            if not isinstance(failure.get(field), str):
                raise ContractError(
                    f"failures[{index}].{field} must be a string"
                )
    notes = data.get("notes")
    if notes is not None and (
        not isinstance(notes, list)
        or not all(isinstance(note, str) for note in notes)
    ):
        raise ContractError("notes must be an array of strings")
    return data


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    validate = sub.add_parser("validate")
    validate.add_argument("path")
    args = parser.parse_args(argv)
    try:
        data = json.loads(Path(args.path).read_text(encoding="utf-8"))
        validate_result(data)
    except (OSError, json.JSONDecodeError, ContractError) as error:
        print(f"service contract: {error}", file=sys.stderr)
        return 1
    print(f"{SCHEMA}: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
