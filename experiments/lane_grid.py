"""T44c: local receipt store and task manifest for the opt-in browser grid.

This is the local, no-cloud half of T44. It serves a data-only task manifest,
accepts a bounded browser receipt, stores it, and runs the trusted Node
recompute. It is deliberately not a compute backend: the browser does the
sweep, this process only stores and checks the receipt.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from experiments.browser_receipt import validate
from experiments.task_manifest import (
    CORPUS,
    HIGH_RECALL_TASK_ID,
    MAX_RUNS,
    TASK_ID,
    build_task_manifest,
)

ROOT = Path(__file__).resolve().parent.parent
VERIFY = ROOT / "experiments/browser_verify.mjs"
SCHEMA = "mycelium-lane-grid@1"
MAX_BODY_BYTES = 256 * 1024


class GridStore:
    def __init__(
        self,
        root: str | Path,
        verify_script: str | Path = VERIFY,
        enabled: bool = True,
    ):
        self.root = Path(root)
        self.verify_script = Path(verify_script)
        self.enabled = bool(enabled)
        self.receipts = self.root / "receipts"
        self.reports = self.root / "reports"
        self.receipts.mkdir(parents=True, exist_ok=True)
        self.reports.mkdir(parents=True, exist_ok=True)

    def task(self) -> dict:
        return build_task_manifest(self.enabled)

    def _run_verifier(self, receipt: dict) -> dict:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "receipt.json"
            output = Path(directory) / "verification.json"
            source.write_text(json.dumps(receipt, sort_keys=True) + "\n", encoding="utf-8")
            result = subprocess.run(
                ["node", str(self.verify_script), str(source), str(output)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if output.exists():
                return json.loads(output.read_text(encoding="utf-8"))
            return {
                "schema": "mycelium-browser-verification@1",
                "verified": False,
                "errors": [
                    result.stderr.strip() or f"verifier exited {result.returncode}"
                ],
                "warnings": [],
            }

    def _binding_errors(self, payload: dict, receipt: dict) -> list[str]:
        errors: list[str] = []
        corpus = receipt.get("corpus")
        corpus_high_recall = isinstance(corpus, dict) and corpus.get("high_recall") is True
        task_id = payload.get("task_id")
        if payload.get("schema") == "mycelium-browser-job@1":
            if payload.get("network") is not False:
                errors.append("network must be explicitly false")
            if task_id not in (TASK_ID, HIGH_RECALL_TASK_ID):
                errors.append(
                    f"task_id must be {TASK_ID} or {HIGH_RECALL_TASK_ID}"
                )
            elif task_id == HIGH_RECALL_TASK_ID and not corpus_high_recall:
                errors.append(
                    f"task_id {HIGH_RECALL_TASK_ID} requires corpus.high_recall true"
                )
            elif task_id == TASK_ID and corpus_high_recall:
                errors.append(
                    f"task_id {TASK_ID} does not take corpus.high_recall true"
                )
        if not isinstance(corpus, dict):
            return errors + [f"corpus must be an object for {TASK_ID}"]
        for key in ("dim", "train", "queries", "seed"):
            if corpus.get(key) != CORPUS[key]:
                errors.append(f"corpus.{key} must be {CORPUS[key]} for {TASK_ID}")
        if "runs" in corpus and corpus["runs"] != receipt["runs"]:
            errors.append("corpus.runs must match receipt.runs")
        if receipt["runs"] > MAX_RUNS:
            errors.append(f"runs must be 1..{MAX_RUNS} for {TASK_ID}")
        return errors

    def submit(self, payload: dict) -> tuple[int, dict]:
        if not self.enabled:
            return 503, {"status": "disabled", "error": "grid disabled"}
        receipt, errors = validate(payload)
        if errors:
            return 400, {"status": "invalid", "errors": errors}
        errors = self._binding_errors(payload, receipt)
        if errors:
            return 400, {"status": "invalid", "errors": errors}
        canonical_receipt = {key: value for key, value in receipt.items() if key != "calibration"}
        canonical = json.dumps(canonical_receipt, sort_keys=True, separators=(",", ":")).encode()
        receipt_id = hashlib.sha256(canonical).hexdigest()[:16]
        receipt_path = self.receipts / f"{receipt_id}.json"
        report_path = self.reports / f"{receipt_id}.json"
        if receipt_path.exists() and report_path.exists():
            report = json.loads(report_path.read_text(encoding="utf-8"))
            return (200 if report.get("verified") else 422), {
                "status": "verified" if report.get("verified") else "rejected",
                "receipt_id": receipt_id,
                "verification": report,
                "duplicate": True,
            }

        receipt_path.write_text(
            json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        report = self._run_verifier(receipt)
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return (200 if report.get("verified") else 422), {
            "status": "verified" if report.get("verified") else "rejected",
            "receipt_id": receipt_id,
            "verification": report,
            "duplicate": False,
        }

    def list_receipts(self) -> dict:
        rows = []
        for path in sorted(self.reports.glob("*.json")):
            report = json.loads(path.read_text(encoding="utf-8"))
            rows.append(
                {
                    "receipt_id": path.stem,
                    "task_id": report.get("task_id"),
                    "verified": bool(report.get("verified")),
                    "lanes_checked": report.get("lanes_checked"),
                    "coverage": report.get("coverage"),
                }
            )
        return {"schema": SCHEMA, "count": len(rows), "receipts": rows}


class GridHandler(BaseHTTPRequestHandler):
    server_version = "mycelium-grid/0.1"

    def _json(self, status: int, body: dict) -> None:
        raw = json.dumps(body, sort_keys=True).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(raw)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            status = "ready" if self.server.store.enabled else "disabled"
            self._json(200, {"schema": SCHEMA, "status": status})
        elif self.path == "/api/lanes/tasks":
            self._json(200, self.server.store.task())
        elif self.path == "/api/lanes/receipts":
            self._json(200, self.server.store.list_receipts())
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/api/lanes/receipt":
            self._json(404, {"error": "not found"})
            return
        if "application/json" not in (self.headers.get("content-type") or ""):
            self._json(415, {"error": "content-type must be application/json"})
            return
        declared_header = self.headers.get("content-length")
        try:
            declared = int(declared_header) if declared_header is not None else 0
        except ValueError:
            self._json(400, {"error": "invalid content-length"})
            return
        if declared < 0:
            self._json(400, {"error": "invalid content-length"})
            return
        if declared > MAX_BODY_BYTES:
            self._json(413, {"error": "payload too large"})
            return
        self.connection.settimeout(10)
        try:
            raw = self.rfile.read(declared)
        except TimeoutError:
            self._json(408, {"error": "request body timeout"})
            return
        if len(raw) > MAX_BODY_BYTES:
            self._json(413, {"error": "payload too large"})
            return
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._json(400, {"error": "invalid JSON"})
            return
        status, body = self.server.store.submit(payload)
        self._json(status, body)

    def log_message(self, *_args) -> None:
        return


def make_server(store: GridStore, host: str = "127.0.0.1", port: int = 0):
    server = ThreadingHTTPServer((host, port), GridHandler)
    server.store = store
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT / "labs/data/grid"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8789)
    parser.add_argument("--disabled", action="store_true", help="serve a disabled task manifest")
    args = parser.parse_args()
    store = GridStore(args.root, enabled=not args.disabled)
    server = make_server(store, args.host, args.port)
    print(f"mycelium local grid on http://{args.host}:{server.server_port}")
    print(f"receipts: {store.receipts}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
