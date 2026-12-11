"""Packed-e8 Node write parity: Python exports, Node mutates, Python re-reads.

Run from the repository root:

    python -m experiments.packed_e8_node_write

The output directory (``labs/data/packed_e8_node`` by default) holds one
Python-exported ``packed-e8`` ``MYCS3`` snapshot per (dim, bits) case plus a
``fixture.json`` reference: ordered keys, payloads, code bytes, decoded float32
bytes, and the expected state after a Node put/delete mutation.

``tests/packed_e8_write.test.mjs`` reads those files and checks that Node can
load, mutate, and save packed-e8 snapshots with Python-identical codes.

The receipt (``labs/data/packed_e8_node_write_receipt.json``) is the reverse
direction: the Node CLI mutates a copy, and Python loads the result and compares
count, keys, payloads, codec, ``code_nbytes``, code bytes, and decoded vectors.

Do not hand-edit the output. Regenerate and commit it together.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from mycelium import MyceliumKV
from mycelium.portable import export_snapshot
from mycelium.portable_reader import load_portable

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-packed-e8-node-fixture@1"
RECEIPT_SCHEMA = "mycelium-packed-e8-node-write-receipt@1"
DEFAULT_OUTPUT = ROOT / "labs/data/packed_e8_node"
DEFAULT_RECEIPT = ROOT / "labs/data/packed_e8_node_write_receipt.json"
NODE_CLI = ROOT / "integrations/vant/bin/mycelium-db.js"

CASES = ((24, 6), (24, 7), (64, 6), (64, 7), (72, 6), (72, 7))
COUNT = 8
SEED = 20261213


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_json(value) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha256_bytes(data)


def _codes_sha256(codes) -> str:
    return _sha256_bytes(b"".join(bytes(code) for code in codes))


def _decoded_hex(codec, codes) -> str:
    """Decoded bytes in Node's store order: float64 math rounded to float32."""
    decoded = np.asarray(codec.decode_batch(list(codes)), dtype="<f4")
    return decoded.tobytes().hex()


def _case_name(dim: int, bits: int) -> str:
    return f"d{dim}_q{bits}"


def _corpus(dim: int, bits: int, index: int):
    rng = np.random.default_rng(SEED + index)
    vectors = rng.normal(0, 1, (COUNT, dim)).astype(np.float32)
    keys = [f"e8-{dim}-q{bits}-{row}" for row in range(COUNT)]
    payloads = [
        {"id": key, "bucket": row % 3, "text": f"packed-e8 record {row} at {dim}D"}
        for row, key in enumerate(keys)
    ]
    return vectors, keys, payloads


def _mutation(dim: int, bits: int, index: int, keys: list[str]):
    rng = np.random.default_rng(SEED + 1000 + index)
    return {
        "delete": keys[-2],
        "put": {
            "key": f"new-{dim}-q{bits}",
            "vector": [float(value) for value in rng.normal(0, 1, dim).astype(np.float32)],
            "payload": {"id": f"new-{dim}-q{bits}", "bucket": 9, "text": "node put"},
        },
    }


def _delta(dim: int, bits: int, index: int, keys: list[str]):
    rng = np.random.default_rng(SEED + 2000 + index)
    return {
        "delete": keys[-3],
        "append": {
            "key": f"delta-{dim}-q{bits}",
            "vector": [float(value) for value in rng.normal(0, 1, dim).astype(np.float32)],
            "payload": {"id": f"delta-{dim}-q{bits}", "bucket": 5, "text": "node delta"},
        },
    }


