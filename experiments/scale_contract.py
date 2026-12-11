"""Validate Mycelium scale-run results against the S0 contract.

    python3 experiments/scale_contract.py manifest
    python3 experiments/scale_contract.py validate labs/data/scale-run.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-scale-run@1"
MANIFEST_SCHEMA = "mycelium-corpus-manifest@1"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
REQUIRED = (
    "schema",
    "code_version",
    "corpus",
    "lane",
    "index",
    "hardware",
    "runtime",
    "metrics",
    "config",
    "failures",
)
METRICS = (
    "recall_at_10",
    "qps",
    "p50_ms",
    "p95_ms",
    "p99_ms",
    "rss_mb",
    "build_s",
    "index_bytes",
    "bytes_per_query",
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
    for field in ("name", "dim", "count"):
        if field not in corpus:
            raise ContractError(f"corpus missing {field}")
    if not isinstance(corpus["name"], str) or not corpus["name"]:
        raise ContractError("corpus.name must be a non-empty string")
    for field in ("dim", "count"):
        if isinstance(corpus[field], bool) or not isinstance(corpus[field], int):
            raise ContractError(f"corpus.{field} must be an integer")
        if corpus[field] < 1:
            raise ContractError(f"corpus.{field} must be >= 1")
    if corpus.get("sha256") is not None and not HEX64.fullmatch(
        str(corpus["sha256"])
    ):
        raise ContractError("corpus.sha256 must be 64 lowercase hex or null")
    if not corpus.get("synthetic") and corpus.get("sha256") is None:
        raise ContractError("a non-synthetic corpus needs sha256")
    for field in ("lane", "index"):
        if not isinstance(data[field], str) or not data[field]:
            raise ContractError(f"{field} must be a non-empty string")
    hardware = data["hardware"]
    if not isinstance(hardware, dict):
        raise ContractError("hardware must be an object")
    for field in ("cpu", "cores", "ram_gb"):
        if field not in hardware:
            raise ContractError(f"hardware missing {field}")
    if not isinstance(hardware["cpu"], str) or not hardware["cpu"]:
        raise ContractError("hardware.cpu must be a non-empty string")
    if isinstance(hardware["cores"], bool) or not isinstance(hardware["cores"], int):
        raise ContractError("hardware.cores must be an integer")
    if hardware["cores"] < 1:
        raise ContractError("hardware.cores must be >= 1")
    _number(hardware["ram_gb"], "hardware.ram_gb", minimum=0.1)
    runtime = data["runtime"]
    if not isinstance(runtime, dict) or not isinstance(runtime.get("python"), str):
        raise ContractError("runtime.python must be a string")
    metrics = data["metrics"]
    if not isinstance(metrics, dict):
        raise ContractError("metrics must be an object")
    for field in METRICS:
        if field not in metrics:
            raise ContractError(f"metrics missing {field}")
    _number(metrics["recall_at_10"], "metrics.recall_at_10", minimum=0, maximum=1)
    if metrics.get("recall_at_100") is not None:
        _number(
            metrics["recall_at_100"],
            "metrics.recall_at_100",
            minimum=0,
            maximum=1,
        )
    for field in ("qps", "p50_ms", "p95_ms", "p99_ms", "rss_mb", "build_s"):
        _number(metrics[field], f"metrics.{field}", minimum=0)
    if not metrics["p50_ms"] <= metrics["p95_ms"] <= metrics["p99_ms"]:
        raise ContractError("latency percentiles must be p50 <= p95 <= p99")
    if metrics.get("max_ms") is not None:
        _number(metrics["max_ms"], "metrics.max_ms", minimum=0)
        if metrics["max_ms"] < metrics["p99_ms"]:
            raise ContractError("metrics.max_ms must be >= p99_ms")
    if isinstance(metrics["index_bytes"], bool) or not isinstance(
        metrics["index_bytes"], int
    ):
        raise ContractError("metrics.index_bytes must be an integer")
    if metrics["index_bytes"] < 0:
        raise ContractError("metrics.index_bytes must be >= 0")
    if metrics.get("bytes_per_query") is not None:
        _number(metrics["bytes_per_query"], "metrics.bytes_per_query", minimum=0)
    if not isinstance(data["config"], dict):
        raise ContractError("config must be an object")
    if not isinstance(data["failures"], list):
        raise ContractError("failures must be a list")
    for index, failure in enumerate(data["failures"]):
        if not isinstance(failure, dict):
            raise ContractError(f"failures[{index}] must be an object")
        for field in ("stage", "code", "error"):
            if not isinstance(failure.get(field), str):
                raise ContractError(f"failures[{index}].{field} must be a string")
    return data


def load_manifest(path=None) -> dict:
    path = Path(path or ROOT / "experiments" / "corpora.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != MANIFEST_SCHEMA:
        raise ContractError(f"manifest schema must be {MANIFEST_SCHEMA}")
    corpora = data.get("corpora")
    if not isinstance(corpora, list) or not corpora:
        raise ContractError("manifest needs a non-empty corpora list")
    names = set()
    for entry in corpora:
        for field in ("name", "dim", "count", "source", "license"):
            if field not in entry:
                raise ContractError(f"corpus entry missing {field}")
        if entry["name"] in names:
            raise ContractError(f"duplicate corpus {entry['name']}")
        names.add(entry["name"])
        if not isinstance(entry["dim"], int) or entry["dim"] < 1:
            raise ContractError(f"{entry['name']}.dim must be >= 1")
        if not isinstance(entry["count"], int) or entry["count"] < 1:
            raise ContractError(f"{entry['name']}.count must be >= 1")
        if entry.get("sha256") is not None and not HEX64.fullmatch(
            str(entry["sha256"])
        ):
            raise ContractError(f"{entry['name']}.sha256 must be 64 hex or null")
        if entry.get("status") not in {"not-fetched", "generated", "ready"}:
            raise ContractError(f"{entry['name']}.status is unknown")
    return data


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("manifest")
    validate = sub.add_parser("validate")
    validate.add_argument("path")
    args = parser.parse_args(argv)
    try:
        if args.command == "manifest":
            data = load_manifest()
            print(
                f"{MANIFEST_SCHEMA}: {len(data['corpora'])} corpora"
            )
            return 0
        data = json.loads(Path(args.path).read_text(encoding="utf-8"))
        validate_result(data)
    except (OSError, json.JSONDecodeError, ContractError) as error:
        print(f"scale contract: {error}", file=sys.stderr)
        return 1
    print(f"{SCHEMA}: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
