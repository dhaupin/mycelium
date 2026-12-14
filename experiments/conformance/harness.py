"""Run the Phase 0 conformance harness and build the evidence report.

    python -m experiments.conformance            # live run, writes labs/reports/
    python -m experiments.conformance --json     # live run, print the report

The harness compares Python, the Node snapshot codec, and the browser lane codec
on the committed golden corpus, then proves each format region is sensitive to a
one-byte change.
"""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

import numpy as np

from mycelium.portable import read_snapshot
from mycelium.store.delta import read_delta
from mycelium.store.sharding import ShardedDB

from . import corpus as corpus_module
from . import spec

ROOT = corpus_module.ROOT
NODE_PROBE = ROOT / "experiments/conformance/node_probe.js"
BROWSER_PROBE = ROOT / "experiments/conformance/browser_probe.mjs"
REPORT_JSON = ROOT / "labs/reports/conformance_phase0.json"
REPORT_MD = ROOT / "labs/reports/conformance_phase0.md"
MUTATION_LANE = "e8_7_5"
TOP_K = 3


class ConformanceError(AssertionError):
    """Raised when a runtime disagrees with the golden corpus."""


def node_available() -> bool:
    return shutil.which("node") is not None


def _sha256_file(path: Path) -> str:
    return spec.sha256_hex(path.read_bytes())


def _write_mutations(corpus: dict, work: Path) -> dict:
    snapshot_dir = work / "mutations/snapshot"
    delta_dir = work / "mutations/delta"
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    delta_dir.mkdir(parents=True, exist_ok=True)
    raw = corpus_module.snapshot_path(corpus, MUTATION_LANE).read_bytes()
    snapshot = {}
    for name, data in spec.snapshot_mutations(raw).items():
        path = snapshot_dir / f"{name}.mycs"
        path.write_bytes(data)
        snapshot[name] = path
    delta_raw = (corpus_module.GOLDEN_DIR / corpus["delta"]["file"]).read_bytes()
    delta = {}
    for name, data in spec.delta_mutations(delta_raw).items():
        path = delta_dir / f"{name}.mycd"
        path.write_bytes(data)
        delta[name] = path
    return {"snapshot": snapshot, "delta": delta}


def _python_mutation_results(corpus: dict, mutations: dict) -> dict:
    meta = corpus["lanes"][MUTATION_LANE]
    snapshot = {}
    for name, path in mutations["snapshot"].items():
        try:
            manifest, codes, _ = read_snapshot(path)
            codec = corpus_module.codec_from_manifest(manifest)
            per_code = [
                codes[index * codec.nbytes : (index + 1) * codec.nbytes]
                for index in range(manifest["count"])
            ]
            decoded = [codec.decode(code) for code in per_code]
            snapshot[name] = {
                "rejected": False,
                "codes_sha256": corpus_module.codes_sha256(per_code),
                "decoded_sha256": corpus_module.decoded_sha256(decoded),
                "manifest_sha256": spec.sha256_hex(
                    spec.manifest_bytes(path.read_bytes())
                ),
            }
        except (ValueError, OSError, KeyError, struct.error, zlib.error) as error:
            snapshot[name] = {"rejected": True, "error": str(error)}
    delta = {}
    for name, path in mutations["delta"].items():
        try:
            journal = read_delta(path)
            delta[name] = {
                "rejected": False,
                "version": journal.version,
                "records": len(journal.records),
            }
        except (ValueError, OSError, struct.error, zlib.error) as error:
            delta[name] = {"rejected": True, "error": str(error)}
    return {"snapshot": snapshot, "delta": delta}


