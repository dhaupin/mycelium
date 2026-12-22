#!/usr/bin/env python3
"""Serve one MYCS4 snapshot over HTTP Range (the G7 demo's pack server).

    python examples/godot/serve.py --file /tmp/snapshot.mycs --port 8768
"""

import argparse
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class RangeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    file_path: Path
    served = 0
    requests = 0

    def log_message(self, *args):
        pass

    def _size(self):
        return self.file_path.stat().st_size

    def do_GET(self):
        size = self._size()
        header = self.headers.get("Range")
        type(self).requests += 1
        if not header:
            data = self.file_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Accept-Ranges", "bytes")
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
        self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        self.wfile.write(data)
        type(self).served += len(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", required=True)
    parser.add_argument("--port", type=int, default=8768)
    args = parser.parse_args()
    handler = type("Handler", (RangeHandler,), {"file_path": Path(args.file)})
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    server.daemon_threads = True
    print("serving %s on http://127.0.0.1:%d" % (args.file, args.port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        print(
            "served %d ranges, %d bytes"
            % (handler.requests, handler.served),
            flush=True,
        )
        server.server_close()


if __name__ == "__main__":
    main()
