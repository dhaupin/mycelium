"""Run the Mycelium sidecar for Vant.

    python3 main.py --path data/index.npz --dim 384
    MYCELIUM_SIDECAR_TOKEN=... python3 main.py
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from backends import DatabaseLockedError, MyceliumBackend
from server import make_server


def main() -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Mycelium vector sidecar")
    parser.add_argument(
        "--host", default=os.environ.get("MYCELIUM_SIDECAR_HOST", "127.0.0.1")
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MYCELIUM_SIDECAR_PORT", "8765")),
    )
    parser.add_argument(
        "--path",
        default=os.environ.get(
            "MYCELIUM_SIDECAR_PATH", str(here / "data" / "index.npz")
        ),
    )
    parser.add_argument(
        "--dim",
        type=int,
        default=int(os.environ.get("MYCELIUM_SIDECAR_DIM", "384")),
        help="embedding width; 0 defers to the first indexed vector",
    )
    parser.add_argument(
        "--compact",
        action=argparse.BooleanOptionalAction,
        default=os.environ.get("MYCELIUM_SIDECAR_COMPACT", "1")
        not in {"0", "false", "False"},
    )
    parser.add_argument("--token", default=os.environ.get("MYCELIUM_SIDECAR_TOKEN"))
    args = parser.parse_args()

    try:
        backend = MyceliumBackend(
            args.path, dim=args.dim or None, compact=args.compact
        )
    except DatabaseLockedError as exc:
        print(f"mycelium sidecar: {exc}", file=sys.stderr, flush=True)
        return 3
    server = make_server(backend, args.host, args.port, args.token)
    print(
        f"mycelium sidecar listening on http://{args.host}:{args.port} "
        f"(path={args.path}, dim={args.dim or 'auto'}, compact={args.compact})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        backend.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
