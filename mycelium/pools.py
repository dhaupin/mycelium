"""The official Mycelium pool catalog.

A pool is a public foray selection, not a shared chain and not a membership
credential. ``*`` is the catch-all selector: it combines every official pool.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .forage import ForageError, expand_units, validate_foray

POOLS_SCHEMA = "mycelium-pools@1"
POOLS_PATH = Path(__file__).with_name("data") / "pools" / "official.json"
_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _reject_constant(value: str):
    raise ForageError(f"pool JSON contains non-JSON constant {value}")


def load_pools(path=None) -> dict:
    source = Path(path) if path is not None else POOLS_PATH
    try:
        data = json.loads(
            source.read_text(encoding="utf-8"), parse_constant=_reject_constant
        )
    except (OSError, ValueError, RecursionError) as error:
        raise ForageError(f"cannot read pool catalog {source}: {error}") from None
    if not isinstance(data, dict):
        raise ForageError("pool catalog must be a JSON object")
    if data.get("schema") != POOLS_SCHEMA:
        raise ForageError(f"pool schema must be {POOLS_SCHEMA}")
    pools = data.get("pools")
    if not isinstance(pools, list) or not pools:
        raise ForageError("pool catalog is empty")
    seen: set[str] = set()
    forays: set[str] = set()
    for pool in pools:
        if not isinstance(pool, dict):
            raise ForageError("pool must be an object")
        pool_id = pool.get("id")
        if not isinstance(pool_id, str) or not _ID.fullmatch(pool_id):
            raise ForageError(f"invalid pool id: {pool_id!r}")
        if pool_id in seen:
            raise ForageError(f"duplicate pool id: {pool_id}")
        seen.add(pool_id)
        for key in ("title", "description"):
            if not isinstance(pool.get(key), str) or not pool[key]:
                raise ForageError(f"pool {pool_id} is missing {key}")
        foray = pool.get("foray")
        validate_foray(foray)
        name = foray["foray"]
        if name in forays:
            raise ForageError(f"duplicate foray name: {name}")
        forays.add(name)
    default = data.get("default", "*")
    if default != "*" and default not in seen:
        raise ForageError(f"default pool is unknown: {default}")
    return data


def official_pools(path=None) -> list[dict]:
    return load_pools(path)["pools"]


def default_pool(path=None) -> str:
    return load_pools(path).get("default", "*")


def resolve_pools(selector: str | None = "*", path=None) -> list[dict]:
    """Resolve ``*`` or a comma-separated list of pool ids."""
    catalog = load_pools(path)
    by_id = {pool["id"]: pool for pool in catalog["pools"]}
    text = (selector or "*").strip()
    wanted = [part.strip() for part in text.split(",") if part.strip()]
    if not wanted:
        wanted = [catalog.get("default", "*")]
    if "*" in wanted:
        return list(catalog["pools"])
    unknown = [pool_id for pool_id in wanted if pool_id not in by_id]
    if unknown:
        raise ForageError("unknown pool(s): " + ", ".join(unknown))
    seen: set[str] = set()
    result = []
    for pool_id in wanted:
        if pool_id not in seen:
            seen.add(pool_id)
            result.append(by_id[pool_id])
    return result


def pool_units(pool: dict) -> int:
    return len(expand_units(pool["foray"]))


def pool_summary(path=None) -> list[dict]:
    return [
        {
            "id": pool["id"],
            "title": pool["title"],
            "description": pool["description"],
            "foray": pool["foray"]["foray"],
            "corpus": pool["foray"]["corpus"]["profile"],
            "units": pool_units(pool),
        }
        for pool in official_pools(path)
    ]
