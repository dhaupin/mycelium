"""Cost model for ``mycelium-scale-run@1`` receipts.

    python -m experiments.cost_model labs/data/t123_1m.json \
      --hourly-rate 0.10 --storage-gb-month 0.02

The model reports CPU cost and storage cost from the supplied hourly rate and
storage rate. It normalizes bytes, memory, build time, and query time to one
million vectors or queries so receipts at different corpus sizes are
comparable.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.scale_contract import ContractError, validate_result

SCHEMA = "mycelium-cost-model@1"
VECTORS = 1_000_000
QUERIES = 1_000_000


def _round(value, digits=4):
    return None if value is None else round(float(value), digits)


def load_receipt(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    validate_result(data)
    return data


def cost_row(
    source: str,
    receipt: dict,
    *,
    hourly_rate: float,
    storage_gb_month: float,
) -> dict:
    validate_result(receipt)
    corpus = receipt["corpus"]
    metrics = receipt["metrics"]
    count = int(corpus["count"])
    index_bytes = int(metrics["index_bytes"])
    rss_mb = float(metrics["rss_mb"])
    build_s = float(metrics["build_s"])
    qps = float(metrics["qps"])

    bytes_per_vector = index_bytes / count
    rss_per_million = rss_mb / (count / VECTORS)
    build_s_per_million = build_s / (count / VECTORS)
    query_s_per_million = QUERIES / qps if qps > 0 else None
    cpu_cost_per_million_queries = (
        query_s_per_million / 3600.0 * hourly_rate
        if query_s_per_million is not None
        else None
    )
    build_cpu_cost_per_million_vectors = (
        build_s_per_million / 3600.0 * hourly_rate
    )
    storage_cost_per_million_vectors_month = (
        index_bytes / 1e9 * (VECTORS / count) * storage_gb_month
    )
    raw_bytes_per_query = metrics.get("bytes_per_query")

    return {
        "source": source,
        "corpus": corpus["name"],
        "dim": int(corpus["dim"]),
        "count": count,
        "index": receipt["index"],
        "lane": receipt["lane"],
        "recall_at_10": float(metrics["recall_at_10"]),
        "p50_ms": float(metrics["p50_ms"]),
        "qps": qps,
        "index_bytes": index_bytes,
        "bytes_per_vector": _round(bytes_per_vector),
        "bytes_per_query": _round(raw_bytes_per_query),
        "rss_mb": rss_mb,
        "rss_per_million_mb": _round(rss_per_million),
        "build_s": build_s,
        "build_s_per_million": _round(build_s_per_million),
        "query_s_per_million": _round(query_s_per_million),
        "cpu_cost_per_million_queries_usd": _round(
            cpu_cost_per_million_queries, 6
        ),
        "build_cpu_cost_per_million_vectors_usd": _round(
            build_cpu_cost_per_million_vectors, 6
        ),
        "storage_cost_per_million_vectors_month_usd": _round(
            storage_cost_per_million_vectors_month, 6
        ),
        "count_basis": count,
    }


def build_cost_model(
    receipts: list[tuple[str, dict]],
    *,
    hourly_rate: float,
    storage_gb_month: float,
) -> dict:
    return {
        "schema": SCHEMA,
        "assumptions": {
            "hourly_rate_usd": hourly_rate,
            "storage_gb_month_usd": storage_gb_month,
            "vectors_per_million": VECTORS,
            "queries_per_million": QUERIES,
            "cost_basis": "cpu_time_only",
            "storage_basis": "index_bytes",
        },
        "rows": [
            cost_row(
                source,
                receipt,
                hourly_rate=hourly_rate,
                storage_gb_month=storage_gb_month,
            )
            for source, receipt in receipts
        ],
    }


def _fmt(value, digits=2):
    if value is None:
        return "-"
    return f"{float(value):.{digits}f}"


def markdown_table(model: dict) -> str:
    lines = [
        "| Source | Corpus | Count | Index | Recall | p50 ms | QPS | "
        "B/vector | B/query | RSS/1M MB | Build s/1M | CPU $/1M queries |",
        "| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | "
        "---: | ---: | ---: |",
    ]
    for row in model["rows"]:
        lines.append(
            "| {source} | {corpus} | {count:,} | {index} | {recall} | {p50} | "
            "{qps} | {bpv} | {bpq} | {rss} | {build} | {cost} |".format(
                source=Path(row["source"]).name,
                corpus=row["corpus"],
                count=row["count"],
                index=row["index"],
                recall=_fmt(row["recall_at_10"], 4),
                p50=_fmt(row["p50_ms"], 2),
                qps=_fmt(row["qps"], 2),
                bpv=_fmt(row["bytes_per_vector"], 2),
                bpq=_fmt(row["bytes_per_query"], 2),
                rss=_fmt(row["rss_per_million_mb"], 1),
                build=_fmt(row["build_s_per_million"], 1),
                cost=_fmt(row["cpu_cost_per_million_queries_usd"], 4),
            )
        )
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", nargs="+", type=Path)
    parser.add_argument("--hourly-rate", type=float, default=0.10)
    parser.add_argument("--storage-gb-month", type=float, default=0.02)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--markdown-out", type=Path)
    args = parser.parse_args(argv)
    try:
        receipts = [(str(path), load_receipt(path)) for path in args.receipts]
        model = build_cost_model(
            receipts,
            hourly_rate=args.hourly_rate,
            storage_gb_month=args.storage_gb_month,
        )
    except (OSError, json.JSONDecodeError, ContractError) as error:
        print(f"cost model: {error}")
        return 1

    table = markdown_table(model)
    print(table, end="")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(model, indent=2) + "\n", encoding="utf-8"
        )
    if args.markdown_out:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(table, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
