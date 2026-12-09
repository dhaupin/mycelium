"""Submit one browser receipt to a local verified grid.

The browser export stays local until the user runs this command explicitly.
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = "http://127.0.0.1:8789/api/lanes/receipt"


def submit(receipt: dict, url: str = DEFAULT_URL, timeout: float = 120) -> tuple[int, dict]:
    request = urllib.request.Request(
        url,
        data=json.dumps(receipt).encode(),
        headers={"content-type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "receipt", nargs="?", default=str(ROOT / "labs/data/browser_receipt_example.json")
    )
    parser.add_argument("--url", default=DEFAULT_URL)
    args = parser.parse_args()
    receipt = json.loads(Path(args.receipt).read_text(encoding="utf-8"))
    status, body = submit(receipt, args.url)
    print(json.dumps({"http_status": status, **body}, indent=2, sort_keys=True))
    raise SystemExit(0 if status == 200 and body.get("status") == "verified" else 1)


if __name__ == "__main__":
    main()
