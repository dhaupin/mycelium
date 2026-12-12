"""Measure a MYCS4 record read over HTTP Range against the full file size."""

from __future__ import annotations

import argparse
import json
import re
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from mycelium import MyceliumDB
from mycelium.remote import RemoteSnapshot


class _RangeHandler(BaseHTTPRequestHandler):
    file_path: Path
    etag = '"mycelium-range-receipt"'
    served = 0

    def log_message(self, *args):
        pass

    def _size(self) -> int:
        return self.file_path.stat().st_size

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", str(self._size()))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", self.etag)
        self.end_headers()

    def do_GET(self):
        size = self._size()
        if_match = self.headers.get("If-Match")
        if if_match and if_match != self.etag:
            self.send_response(412)
            self.end_headers()
            return
        header = self.headers.get("Range")
        if not header:
            data = self.file_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("ETag", self.etag)
            self.end_headers()
            self.wfile.write(data)
            type(self).served += len(data)
            return
        match = re.fullmatch(r"bytes=(\d+)-(\d+)", header.strip())
        if not match:
            self.send_response(416)
            self.end_headers()
            return
        start, end = int(match.group(1)), int(match.group(2))
        if start > end or end >= size:
            self.send_response(416)
            self.end_headers()
            return
        with self.file_path.open("rb") as handle:
            handle.seek(start)
            data = handle.read(end - start + 1)
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("ETag", self.etag)
        self.end_headers()
        self.wfile.write(data)
        type(self).served += len(data)


def run(count: int = 200, dim: int = 16, index: int = 97) -> dict:
    rng = np.random.default_rng(97)
    with tempfile.TemporaryDirectory(prefix="mycelium-range-") as temporary:
        root = Path(temporary)
        db = MyceliumDB(
            root / "db.myc",
            dim=dim,
            compact=True,
            fsync=False,
            auto_flush=False,
        )
        vectors = rng.normal(size=(count, dim)).astype(np.float32)
        keys = [f"record-{number:04d}" for number in range(count)]
        payloads = [{"i": number} for number in range(count)]
        db.put_many(keys, vectors, payloads)
        db.flush()
        output = root / "snapshot.mycs4"
        db.export_portable(output, format="mycs4", timestamps=False)
        code = bytes(db.store._codes[index])
        expected_key = keys[index]
        expected_payload = payloads[index]
        db.close()

        handler = type("Handler", (_RangeHandler,), {"file_path": output})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            snapshot = RemoteSnapshot.open(f"http://127.0.0.1:{port}/snapshot.mycs4")
            key, payload, read_code = snapshot.record(index)
            stats = snapshot.stats()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        file_bytes = output.stat().st_size
        result = {
            "schema": "mycelium-range-read-receipt@1",
            "count": count,
            "dim": dim,
            "record": index,
            "key": key,
            "payload": payload,
            "code_matches": read_code == code,
            "key_matches": key == expected_key,
            "payload_matches": payload == expected_payload,
            "file_bytes": file_bytes,
            "bytes_read": stats["bytes_read"],
            "fraction": round(stats["bytes_read"] / max(file_bytes, 1), 6),
            "requests": stats["requests"],
            "ranges": stats["ranges"],
            "format": stats["format"],
            "codec": stats["codec"],
            "notes": [
                "The read fetches the header, manifest, one record index pair, "
                "one key, one payload, and one code.",
                "verify=False is the normal read; verify=True re-reads every "
                "section and is a full-section integrity check.",
            ],
        }
        assert result["key_matches"] and result["payload_matches"]
        assert result["code_matches"]
        assert 0 < result["bytes_read"] < file_bytes
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--dim", type=int, default=16)
    parser.add_argument("--index", type=int, default=97)
    parser.add_argument("--out", default="labs/data/range_read_receipt.json")
    args = parser.parse_args()
    result = run(args.count, args.dim, args.index)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(
        f"read {result['bytes_read']} of {result['file_bytes']} bytes "
        f"({result['fraction']:.2%}) in {result['requests']} requests -> {out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