def _export_case(directory: Path, dim: int, bits: int, index: int) -> dict:
    vectors, keys, payloads = _corpus(dim, bits, index)
    store = MyceliumKV(
        dim,
        compact=True,
        compact_codec="packed-e8",
        compact_bits=bits,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put_many(keys, vectors.astype(float), payloads)
    with tempfile.TemporaryDirectory(prefix="mycelium-packed-e8-node-") as temporary:
        snapshot_path = Path(temporary) / "base.npz"
        store.save(snapshot_path)
        portable_path = directory / f"{_case_name(dim, bits)}.mycs"
        export_snapshot(snapshot_path, portable_path, fsync=False)

    snapshot = load_portable(portable_path, apply_delta=False)
    if snapshot.codec.codec_id != "packed-e8":
        raise RuntimeError(f"expected packed-e8, got {snapshot.codec.codec_id}")

    mutation = _mutation(dim, bits, index, keys)
    deleted = mutation["delete"]
    kept_codes = [
        code for key, code in zip(keys, snapshot.codes) if key != deleted
    ]
    kept_payloads = [
        payload for key, payload in zip(keys, snapshot.payloads) if key != deleted
    ]
    put_code = snapshot.codec.encode(np.asarray(mutation["put"]["vector"], dtype=float))
    after_codes = [*kept_codes, put_code]
    after_keys = [key for key in keys if key != deleted] + [mutation["put"]["key"]]
    after_payloads = [*kept_payloads, mutation["put"]["payload"]]

    delta = _delta(dim, bits, index, keys)
    delta_append_code = snapshot.codec.encode(
        np.asarray(delta["append"]["vector"], dtype=float)
    )
    delta_keys = [key for key in keys if key != delta["delete"]] + [delta["append"]["key"]]
    delta_codes = [
        code for key, code in zip(keys, snapshot.codes) if key != delta["delete"]
    ] + [delta_append_code]
    delta_payloads = [
        payload for key, payload in zip(keys, snapshot.payloads) if key != delta["delete"]
    ] + [delta["append"]["payload"]]

    return {
        "name": _case_name(dim, bits),
        "file": portable_path.name,
        "dim": dim,
        "bits": bits,
        "count": snapshot.count,
        "code_nbytes": snapshot.code_nbytes,
        "n_blocks": int(snapshot.manifest["n_blocks"]),
        "keys": snapshot.keys(),
        "payloads": snapshot.payloads,
        "keys_sha256": _sha256_json(snapshot.keys()),
        "payloads_sha256": _sha256_json(snapshot.payloads),
        "codes_sha256": _codes_sha256(snapshot.codes),
        "decoded_hex": _decoded_hex(snapshot.codec, snapshot.codes),
        "mutation": mutation,
        "after": {
            "keys": after_keys,
            "payloads": after_payloads,
            "count": len(after_keys),
            "codes_sha256": _codes_sha256(after_codes),
            "decoded_hex": _decoded_hex(snapshot.codec, after_codes),
        },
        "delta": {
            "delete": delta["delete"],
            "append": delta["append"],
            "keys": delta_keys,
            "payloads": delta_payloads,
            "count": len(delta_keys),
            "codes_sha256": _codes_sha256(delta_codes),
            "decoded_hex": _decoded_hex(snapshot.codec, delta_codes),
        },
    }


def build_fixture(output: Path) -> dict:
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    cases = [
        _export_case(output, dim, bits, index)
        for index, (dim, bits) in enumerate(CASES)
    ]
    fixture = {
        "schema": SCHEMA,
        "generator": "python -m experiments.packed_e8_node_write",
        "cases": cases,
    }
    (output / "fixture.json").write_text(
        json.dumps(fixture, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return fixture


def _node(*args: str) -> dict:
    proc = subprocess.run(
        ["node", str(NODE_CLI), *args, "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"node failed: {args}\n{proc.stdout}\n{proc.stderr}")
    return json.loads(proc.stdout)


def _compare(name: str, snapshot, case: dict, stage: str, expected: dict) -> dict:
    actual_codes = _codes_sha256(snapshot.codes)
    actual_decoded = _decoded_hex(snapshot.codec, snapshot.codes)
    checks = {
        "count": snapshot.count == expected["count"],
        "keys": snapshot.keys() == expected["keys"],
        "payloads": snapshot.payloads == expected["payloads"],
        "codec": snapshot.codec.codec_id == "packed-e8",
        "code_nbytes": snapshot.code_nbytes == case["code_nbytes"],
        "codes": actual_codes == expected["codes_sha256"],
        "decoded": actual_decoded == expected["decoded_hex"],
    }
    return {
        "case": name,
        "stage": stage,
        "checks": checks,
        "count": snapshot.count,
        "codec": snapshot.codec.codec_id,
        "code_nbytes": snapshot.code_nbytes,
        "codes_sha256": actual_codes,
        "decoded_sha256": _sha256_bytes(bytes.fromhex(actual_decoded)),
    }


def build_receipt(fixture_dir: Path, output: Path) -> dict:
    fixture = json.loads((fixture_dir / "fixture.json").read_text(encoding="utf-8"))
    node_dir = fixture_dir / "node"
    if node_dir.exists():
        shutil.rmtree(node_dir)
    node_dir.mkdir()
    results = []
    with tempfile.TemporaryDirectory(prefix="mycelium-packed-e8-write-") as temporary:
        work = Path(temporary)
        for case in fixture["cases"]:
            target = work / case["file"]
            shutil.copyfile(fixture_dir / case["file"], target)

            _node("delete", str(target), "--key", case["mutation"]["delete"])
            put = case["mutation"]["put"]
            _node(
                "put",
                str(target),
                "--key",
                put["key"],
                "--vector",
                json.dumps(put["vector"]),
                "--payload",
                json.dumps(put["payload"]),
            )
            inspected = _node("inspect", str(target))
            mutated = load_portable(target)
            record = _compare(case["name"], mutated, case, "put-delete", case["after"])
            record["node_inspect"] = {
                "count": inspected["count"],
                "codec": inspected["codec"],
                "checksum": inspected["checksum"],
                "code_nbytes": inspected["code_nbytes"],
                "bits": inspected.get("bits"),
            }
            record["checks"]["node_inspect"] = (
                inspected["count"] == case["after"]["count"]
                and inspected["codec"] == "packed-e8"
                and inspected["checksum"] == "sha256"
                and inspected["code_nbytes"] == case["code_nbytes"]
                and inspected.get("bits") == case["bits"]
            )
            if all(record["checks"].values()):
                shutil.copyfile(target, node_dir / case["file"])
            results.append(record)

    checks = {
        f"{record['case']}.{name}": value
        for record in results
        for name, value in record["checks"].items()
    }
    receipt = {
        "schema": RECEIPT_SCHEMA,
        "generator": "python -m experiments.packed_e8_node_write",
        "dimensions": [dim for dim, _ in CASES],
        "bits": sorted({bits for _, bits in CASES}),
        "cases": results,
        "checks": checks,
        "passed": all(checks.values()),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--receipt", default=str(DEFAULT_RECEIPT))
    args = parser.parse_args()
    output = Path(args.output)
    fixture = build_fixture(output)
    receipt = build_receipt(output, Path(args.receipt))
    print(
        f"packed-e8 node fixture: {len(fixture['cases'])} cases ({output}); "
        f"receipt passed={receipt['passed']}"
    )


if __name__ == "__main__":
    main()
