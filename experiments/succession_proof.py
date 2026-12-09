"""T54: prove that a corpus survives storage generations and rollback.

The proof is deliberately local and deterministic. It builds one exact
generation, migrates it through D4, E8, and a four-shard E8 generation, exports
portable snapshots, rolls back, mutates the migrated store, and tries to load
truncated and tampered files. Every step records keys, payloads, reconstruction
error, search recall, and bytes.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import numpy as np

from mycelium.db import MyceliumDB
from mycelium.store.succession import (
    Evidence,
    Generation,
    SuccessionPolicy,
    choose_least_volatile,
    corpus_fingerprint,
    export_portable,
    migrate,
    verify_generation,
    verify_portable,
    write_generation,
)

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-succession-proof@1"

EXACT = Generation("exact-flat", compact=False)
D4 = Generation("d4-6", compact=True, codec="packed-d4", base_bits=6)
E8 = Generation("e8-6-5", compact=True, codec="packed-residual-e8", base_bits=6, residual_bits=5)
E8_CHAINED = Generation("e8-6-5-chained", compact=True, codec="packed-residual-e8", base_bits=6, residual_bits=5)
SHARDED = Generation(
    "e8-4-shard", compact=True, codec="packed-residual-e8", base_bits=6, residual_bits=5, shards=4
)


def make_corpus(count: int = 128, dim: int = 64, seed: int = 7):
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    keys = [f"doc-{index:04d}" for index in range(count)]
    payloads = [
        {"id": key, "bucket": index % 7, "text": f"record {index} for succession"}
        for index, key in enumerate(keys)
    ]
    return keys, vectors, payloads, vectors[:8].copy()


def _check(name: str, ok: bool, detail) -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail}


def _rejects(callable_) -> tuple[bool, str]:
    try:
        callable_()
    except Exception as error:  # noqa: BLE001 - any rejection is evidence
        return True, f"{type(error).__name__}: {error}"
    return False, "accepted corrupted input"


def run_succession_proof(
    root,
    count: int = 128,
    dim: int = 64,
    seed: int = 7,
    policy: SuccessionPolicy = SuccessionPolicy(),
) -> dict:
    work = Path(root)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    keys, vectors, payloads, queries = make_corpus(count, dim, seed)
    original = corpus_fingerprint(keys, vectors, payloads)

    exact_path = write_generation(work / "exact.myc", EXACT, keys, vectors, payloads)
    exact_evidence = verify_generation(exact_path, EXACT, keys, vectors, payloads, queries)

    d4_path = migrate(exact_path, EXACT, work / "d4.myc", D4, dim)
    d4_evidence = verify_generation(d4_path, D4, keys, vectors, payloads, queries)

    e8_path = migrate(exact_path, EXACT, work / "e8.myc", E8, dim)
    e8_evidence = verify_generation(e8_path, E8, keys, vectors, payloads, queries)

    chained_path = migrate(d4_path, D4, work / "e8-chained.myc", E8_CHAINED, dim)
    chained_evidence = verify_generation(chained_path, E8_CHAINED, keys, vectors, payloads, queries)

    shard_path = migrate(e8_path, E8, work / "e8-shards", SHARDED, dim)
    shard_evidence = verify_generation(shard_path, SHARDED, keys, vectors, payloads, queries)

    portable_path = work / "e8.mycs"
    portable_meta = export_portable(e8_path, E8, portable_path, dim)
    portable_evidence = verify_portable(
        portable_path, keys, vectors, payloads, queries, generation=E8, label="portable-e8"
    )

    shard_portable_path = work / "e8-shards-portable"
    shard_portable_meta = export_portable(shard_path, SHARDED, shard_portable_path, dim)
    shard_files = sorted(shard_portable_path.glob("shard-*.mycs"))
    shard_magic = all(path.read_bytes().startswith(b"MYCS3\n") for path in shard_files)

    rollback_evidence = verify_generation(exact_path, EXACT, keys, vectors, payloads, queries)
    rollback_exact = (
        rollback_evidence.keys_sha256 == original["keys_sha256"]
        and rollback_evidence.payloads_sha256 == original["payloads_sha256"]
        and rollback_evidence.vectors_sha256 == original["vectors_sha256"]
        and rollback_evidence.vector_mse == 0.0
    )

    dynamic_path = migrate(e8_path, E8, work / "e8-dynamic.myc", E8, dim)
    added_keys = [f"doc-new-{index:04d}" for index in range(16)]
    added_vectors = np.random.default_rng(seed + 1).normal(size=(len(added_keys), dim)).astype(np.float32)
    added_payloads = [{"id": key, "bucket": 99, "text": "post-succession record"} for key in added_keys]
    deleted_keys = set(keys[:8])
    with MyceliumDB.open(dynamic_path, dim=dim) as db:
        db.put_many(added_keys, added_vectors, added_payloads)
        for key in sorted(deleted_keys):
            db.delete(key)
    dynamic_keys = [key for key in keys if key not in deleted_keys] + added_keys
    dynamic_vectors = np.concatenate(
        [vectors[[index for index, key in enumerate(keys) if key not in deleted_keys]], added_vectors]
    )
    dynamic_payloads = [payload for key, payload in zip(keys, payloads) if key not in deleted_keys] + added_payloads
    dynamic_evidence = verify_generation(
        dynamic_path, E8, dynamic_keys, dynamic_vectors, dynamic_payloads, queries
    )

    empty_path = write_generation(
        work / "empty.myc", EXACT, [], np.empty((0, dim), dtype=np.float32), []
    )
    empty_exact = verify_generation(
        empty_path, EXACT, [], np.empty((0, dim), dtype=np.float32), []
    )
    empty_e8_path = migrate(empty_path, EXACT, work / "empty-e8.myc", E8, dim)
    empty_e8 = verify_generation(
        empty_e8_path, E8, [], np.empty((0, dim), dtype=np.float32), []
    )

    truncated = work / "truncated.myc"
    truncated.write_bytes(exact_path.read_bytes()[:-100])
    truncated_ok, truncated_detail = _rejects(
        lambda: MyceliumDB.open(truncated, readonly=True)
    )

    tampered = work / "tampered.mycs"
    body = bytearray(portable_path.read_bytes())
    body[-1] ^= 0x01
    tampered.write_bytes(bytes(body))
    tampered_ok, tampered_detail = _rejects(lambda: MyceliumDB.open_portable(tampered))

    evidence = {item.generation.name: item for item in (d4_evidence, e8_evidence, shard_evidence)}
    selected = choose_least_volatile(EXACT, [D4, E8, SHARDED], evidence, policy)

    checks = [
        _check("exact generation", exact_evidence.vector_mse == 0.0, exact_evidence.as_dict()),
        _check("d4 succession", d4_evidence.vector_mse <= 0.5 and d4_evidence.recall_at_k >= 0.9, d4_evidence.as_dict()),
        _check("e8 succession", e8_evidence.vector_mse <= 0.01 and e8_evidence.recall_at_k >= 0.95, e8_evidence.as_dict()),
        _check("chained d4 -> e8", chained_evidence.vector_mse <= 0.5 and chained_evidence.recall_at_k >= 0.9, chained_evidence.as_dict()),
        _check("sharded succession", shard_evidence.vector_mse <= 0.01 and shard_evidence.recall_at_k >= 0.95, shard_evidence.as_dict()),
        _check("portable succession", portable_evidence.vector_mse <= 0.01 and portable_evidence.recall_at_k >= 0.95, portable_evidence.as_dict()),
        _check("sharded portable", len(shard_files) == SHARDED.shards and shard_magic, shard_portable_meta),
        _check("rollback", rollback_exact, rollback_evidence.as_dict()),
        _check("post-succession mutation", dynamic_evidence.count == len(dynamic_keys), dynamic_evidence.as_dict()),
        _check("empty corpus", empty_exact.count == 0 and empty_e8.count == 0, {"exact": empty_exact.as_dict(), "e8": empty_e8.as_dict()}),
        _check("truncation rejected", truncated_ok, truncated_detail),
        _check("portable tamper rejected", tampered_ok, tampered_detail),
        _check("least-volatile policy", selected is not None, selected.name),
    ]

    report = {
        "schema": SCHEMA,
        "status": "proven" if all(item["ok"] for item in checks) else "failed",
        "dataset": {"count": count, "dim": dim, "seed": seed, **original},
        "generations": [
            exact_evidence.as_dict(),
            d4_evidence.as_dict(),
            e8_evidence.as_dict(),
            chained_evidence.as_dict(),
            shard_evidence.as_dict(),
            portable_evidence.as_dict(),
        ],
        "dynamic": dynamic_evidence.as_dict(),
        "empty": {"exact": empty_exact.as_dict(), "e8": empty_e8.as_dict()},
        "policy": {
            "max_mse": policy.max_mse,
            "min_recall": policy.min_recall,
            "max_changes": policy.max_changes,
            "selected": selected.name,
        },
        "checks": checks,
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT / "labs/data/succession"))
    parser.add_argument("--output", default=str(ROOT / "labs/data/succession_report.json"))
    parser.add_argument("--count", type=int, default=128)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    report = run_succession_proof(args.root, args.count, args.dim, args.seed)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"succession: {report['status']} ({output})")
    for check in report["checks"]:
        print(f"  {'PASS' if check['ok'] else 'FAIL'} {check['name']}")


if __name__ == "__main__":
    main()
