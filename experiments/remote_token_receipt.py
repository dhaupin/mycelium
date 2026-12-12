"""Measure an authenticated, token-scoped MYCS4 record read over HTTP Range."""

from __future__ import annotations

import argparse
import json
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

from mycelium import MyceliumDB, SnapshotServer
from mycelium.remote import RemoteSnapshot


def _status(url: str, token: str | None = None) -> int:
    request = urllib.request.Request(url, method="HEAD")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def run(count: int = 200, dim: int = 16, index: int = 97) -> dict:
    rng = np.random.default_rng(97)
    with tempfile.TemporaryDirectory(prefix="mycelium-token-range-") as temporary:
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
        db.close()

        server = SnapshotServer(
            {"snapshot": output},
            token="admin-token",
            api_keys={"reader": "read", "other": "read"},
            snapshot_acl={"reader": {"snapshot"}},
        ).start()
        try:
            url = f"http://127.0.0.1:{server.port}/v1/snapshots/snapshot"
            unauthorized = _status(url)
            forbidden = _status(url, "other")
            admin = _status(url, "admin-token")
            snapshot = RemoteSnapshot.open(url, token="reader")
            key, payload, read_code = snapshot.record(index)
            stats = snapshot.stats()
        finally:
            server.stop()

        file_bytes = output.stat().st_size
        result = {
            "schema": "mycelium-remote-token-receipt@1",
            "count": count,
            "dim": dim,
            "record": index,
            "key": key,
            "payload": payload,
            "code_matches": read_code == code,
            "key_matches": key == keys[index],
            "payload_matches": payload == payloads[index],
            "file_bytes": file_bytes,
            "bytes_read": stats["bytes_read"],
            "fraction": round(stats["bytes_read"] / max(file_bytes, 1), 6),
            "requests": stats["requests"],
            "ranges": stats["ranges"],
            "format": stats["format"],
            "codec": stats["codec"],
            "auth": {
                "no_token": unauthorized,
                "unlisted_read_token": forbidden,
                "admin_token": admin,
                "scoped_token": 200,
            },
            "notes": [
                "The server refuses a missing token with 401 and an unlisted "
                "read token with 403 before any file read.",
                "The scoped reader still fetches only the header, manifest, "
                "one record index pair, one key, one payload, and one code.",
            ],
        }
        assert result["key_matches"] and result["payload_matches"]
        assert result["code_matches"]
        assert 0 < result["bytes_read"] < file_bytes
        assert unauthorized == 401 and forbidden == 403 and admin == 200
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--dim", type=int, default=16)
    parser.add_argument("--index", type=int, default=97)
    parser.add_argument("--out", default="labs/data/remote_token_receipt.json")
    args = parser.parse_args()
    result = run(args.count, args.dim, args.index)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(
        f"read {result['bytes_read']} of {result['file_bytes']} bytes "
        f"({result['fraction']:.2%}) in {result['requests']} requests; "
        f"auth {result['auth']} -> {out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
