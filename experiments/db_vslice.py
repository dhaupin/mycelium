"""T55: exercise the whole local database surface end to end.

Create, write, read, search, delete, export, import, back up, restore, and
verify through the installed package and both CLIs. The report is evidence, not
a benchmark: it records the path and the checks that crossed it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from mycelium import MyceliumDB

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/db_vslice_report.json"
NODE_CLI = ROOT / "integrations/vant/bin/mycelium-db.js"
DIM = 64
COUNT = 128
K = 5


def elapsed(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


def run(command: list[str], *, cwd: Path) -> subprocess.CompletedProcess:
    result = subprocess.run(
        command,
        cwd=cwd,
        env=dict(os.environ, PYTHONPATH=str(ROOT)),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"{command[0]} failed ({result.returncode}): {result.stderr or result.stdout}"
        )
    return result


def run_json(command: list[str], *, cwd: Path) -> dict:
    result = run(command, cwd=cwd)
    return json.loads(result.stdout)


def main() -> None:
    rng = np.random.default_rng(55)
    vectors = rng.normal(size=(COUNT, DIM))
    keys = [f"doc-{index:03d}" for index in range(COUNT)]
    payloads = [{"i": index, "bucket": index % 4} for index in range(COUNT)]

    with tempfile.TemporaryDirectory(prefix="mycelium-db-vslice-") as temporary:
        work = Path(temporary)
        database = work / "db.npz"
        portable = work / "db.mycs"
        backup = work / "backup.npz"
        imported = work / "imported.npz"
        restored = work / "restored.npz"
        cli_portable = work / "cli.mycs"
        cli_imported = work / "cli-imported.npz"

        db = MyceliumDB.open(
            database, dim=DIM, compact=True, auto_flush=False, fsync=True
        )
        start = time.perf_counter()
        db.put_many(keys, vectors, payloads)
        put_ms = elapsed(start)

        vector, payload = db.get("doc-007")
        get_ok = bool(np.allclose(vector, vectors[7]) and payload == payloads[7])
        hits = db.search(vectors[7], k=K)
        search_ok = bool(hits and hits[0].key == "doc-007")

        start = time.perf_counter()
        db.flush()
        flush_ms = elapsed(start)
        start = time.perf_counter()
        export = db.export_portable(portable)
        export_ms = elapsed(start)
        db.delete("doc-000")
        backup_info = db.backup(backup)
        db.close()

        start = time.perf_counter()
        imported_db = MyceliumDB.import_portable(portable, imported)
        import_ms = elapsed(start)
        imported_verify = imported_db.verify()
        imported_db.close()

        start = time.perf_counter()
        restored_db = MyceliumDB.restore(backup, restored)
        restore_ms = elapsed(start)
        restored_verify = restored_db.verify()
        restored_db.close()

        with MyceliumDB.open(imported, readonly=True) as reader:
            reader_hits = reader.search(vectors[7], k=K)
            reader_ok = bool(reader_hits and reader_hits[0].key == "doc-007")
            reader_verify = reader.verify()

        cli_stats = run_json(
            [sys.executable, "-m", "mycelium", "stats", str(imported), "--json"],
            cwd=work,
        )
        cli_verify = run_json(
            [sys.executable, "-m", "mycelium", "verify", str(imported), "--json"],
            cwd=work,
        )
        cli_export = run_json(
            [
                sys.executable,
                "-m",
                "mycelium",
                "export",
                str(imported),
                str(cli_portable),
                "--json",
            ],
            cwd=work,
        )
        cli_import = run_json(
            [
                sys.executable,
                "-m",
                "mycelium",
                "import",
                str(cli_portable),
                str(cli_imported),
                "--json",
            ],
            cwd=work,
        )
        cli_import_verify = run_json(
            [sys.executable, "-m", "mycelium", "verify", str(cli_imported), "--json"],
            cwd=work,
        )

        node = shutil.which("node") or "node"
        node_inspect = run_json(
            [node, str(NODE_CLI), "inspect", str(portable), "--json"],
            cwd=ROOT,
        )
        node_verify = run_json(
            [node, str(NODE_CLI), "verify", str(portable), "--json"],
            cwd=ROOT,
        )
        node_search = run_json(
            [
                node,
                str(NODE_CLI),
                "search",
                str(portable),
                "--vector",
                json.dumps(vectors[7].tolist()),
                "--k",
                str(K),
                "--json",
            ],
            cwd=ROOT,
        )

        report = {
            "schema": "mycelium-db-vslice@1",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "dim": DIM,
            "count": COUNT,
            "k": K,
            "timings_ms": {
                "put_many": put_ms,
                "flush": flush_ms,
                "export": export_ms,
                "import": import_ms,
                "restore": restore_ms,
            },
            "checks": {
                "get": get_ok,
                "search": search_ok,
                "reader_search": reader_ok,
                "reader_verify": reader_verify["ok"],
                "import_verify": imported_verify["ok"],
                "restore_verify": restored_verify["ok"],
                "cli_stats": cli_stats["count"] == COUNT,
                "cli_verify": cli_verify["ok"],
                "cli_export": cli_export["format"] == "MYCS3",
                "cli_import": cli_import["count"] == COUNT,
                "cli_import_verify": cli_import_verify["ok"],
                "node_inspect": node_inspect["count"] == COUNT,
                "node_verify": node_verify["ok"],
                "node_search": node_search["results"][0]["key"] == "doc-007",
            },
            "counts": {
                "database_after_delete": len(keys) - 1,
                "portable": export["count"],
                "backup": backup_info["count"],
                "imported": imported_verify["count"],
                "restored": restored_verify["count"],
                "cli_imported": cli_import["count"],
            },
            "formats": {
                "portable": export["format"],
                "portable_checksum": export["checksum"],
                "node_codec": node_inspect["codec"],
            },
        }
        failed = [name for name, passed in report["checks"].items() if not passed]
        if failed:
            raise AssertionError(f"vertical slice checks failed: {', '.join(failed)}")
        if report["counts"]["imported"] != COUNT:
            raise AssertionError("portable import lost records")
        if report["counts"]["restored"] != COUNT - 1:
            raise AssertionError("backup restore lost or resurrected records")
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