def _build_shards(corpus: dict, work: Path) -> dict:
    root = work / "shards"
    database = ShardedDB(root / "db", dim=corpus["dim"], shards=2, compact=True)
    database.put_many(corpus["keys"], np.asarray(corpus["vectors"]), corpus["payloads"])
    export = database.export_portable(root / "portable", fsync=False)
    python_top = [
        [match.key for match in database.search(query, k=TOP_K)]
        for query in corpus["queries"]
    ]
    python_keys = sorted(database.keys())
    shard_of = {key: database.spec.shard_for(key) for key in corpus["keys"]}
    database.close()
    loaded = ShardedDB.load_portable(root / "portable")
    try:
        loaded_keys = sorted(loaded.keys())
    finally:
        loaded.close()

    portable = root / "portable"
    manifest_mutation = root / "manifest-mutation"
    missing_shard = root / "missing-shard"
    shutil.copytree(portable, manifest_mutation)
    manifest_path = manifest_mutation / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    digest = manifest["shards"][0]["sha256"]
    manifest["shards"][0]["sha256"] = ("0" if digest[0] != "0" else "1") + digest[1:]
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    shutil.copytree(portable, missing_shard)
    (missing_shard / manifest["shards"][0]["file"]).unlink()

    for name, directory in (
        ("manifest_mutation", manifest_mutation),
        ("missing_shard", missing_shard),
    ):
        try:
            probe = ShardedDB.load_portable(directory)
            probe.close()
            export[name] = {"rejected": False}
        except (ValueError, OSError) as error:
            export[name] = {"rejected": True, "error": str(error)}
    export["python_top_k"] = python_top
    export["shard_of"] = shard_of
    export["python_keys"] = python_keys
    export["loaded_keys"] = loaded_keys
    export["manifest_mutation_dir"] = str(manifest_mutation)
    export["missing_shard_dir"] = str(missing_shard)
    return export


def _float32_list(value) -> list[float]:
    return np.asarray(np.asarray(value, dtype=np.float64), dtype=np.float32).astype(
        np.float64
    ).tolist()


# Manifest fields a producer may add without breaking the frozen golden: they
# are OPTIONAL, a reader that does not know them ignores them, and none of them
# changes how a code is decoded. Anything else is drift and must fail.
OPTIONAL_MANIFEST_KEYS = {
    "lane",
    "space",
    "saturation",
    "reconstruction",
    "fit_generation",
    "fit_sha256",
    "fit_basis",
}


def _manifests_agree(manifest: dict, golden: dict) -> bool:
    """Compare manifests, allowing float32 precision and optional receipts.

    Every golden field must be present and equal. A producer may add a field
    that is on ``OPTIONAL_MANIFEST_KEYS``; any other addition, and any missing
    golden field, is drift.
    """
    extra = set(manifest) - set(golden)
    if extra - OPTIONAL_MANIFEST_KEYS or set(golden) - set(manifest):
        return False
    for key, expected in golden.items():
        value = manifest[key]
        if key in {"base_center", "base_scale", "center", "scale"}:
            if _float32_list(value) != _float32_list(expected):
                return False
        elif value != expected:
            return False
    return True


def _product_writer(corpus: dict, work: Path) -> dict:
    """Export the corpus through the product writer and compare it to golden.

    The ``.myc`` round-trip stores the fitted center/scale as float32, so the
    exported manifest carries float32 precision. Everything else, including the
    packed codes, must match the canonical golden bytes exactly.
    """
    from mycelium.portable import export_snapshot
    from mycelium.store.kv import MyceliumKV

    directory = work / "product"
    directory.mkdir(parents=True, exist_ok=True)
    store_path = directory / "store.myc"
    output = directory / "product.mycs"
    store = MyceliumKV(
        corpus["dim"],
        compact=True,
        compact_codec="packed-residual-e8",
        compact_bits=7,
        residual_bits=5,
        path=store_path,
        log=False,
        fsync=False,
    )
    store.put_many(corpus["keys"], np.asarray(corpus["vectors"]), corpus["payloads"])
    store.flush()
    export_snapshot(store_path, output, fsync=False)

    raw = output.read_bytes()
    parts = spec.split_snapshot(raw)
    manifest = json.loads(parts["manifest_bytes"])
    golden_parts = spec.split_snapshot(
        corpus_module.snapshot_path(corpus, "e8_7_5").read_bytes()
    )
    golden_manifest = json.loads(golden_parts["manifest_bytes"])
    manifest.pop("created", None)
    golden_manifest.pop("created", None)
    codec = corpus_module.codec_from_manifest(json.loads(parts["manifest_bytes"]))
    per_code = [
        parts["codes"][index * codec.nbytes : (index + 1) * codec.nbytes]
        for index in range(json.loads(parts["manifest_bytes"])["count"])
    ]
    return {
        "path": str(output),
        "codes_sha256": corpus_module.codes_sha256(per_code),
        "codes_match_golden": parts["codes"] == golden_parts["codes"],
        "manifest_matches_golden_within_float32": _manifests_agree(
            manifest, golden_manifest
        ),
        "builder_reproduces_product_file": spec.build_snapshot(
            parts["manifest_zlib"], parts["codes"]
        )
        == raw,
    }


