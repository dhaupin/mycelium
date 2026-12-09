"""One bounded cross-language probe of the 7+5 E8 lane with batch/delete/tombstone.

Run from the repository root:

    python -m experiments.vant_75_parity

Builds a 128 x 64D 7+5 E8 database, exports a MYCS3 snapshot, has Node read and
search it, then has Node append a batch, tombstone-delete ids, and compact the
result back to disk. Python reads both Node outputs back and compares count,
keys, payloads, top-k, checksum, codec, code_nbytes, and file size. One broken
case (truncation and a checksum flip) must be rejectable by both readers.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from mycelium.db import MyceliumDB
from mycelium.portable import MAGIC, read_manifest
from mycelium.portable_reader import load_portable

ROOT = Path(__file__).resolve().parent.parent
NODE_PROBE = ROOT / "integrations/vant/demo/parity-75.js"
REPORT = ROOT / "labs/reports/vant_75_parity.json"

DIM = 64
COUNT = 128
BASE_BITS = 7
RESIDUAL_BITS = 5
LANE = f"e8.v1.d{DIM}.b8.q{BASE_BITS}.r{RESIDUAL_BITS}"
TOP_K = 5
APPEND_COUNT = 8
DELETE_IDS = ["base-003", "base-017", "node-batch-000", "node-batch-005", "ghost-key"]


def _sha256(payload) -> str:
    if isinstance(payload, (bytes, bytearray)):
        data = bytes(payload)
    else:
        data = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _checksum_ok(path) -> bool:
    raw = Path(path).read_bytes()
    if not raw.startswith(MAGIC):
        return False
    end = len(raw) - 32
    return hashlib.sha256(raw[len(MAGIC) : end]).digest() == raw[end:]


def _top_k(snapshot, queries) -> list[dict]:
    return [
        {
            "query": name,
            "hits": [
                {"id": match.key, "distance": round(match.distance, 4)}
                for match in snapshot.nearest(vector, TOP_K)
            ],
        }
        for name, vector in queries
    ]


def _ids(top):
    return [[hit["id"] for hit in entry["hits"]] for entry in top]


def _max_distance_delta(python_top, node_top) -> float:
    worst = 0.0
    for left, right in zip(python_top, node_top):
        for a, b in zip(left["hits"], right["hits"]):
            worst = max(worst, abs(a["distance"] - b["distance"]))
    return round(worst, 4)


def _node(job_path, portable) -> dict:
    output = subprocess.run(
        ["node", str(NODE_PROBE), str(portable), str(job_path)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(output)


def main() -> None:
    generated_at = datetime.now(timezone.utc).isoformat()
    rng = np.random.default_rng(75)
    vectors = rng.normal(size=(COUNT, DIM))
    keys = [f"base-{index:03d}" for index in range(COUNT)]
    payloads = [
        {"text": f"base vector {index}", "metadata": {"index": index, "lane": "7+5"}}
        for index in range(COUNT)
    ]

    queries = [
        ("self", vectors[0].tolist()),
        ("blend", ((vectors[10] + vectors[11] + vectors[12]) / 3.0).tolist()),
    ]
    appends = [
        {
            "id": f"node-batch-{index:03d}",
            "vector": rng.normal(size=DIM).tolist(),
            "payload": {
                "text": f"node append {index}",
                "metadata": {"index": index, "source": "node"},
            },
        }
        for index in range(APPEND_COUNT)
    ]

    with tempfile.TemporaryDirectory(prefix="mycelium-vant-75-") as temporary:
        work = Path(temporary)
        portable = work / "base.mycs"
        database = MyceliumDB.open(
            work / "base.npz",
            dim=DIM,
            compact=True,
            compact_codec="packed-residual-e8",
            compact_bits=BASE_BITS,
            residual_bits=RESIDUAL_BITS,
            auto_flush=False,
        )
        database.put_many(keys, vectors, payloads)
        export = database.export_portable(portable)
        database.close()

        job = {
            "out_dir": str(work / "node"),
            "top_k": TOP_K,
            "queries": [{"name": name, "vector": vector} for name, vector in queries],
            "appends": appends,
            "deletes": DELETE_IDS,
        }
        job_path = work / "job.json"
        job_path.write_text(json.dumps(job), encoding="utf-8")

        started = time.perf_counter()
        node = _node(job_path, portable)
        node_elapsed_ms = round((time.perf_counter() - started) * 1000, 1)

        manifest = read_manifest(portable)
        base = load_portable(portable)
        python_base_top = _top_k(base, queries)
        python_base = {
            "count": base.count,
            "codec": base.codec.codec_id,
            "code_nbytes": base.code_nbytes,
            "checksum": "sha256" if _checksum_ok(portable) else None,
            "file_bytes": portable.stat().st_size,
            "codes_sha256": _sha256(b"".join(base.codes)),
            "keys_sha256": _sha256(base.keys()),
            "payloads_sha256": _sha256(base.payloads),
            "top_k": python_base_top,
        }
        node_base = {
            "count": node["read"]["count"],
            "codec": node["read"]["codec"],
            "code_nbytes": node["read"]["code_nbytes"],
            "checksum": node["read"]["checksum"],
            "file_bytes": node["read"]["file_bytes"],
            "codes_sha256": node["read"]["codes_sha256"],
            "keys_sha256": _sha256(node["read"]["keys"]),
            "payloads_sha256": _sha256(node["read"]["payloads"]),
            "top_k": node["read"]["top_k"],
        }
        base_match = {
            "count": python_base["count"] == node_base["count"],
            "codec": python_base["codec"] == node_base["codec"],
            "code_nbytes": python_base["code_nbytes"] == node_base["code_nbytes"],
            "checksum": python_base["checksum"] == node_base["checksum"],
            "file_bytes": python_base["file_bytes"] == node_base["file_bytes"],
            "codes_sha256": python_base["codes_sha256"] == node_base["codes_sha256"],
            "keys_sha256": python_base["keys_sha256"] == node_base["keys_sha256"],
            "payloads_sha256": python_base["payloads_sha256"]
            == node_base["payloads_sha256"],
            "top_k_ids": _ids(python_base_top) == _ids(node_base["top_k"]),
            "top_k_max_distance_delta": _max_distance_delta(
                python_base_top, node_base["top_k"]
            ),
        }

        delta_path = Path(job["out_dir"]) / "node-delta.mycs"
        delta = load_portable(delta_path)
        node_delta = node["delta"]
        delta_keys_match = delta.keys() == node_delta["keys"]
        delta_payloads_match = delta.payloads == node_delta["payloads"]
        delta_result = {
            "python_count": delta.count,
            "node_count": node_delta["count"],
            "appended": node_delta["appended"],
            "tombstoned": node_delta["tombstoned"],
            "removed": node_delta["removed"],
            "keys_match": delta_keys_match,
            "payloads_match": delta_payloads_match,
            "codes_match": _sha256(b"".join(delta.codes)) == node_delta["codes_sha256"],
            "deleted_absent": all(
                key not in delta for key in DELETE_IDS if key != "ghost-key"
            ),
            "ghost_absent": "ghost-key" not in delta,
            "delta_records": delta.delta_records,
            "node_delta_records": node_delta["delta_records"],
            "delta_deletes": delta.delta_deletes,
            "node_delta_deletes": node_delta["delta_deletes"],
            "delta_version": delta.delta_version,
            "delta_bytes": delta.delta_bytes,
            "node_delta_bytes": node_delta["delta_bytes"],
            "count_match": delta.count == node_delta["count"],
            "records_match": delta.delta_records == node_delta["delta_records"],
            "deletes_match": delta.delta_deletes == node_delta["delta_deletes"],
        }

        saved_path = Path(job["out_dir"]) / "node-saved.mycs"
        saved = load_portable(saved_path)
        node_saved = node["saved"]
        python_saved_top = _top_k(saved, queries)
        appended_ids = [f"node-batch-{i:03d}" for i in range(APPEND_COUNT)]
        appended_survivors = [key for key in appended_ids if key not in DELETE_IDS]
        missing_appends = [key for key in appended_survivors if key not in saved]
        saved_result = {
            "python_count": saved.count,
            "node_count": node_saved["count"],
            "python_codec": saved.codec.codec_id,
            "node_codec": node_saved["codec"],
            "python_code_nbytes": saved.code_nbytes,
            "node_code_nbytes": node_saved["code_nbytes"],
            "python_checksum": "sha256" if _checksum_ok(saved_path) else None,
            "node_checksum": node_saved["checksum"],
            "python_file_bytes": saved_path.stat().st_size,
            "node_file_bytes": node_saved["file_bytes"],
            "python_codes_sha256": _sha256(b"".join(saved.codes)),
            "node_codes_sha256": node_saved["codes_sha256"],
            "keys_match": saved.keys() == node_saved["keys"],
            "payloads_match": saved.payloads == node_saved["payloads"],
            "top_k_ids": _ids(python_saved_top) == _ids(node_saved["top_k"]),
            "top_k_max_distance_delta": _max_distance_delta(
                python_saved_top, node_saved["top_k"]
            ),
            "deleted_absent": all(
                key not in saved for key in DELETE_IDS if key != "ghost-key"
            ),
            "appended_present": not missing_appends,
            "missing_appends": missing_appends,
        }
        saved_result["count_match"] = saved_result["python_count"] == saved_result["node_count"]
        saved_result["codec_match"] = saved_result["python_codec"] == saved_result["node_codec"]
        saved_result["code_nbytes_match"] = (
            saved_result["python_code_nbytes"] == saved_result["node_code_nbytes"]
        )
        saved_result["checksum_match"] = (
            saved_result["python_checksum"] == saved_result["node_checksum"]
        )
        saved_result["file_bytes_match"] = (
            saved_result["python_file_bytes"] == saved_result["node_file_bytes"]
        )
        saved_result["codes_match"] = (
            saved_result["python_codes_sha256"] == saved_result["node_codes_sha256"]
        )

        broken = node["broken"]
        python_rejects = {}
        for name, target in [
            ("truncated", Path(job["out_dir"]) / "truncated.mycs"),
            ("bitflip", Path(job["out_dir"]) / "bitflip.mycs"),
        ]:
            try:
                read_manifest(target)
                python_rejects[name] = False
            except ValueError:
                python_rejects[name] = True

    checks = {
        "base_count": base_match["count"],
        "base_codec": base_match["codec"],
        "base_code_nbytes": base_match["code_nbytes"],
        "base_checksum": base_match["checksum"],
        "base_file_bytes": base_match["file_bytes"],
        "base_codes_bytes": base_match["codes_sha256"],
        "base_keys": base_match["keys_sha256"],
        "base_payloads": base_match["payloads_sha256"],
        "base_top_k": base_match["top_k_ids"],
        "delta_count": delta_result["count_match"],
        "delta_keys": delta_result["keys_match"],
        "delta_payloads": delta_result["payloads_match"],
        "delta_records": delta_result["records_match"],
        "delta_deletes": delta_result["deletes_match"],
        "delta_tombstones_absent": delta_result["deleted_absent"],
        "saved_count": saved_result["count_match"],
        "saved_codec": saved_result["codec_match"],
        "saved_code_nbytes": saved_result["code_nbytes_match"],
        "saved_checksum": saved_result["checksum_match"],
        "saved_file_bytes": saved_result["file_bytes_match"],
        "saved_codes_bytes": saved_result["codes_match"],
        "saved_keys": saved_result["keys_match"],
        "saved_payloads": saved_result["payloads_match"],
        "saved_top_k": saved_result["top_k_ids"],
        "saved_tombstones_absent": saved_result["deleted_absent"],
        "saved_appends_present": saved_result["appended_present"],
        "broken_truncated_rejected": bool(broken["truncated"]["rejected"]),
        "broken_bitflip_rejected": bool(broken["bitflip"]["rejected"]),
        "broken_python_truncated": python_rejects["truncated"],
        "broken_python_bitflip": python_rejects["bitflip"],
    }
    verdict = "parity" if all(checks.values()) else "drift"

    report = {
        "schema": "mycelium-vant-75-parity@1",
        "generated_at": generated_at,
        "lane": LANE,
        "dim": DIM,
        "base_bits": BASE_BITS,
        "residual_bits": RESIDUAL_BITS,
        "base_count": COUNT,
        "top_k": TOP_K,
        "append_count": APPEND_COUNT,
        "delete_ids": DELETE_IDS,
        "node_elapsed_ms": node_elapsed_ms,
        "base": {
            "python": python_base,
            "node": node_base,
            "match": base_match,
            "manifest_code_nbytes": manifest["code_nbytes"],
        },
        "delta": delta_result,
        "saved": saved_result,
        "broken": broken,
        "checks": checks,
        "verdict": verdict,
    }

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"verdict": verdict, "checks": checks}, indent=2))
    print(f"report: {REPORT.relative_to(ROOT)}")
    if verdict != "parity":
        raise SystemExit(f"cross-language drift: {[k for k, v in checks.items() if not v]}")


if __name__ == "__main__":
    main()
