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
    parser = argparse.ArgumentParser(
        prog="mycelium-sidecar",
        description="Mycelium vector sidecar",
        epilog="Docs: https://docs.creadev.org/mycelium/srv",
    )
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
    parser.add_argument(
        "--index",
        choices=["flat", "ivf", "e8-ivf"],
        default=os.environ.get("MYCELIUM_SIDECAR_INDEX", "flat"),
        help="vector index; ivf/e8-ivf trade recall for speed at scale",
    )
    parser.add_argument(
        "--nprobe",
        type=int,
        default=(
            int(os.environ["MYCELIUM_SIDECAR_NPROBE"])
            if os.environ.get("MYCELIUM_SIDECAR_NPROBE")
            else None
        ),
        help="IVF cells to probe; defaults to the index default",
    )
    parser.add_argument("--token", default=os.environ.get("MYCELIUM_SIDECAR_TOKEN"))
    parser.add_argument(
        "--tokens",
        default=os.environ.get("MYCELIUM_SIDECAR_TOKENS"),
        help='JSON token records, for example [{"token":"r","role":"read"}]',
    )
    args = parser.parse_args()
    index = "e8ivf" if args.index == "e8-ivf" else args.index

    try:
        backend = MyceliumBackend(
            args.path,
            dim=args.dim or None,
            compact=args.compact,
            index=index,
            nprobe=args.nprobe,
        )
    except DatabaseLockedError as exc:
        print(f"mycelium sidecar: {exc}", file=sys.stderr, flush=True)
        return 3
    server = make_server(
        backend, args.host, args.port, args.token, tokens=args.tokens
    )
    print(
        f"mycelium sidecar listening on http://{args.host}:{args.port} "
        f"(path={args.path}, dim={args.dim or 'auto'}, compact={args.compact}, "
        f"index={index}, nprobe={args.nprobe or 'default'})",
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