def _run_node(job: dict) -> dict:
    job_path = Path(job["work_dir"]) / "node-job.json"
    job_path.write_text(json.dumps(job), encoding="utf-8")
    result = subprocess.run(
        ["node", str(NODE_PROBE), str(job_path)],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise ConformanceError(f"node probe failed:\n{result.stderr}")
    return json.loads(result.stdout)


def _run_browser(corpus_path: Path, k: int) -> dict:
    result = subprocess.run(
        ["node", str(BROWSER_PROBE), str(corpus_path), str(k)],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise ConformanceError(f"browser probe failed:\n{result.stderr}")
    return json.loads(result.stdout)


def _record(checks: dict, failures: list[str], name: str, ok: bool, detail: str = "") -> None:
    checks[name] = bool(ok)
    if not ok:
        failures.append(f"{name}: {detail}" if detail else name)


def compare(
    corpus: dict,
    python: dict,
    node: dict,
    browser: dict,
    mutations: dict,
    shards: dict,
    drift: dict,
    product: dict,
) -> tuple[dict, list[str]]:
    checks: dict[str, bool] = {}
    failures: list[str] = []

    for name, meta in corpus["lanes"].items():
        py = python["lanes"][name]
        nd = node["lanes"][name]
        br = browser["lanes"][name]
        for runtime, receipt in (("python", py), ("node", nd), ("browser", br)):
            _record(
                checks,
                failures,
                f"{name}.{runtime}.codes",
                receipt["codes_sha256"] == meta["codes_sha256"],
                f"{receipt['codes_sha256']} != {meta['codes_sha256']}",
            )
            _record(
                checks,
                failures,
                f"{name}.{runtime}.decoded",
                receipt["decoded_sha256"] == meta["decoded_sha256"],
                f"{receipt['decoded_sha256']} != {meta['decoded_sha256']}",
            )
            _record(
                checks,
                failures,
                f"{name}.{runtime}.codec",
                receipt["codec"] == meta["codec"],
                f"{receipt['codec']} != {meta['codec']}",
            )
            _record(
                checks,
                failures,
                f"{name}.{runtime}.code_nbytes",
                receipt["code_nbytes"] == meta["code_nbytes"],
                f"{receipt['code_nbytes']} != {meta['code_nbytes']}",
            )
            _record(
                checks,
                failures,
                f"{name}.{runtime}.count",
                receipt["count"] == corpus["count"],
                f"{receipt['count']} != {corpus['count']}",
            )
            _record(
                checks,
                failures,
                f"{name}.{runtime}.lane_id",
                receipt["lane_id"] == meta["lane_id"],
                f"{receipt['lane_id']} != {meta['lane_id']}",
            )
            _record(
                checks,
                failures,
                f"{name}.{runtime}.top_k",
                receipt["top_k"] == py["top_k"],
                f"{receipt['top_k']} != {py['top_k']}",
            )
        _record(
            checks,
            failures,
            f"{name}.python.keys",
            py["keys"] == corpus["keys"],
            "python keys differ from corpus",
        )
        _record(
            checks,
            failures,
            f"{name}.python.payloads",
            py["payloads"] == corpus["payloads"],
            "python payloads differ from corpus",
        )
        _record(
            checks,
            failures,
            f"{name}.node.keys",
            nd["keys"] == corpus["keys"],
            "node keys differ from corpus",
        )
        _record(
            checks,
            failures,
            f"{name}.node.payloads",
            nd["payloads"] == corpus["payloads"],
            "node payloads differ from corpus",
        )
        _record(
            checks,
            failures,
            f"{name}.python.reencode",
            py["reencode_matches_golden"],
            "python re-encode differs from golden codes",
        )
        _record(
            checks,
            failures,
            f"{name}.python.refit",
            py["fit_max_delta"] == 0.0,
            f"frozen manifest differs from a fresh fit by {py['fit_max_delta']}",
        )
        if node["reencode"][name] is not None:
            _record(
                checks,
                failures,
                f"{name}.node.reencode",
                node["reencode"][name]["codes_sha256"] == meta["codes_sha256"],
                "node re-encode differs from golden codes",
            )
        snapshot = node["snapshots"][name]
        _record(
            checks,
            failures,
            f"{name}.node.snapshot_sha256",
            snapshot["sha256"] == meta["snapshot_sha256"],
            f"{snapshot['sha256']} != {meta['snapshot_sha256']}",
        )
        _record(
            checks,
            failures,
            f"{name}.node.manifest_sha256",
            snapshot["manifest_sha256"] == meta["manifest_sha256"],
            "node manifest bytes differ from golden manifest",
        )
        _record(
            checks,
            failures,
            f"{name}.node.snapshot_rebuild",
            snapshot["rebuild_matches"] and snapshot["rebuild_sha256"] == meta["snapshot_sha256"],
            "node envelope rebuild differs from the golden file",
        )

    py_delta = python["delta"]
    nd_delta = node["delta"]
    golden_delta = corpus["delta"]
    _record(
        checks,
        failures,
        "delta.bytes",
        py_delta["bytes"] == nd_delta["bytes"] == golden_delta["bytes"],
        f"{py_delta['bytes']} / {nd_delta['bytes']} / {golden_delta['bytes']}",
    )
    _record(
        checks,
        failures,
        "delta.sha256",
        py_delta["sha256"] == nd_delta["sha256"] == golden_delta["sha256"],
        f"{py_delta['sha256']} / {nd_delta['sha256']}",
    )
    _record(
        checks,
        failures,
        "delta.version",
        py_delta["version"] == nd_delta["version"] == golden_delta["version"],
        "delta version differs",
    )
    _record(
        checks,
        failures,
        "delta.deletes",
        py_delta["deletes"] == nd_delta["deletes"] == golden_delta["deletes"],
        "tombstone count differs",
    )
    _record(
        checks,
        failures,
        "delta.records",
        py_delta["records"] == nd_delta["records"],
        "decoded delta records differ",
    )
    _record(
        checks,
        failures,
        "delta.node_write",
        nd_delta["write_matches"],
        "node appendDelta bytes differ from the golden journal",
    )

    py_mutations = mutations["python"]
    nd_mutations = mutations["node"]
    golden_codes = corpus["lanes"][MUTATION_LANE]["codes_sha256"]
    golden_decoded = corpus["lanes"][MUTATION_LANE]["decoded_sha256"]
    golden_manifest = corpus["lanes"][MUTATION_LANE]["manifest_sha256"]
    for name in mutations["files"]["snapshot"]:
        py_result = py_mutations["snapshot"][name]
        nd_result = nd_mutations["snapshot"][name]
        if name.endswith("_nochecksum"):
            # A checksum-free variant is only a valid probe if the reader that
            # accepts it still produces a different fingerprint.
            if py_result["rejected"] or nd_result["rejected"]:
                _record(
                    checks,
                    failures,
                    f"mutation.snapshot.{name}.rejected",
                    py_result["rejected"] and nd_result["rejected"],
                    f"python={py_result} node={nd_result}",
                )
                continue
            if "packed_code" in name:
                py_digest = py_result["codes_sha256"]
                nd_digest = nd_result["codes_sha256"]
                py_decoded = py_result["decoded_sha256"]
                nd_decoded = nd_result["decoded_sha256"]
                detected = (
                    py_digest != golden_codes
                    and nd_digest != golden_codes
                    and py_decoded != golden_decoded
                    and nd_decoded != golden_decoded
                )
            else:
                py_digest = py_result["manifest_sha256"]
                nd_digest = nd_result["manifest_sha256"]
                py_decoded = nd_decoded = golden_decoded
                detected = (
                    py_digest != golden_manifest and nd_digest != golden_manifest
                )
            _record(
                checks,
                failures,
                f"mutation.snapshot.{name}.detected",
                detected,
                "one-byte change did not change the fingerprint",
            )
            _record(
                checks,
                failures,
                f"mutation.snapshot.{name}.parity",
                py_digest == nd_digest and py_decoded == nd_decoded,
                "python and node disagree on the mutated file",
            )
        else:
            _record(
                checks,
                failures,
                f"mutation.snapshot.{name}.rejected",
                py_result["rejected"] and nd_result["rejected"],
                f"python={py_result} node={nd_result}",
            )
    for name in mutations["files"]["delta"]:
        py_result = py_mutations["delta"][name]
        nd_result = nd_mutations["delta"][name]
        _record(
            checks,
            failures,
            f"mutation.delta.{name}.rejected",
            py_result["rejected"] and nd_result["rejected"],
            f"python={py_result} node={nd_result}",
        )

    loaded = shards["node"]["loaded"]
    _record(
        checks,
        failures,
        "shard.schema",
        loaded["schema"] == "mycelium-shard-portable@1",
        f"unexpected schema {loaded['schema']}",
    )
    _record(
        checks,
        failures,
        "shard.count",
        loaded["count"] == corpus["count"] and sum(loaded["per_shard"]) == corpus["count"],
        "shard counts do not add up to the corpus count",
    )
    _record(
        checks,
        failures,
        "shard.keys",
        shards["python_keys"] == shards["loaded_keys"] == sorted(corpus["keys"]),
        "python shard keys differ from the corpus",
    )
    # Node decodes into float32 and Python into float64, so two candidates that
    # are within float32 epsilon can swap order. Compare the global set, not the
    # order, and prove the set spans shards rather than per-shard winners.
    py_sets = [set(row) for row in shards["python_top_k"]]
    nd_sets = [set(row) for row in loaded["top_k"]]
    _record(
        checks,
        failures,
        "shard.top_k_sets",
        py_sets == nd_sets,
        f"node={nd_sets} python={py_sets}",
    )
    shard_of = shards["shard_of"]
    spans = [len({shard_of[key] for key in row}) for row in shards["python_top_k"]]
    _record(
        checks,
        failures,
        "shard.fanout_spans_shards",
        max(spans) > 1,
        f"global top-k never merged more than one shard: {spans}",
    )
    _record(
        checks,
        failures,
        "shard.manifest_mutation.rejected",
        shards["manifest_mutation"]["rejected"]
        and shards["node"]["manifest_mutation"]["rejected"],
        "a changed shard manifest digest was accepted",
    )
    _record(
        checks,
        failures,
        "shard.missing_shard.rejected",
        shards["missing_shard"]["rejected"]
        and shards["node"]["missing_shard"]["rejected"],
        "a missing shard was accepted",
    )

    lane = corpus["lanes"]["e8_7_5"]
    _record(
        checks,
        failures,
        "product_writer.codes",
        product["codes_match_golden"]
        and product["codes_sha256"] == lane["codes_sha256"],
        "product export codes differ from the golden lane",
    )
    _record(
        checks,
        failures,
        "product_writer.manifest",
        product["manifest_matches_golden_within_float32"],
        "product export manifest differs from golden beyond float32 precision",
    )
    _record(
        checks,
        failures,
        "product_writer.framing",
        product["builder_reproduces_product_file"],
        "canonical builder does not reproduce the product export bytes",
    )
    _record(
        checks,
        failures,
        "product_writer.node_reads",
        node["product"] is not None
        and node["product"]["codes_sha256"] == lane["codes_sha256"]
        and node["product"]["count"] == corpus["count"]
        and node["product"]["codec"] == lane["codec"],
        f"node did not decode the product export identically: {node['product']}",
    )

    _record(
        checks,
        failures,
        "format_invariants.node_padded_base_bits",
        bool(drift["agrees"]),
        "Node must either encode the same padded bytes as Python or refuse "
        f"with a base-packing error; got {drift}",
    )
    return checks, failures


def _format_invariants() -> dict:
    """Pin the padded-base-bits contract shared by Python and Node.

    Node used to require `blocks*(8*base_bits+1)` to be byte aligned. The
    invariant is that it either refuses with a base-packing error or encodes the
    same padded bytes as Python, so this check survives the fix.
    """
    from mycelium.store.packed import PackedResidualE8Codec

    codec = PackedResidualE8Codec(16, 7, 5)
    codec.base.center = np.zeros((2, 8), dtype=float)
    codec.base.scale = np.ones(2, dtype=float)
    vector = np.asarray([(index % 3) - 1 for index in range(16)], dtype=float)
    code = codec.encode(vector)
    return {
        "dim": 16,
        "base_bits": 7,
        "residual_bits": 5,
        "python_code_nbytes": len(code),
        "python_codes_sha256": spec.sha256_hex(code),
        "python_encodes": True,
        "node_rejected": None,
        "node_error": None,
        "node_codes_sha256": None,
        "agrees": None,
    }


def _sanitize(value, work: Path):
    """Replace the run-specific work path so the report is reproducible."""
    if isinstance(value, dict):
        return {key: _sanitize(item, work) for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize(item, work) for item in value]
    if isinstance(value, str):
        return value.replace(str(work), "<work>").replace("\\", "/")
    return value


def run(work_dir: Path | None = None, k: int = TOP_K) -> dict:
    corpus = corpus_module.load_corpus()
    python = corpus_module.python_receipt(corpus, k)
    temporary = None
    if work_dir is None:
        temporary = tempfile.TemporaryDirectory(prefix="mycelium-conformance-")
        work = Path(temporary.name)
    else:
        work = Path(work_dir)
        work.mkdir(parents=True, exist_ok=True)
    try:
        mutation_files = _write_mutations(corpus, work)
        shards = _build_shards(corpus, work)
        drift = _format_invariants()
        product = _product_writer(corpus, work)
        if not node_available():
            raise ConformanceError("node is required for the conformance harness")
        job = {
            "corpus": str(corpus_module.CORPUS_PATH),
            "golden_dir": str(corpus_module.GOLDEN_DIR),
            "work_dir": str(work),
            "top_k": k,
            "mutations": {
                "snapshot": {name: str(path) for name, path in mutation_files["snapshot"].items()},
                "delta": {name: str(path) for name, path in mutation_files["delta"].items()},
            },
            "product": product["path"],
            "shards": {
                "dir": str(work / "shards/portable"),
                "manifest_mutation": shards["manifest_mutation_dir"],
                "missing_shard": shards["missing_shard_dir"],
            },
        }
        node = _run_node(job)
        browser = _run_browser(corpus_module.CORPUS_PATH, k)
        node_drift = node["drift"]["node_padded_base_bits"]
        drift["node_rejected"] = node_drift["rejected"]
        drift["node_error"] = node_drift.get("error")
        drift["node_codes_sha256"] = node_drift.get("codes_sha256")
        drift["agrees"] = drift["python_encodes"] and (
            (
                not node_drift["rejected"]
                and node_drift.get("codes_sha256") == drift["python_codes_sha256"]
            )
            or (
                node_drift["rejected"]
                and "base packing" in (node_drift.get("error") or "")
            )
        )
        if not drift["agrees"]:
            drift["status"] = "drift"
        elif node_drift["rejected"]:
            drift["status"] = "refused"
        else:
            drift["status"] = "same-bytes"
        python_mutations = _python_mutation_results(corpus, mutation_files)
        checks, failures = compare(
            corpus,
            python,
            node,
            browser,
            {"python": python_mutations, "node": node["mutations"], "files": mutation_files},
            {**shards, "node": node["shards"]},
            drift,
            product,
        )
        return _sanitize({
            "schema": "mycelium-conformance-report@1",
            "contract": "lane+snapshot+delta+shard",
            "verdict": "parity" if not failures else "drift",
            "corpus": {
                "path": corpus_module.CORPUS_PATH.relative_to(ROOT).as_posix(),
                "dim": corpus["dim"],
                "count": corpus["count"],
                "lanes": corpus_module.lane_names(corpus),
                "golden_bytes": sum(
                    path.stat().st_size
                    for path in corpus_module.GOLDEN_DIR.iterdir()
                    if path.is_file()
                ),
            },
            "python": python,
            "node": {
                "lanes": node["lanes"],
                "reencode": node["reencode"],
                "snapshots": node["snapshots"],
                "delta": node["delta"],
            },
            "browser": browser,
            "mutations": {
                "python": python_mutations,
                "node": node["mutations"],
            },
            "shards": {
                "node": node["shards"],
                "python_keys": shards["python_keys"],
                "loaded_keys": shards["loaded_keys"],
                "python_top_k": shards["python_top_k"],
                "shard_of": shards["shard_of"],
                "manifest_mutation": shards["manifest_mutation"],
                "missing_shard": shards["missing_shard"],
            },
            "format_invariants": [{"id": "node-padded-base-bits", **drift}],
            "product_writer": {**product, "node": node["product"]},
            "checks": checks,
            "failures": failures,
        }, work)
    finally:
        if temporary is not None:
            temporary.cleanup()


def render_markdown(report: dict) -> str:
    lines = [
        "# Phase 0 conformance harness",
        "",
        f"Verdict: **{report['verdict']}**",
        "",
        f"Corpus: `{report['corpus']['path']}` "
        f"({report['corpus']['count']} x {report['corpus']['dim']}D, "
        f"{report['corpus']['golden_bytes']} bytes of golden files).",
        "",
        "| lane | codec | bytes | codes sha256 | decoded sha256 | top-1 |",
        "| --- | --- | ---: | --- | --- | --- |",
    ]
    for name in report["corpus"]["lanes"]:
        lane = report["python"]["lanes"][name]
        lines.append(
            f"| {name} | {lane['codec']} | {lane['code_nbytes']} | "
            f"`{lane['codes_sha256'][:16]}` | `{lane['decoded_sha256'][:16]}` | "
            f"{lane['top_k'][0][0]} |"
        )
    snapshot_mutations = report["mutations"]["python"]["snapshot"]
    delta_mutations = report["mutations"]["python"]["delta"]
    rejected_snapshots = sum(1 for item in snapshot_mutations.values() if item["rejected"])
    rejected_deltas = sum(1 for item in delta_mutations.values() if item["rejected"])
    lines += [
        "",
        f"Checks: {sum(1 for ok in report['checks'].values() if ok)}"
        f"/{len(report['checks'])} passed.",
        "",
        f"Snapshot mutations rejected by both readers: {rejected_snapshots}"
        f"/{len(snapshot_mutations)} (one checksum-free variant is accepted and"
        " caught by its changed digest).",
        f"Delta mutations rejected by both readers: {rejected_deltas}"
        f"/{len(delta_mutations)}.",
        f"Product export codes match the golden lane: "
        f"{report['product_writer']['codes_match_golden']}.",
        "",
        "## Format invariants",
        "",
    ]
    for entry in report["format_invariants"]:
        if entry["node_rejected"]:
            outcome = f"Node refuses with `{entry['node_error']}`"
        else:
            outcome = "Node encodes the same bytes as Python"
        lines.append(
            f"- `{entry['id']}` ({entry['status']}): dim={entry['dim']} "
            f"{entry['base_bits']}+{entry['residual_bits']}, Python writes "
            f"{entry['python_code_nbytes']} bytes; {outcome}."
        )
    if report["failures"]:
        lines += ["", "## Failures", ""] + [f"- {item}" for item in report["failures"]]
    lines += [
        "",
        "## Reproduce",
        "",
        "```bash",
        "python -m experiments.conformance",
        "python -m pytest tests/test_conformance.py -q",
        "```",
        "",
    ]
    return "\n".join(lines)


def write_report(report: dict) -> None:
    REPORT_JSON.parent.mkdir(parents=True, exist_ok=True)
    REPORT_JSON.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    REPORT_MD.write_text(render_markdown(report), encoding="utf-8")
