"""The opt-in symbiont: spend idle cycles on a pinned foray.

A symbiont is a separate, least-privilege forager identity. It never uses the
primary data chain's write secret, never reads the user's collection, and only
runs a pinned, data-only foray. The consent contract is in the arguments:
``share`` is a duty cycle of idle time, ``max_minutes`` is an active-time cap,
and every loop can stop before the next unit.
"""

from __future__ import annotations

import os
import platform
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .colony import add_claims, add_device, add_receipts, empty_colony, load_receipts, merge
from .forage import (
    check_code_pin,
    expand_units,
    load_foray,
    run_foray,
    select_claims,
    shard_id,
    verify_foray,
)
from .gistory import GistoryClient, GistoryError, default_relay, device_id_for, parse_pairing_token

SYMBIONT_SCHEMA = "mycelium-symbiont@1"
DEFAULT_SHARE = 5
DEFAULT_MAX_MINUTES = 30.0
DEFAULT_INTERVAL_SECONDS = 5.0
DEFAULT_CLAIM_MINUTES = 15


class SymbiontError(ValueError):
    """The symbiont cannot run or its consent budget is invalid."""


@dataclass(frozen=True)
class SymbiontConfig:
    foray: Path
    out: Path
    share: int = DEFAULT_SHARE
    max_minutes: float = DEFAULT_MAX_MINUTES
    max_units: int | None = None
    ttl_minutes: int = DEFAULT_CLAIM_MINUTES
    interval_seconds: float = DEFAULT_INTERVAL_SECONDS
    idle_only: bool = True
    publish: bool = True
    require_signature: bool = False
    device: str = ""
    device_name: str = ""

    def __post_init__(self):
        if not 1 <= int(self.share) <= 100:
            raise SymbiontError("share must be between 1 and 100")
        if float(self.max_minutes) <= 0:
            raise SymbiontError("max_minutes must be positive")
        if self.max_units is not None and int(self.max_units) < 1:
            raise SymbiontError("max_units must be positive")
        if int(self.ttl_minutes) < 1:
            raise SymbiontError("ttl_minutes must be positive")
        if float(self.interval_seconds) < 0:
            raise SymbiontError("interval_seconds must not be negative")


@dataclass
class SymbiontReport:
    units: int = 0
    active_seconds: float = 0.0
    receipts: list[dict] = field(default_factory=list)
    claimed: list[str] = field(default_factory=list)
    published: int = 0
    stopped: str = "completed"
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "schema": SYMBIONT_SCHEMA,
            "units": self.units,
            "activeSeconds": round(self.active_seconds, 3),
            "claimed": self.claimed,
            "published": self.published,
            "stopped": self.stopped,
            "errors": self.errors,
            "receipts": self.receipts,
        }


def idle_capacity() -> float:
    """A conservative 0..1 estimate of spare CPU, from the 1-minute load."""
    try:
        cpus = max(1, os.cpu_count() or 1)
        load = os.getloadavg()[0]
        return max(0.0, min(1.0, 1.0 - load / cpus))
    except (AttributeError, OSError):
        return 1.0


def symbiont_device(name: str) -> str:
    """A distinct identity; it must never look like the primary device."""
    return device_id_for(f"symbiont:{name}")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def make_client(
    *,
    relay: str | None,
    token_env: str,
    passphrase_env: str,
    device_id: str,
    device_name: str,
) -> GistoryClient:
    token = os.environ.get(token_env, "")
    if not token:
        raise SymbiontError(f"set {token_env} to a GS1 pairing token for the compute chain")
    passphrase = os.environ.get(passphrase_env, "")
    if not passphrase:
        raise SymbiontError(f"set {passphrase_env} to the compute-chain passphrase")
    pairing = parse_pairing_token(token)
    return GistoryClient(
        relay=relay or default_relay(),
        chain_id=pairing.chain_id,
        write_secret=pairing.write_secret,
        device_id=device_id,
        device_name=device_name,
        passphrase=passphrase,
    )


def _pull_state(client: GistoryClient) -> tuple[dict, int]:
    pulled = client.pull(include_self=True)
    failures = pulled.get("failures") or []
    if failures:
        seq = ", ".join(str(item.get("seq")) for item in failures[:3])
        raise GistoryError(
            f"compute chain has undecryptable blob(s) at seq {seq}; refusing to guess"
        )
    state = empty_colony()
    for record in pulled["records"]:
        state = merge(state, record["data"])
    return state, len(pulled["records"])


def _claim_one(
    client: GistoryClient,
    foray: dict,
    device_id: str,
    ttl_minutes: int,
) -> tuple[dict | None, dict]:
    state, _ = _pull_state(client)
    state = add_device(state, device_id=device_id, name=device_id)
    claims = select_claims(foray, state, device_id, count=1, ttl_minutes=ttl_minutes)
    if not claims:
        return None, state
    claim = claims[0]
    state = add_claims(state, [claim])
    client.push(state)
    return claim, state


def _publish(client: GistoryClient, out: Path) -> int:
    receipts = load_receipts(out)
    if not receipts:
        return 0
    state, _ = _pull_state(client)
    state = add_device(state, device_id=client.device_id, name=client.device_name)
    state = add_receipts(state, receipts)
    client.push(state)
    return len(receipts)


def run_symbiont(
    config: SymbiontConfig,
    *,
    client: GistoryClient | None = None,
    signing_key: str | None = None,
    once: bool = False,
    clock=time.monotonic,
    sleep=time.sleep,
) -> dict:
    foray = load_foray(config.foray)
    check_code_pin(foray)
    if config.publish and client is None:
        raise SymbiontError("publishing needs a compute-chain client")
    if client is not None:
        client.handshake()

    name = config.device_name or f"symbiont-{platform.node()}" or "symbiont"
    device_id = getattr(client, "device_id", "") or config.device or symbiont_device(name)
    out = Path(config.out)
    out.mkdir(parents=True, exist_ok=True)

    report = SymbiontReport()
    started = clock()
    active = 0.0
    seen: set[str] = set()
    try:
        seen.update(receipt["shard"] for receipt in load_receipts(out))
    except (OSError, ValueError):
        pass
    for _ in range(10_000):
        if active >= float(config.max_minutes) * 60:
            report.stopped = "max_minutes"
            break
        if config.max_units is not None and report.units >= int(config.max_units):
            report.stopped = "max_units"
            break
        if config.idle_only and idle_capacity() < 0.5:
            if once:
                report.stopped = "not_idle"
                break
            sleep(config.interval_seconds)
            continue

        unit_started = clock()
        claim = None
        if client is not None:
            claim, _ = _claim_one(client, foray, device_id, config.ttl_minutes)
            if claim is None:
                report.stopped = "no_free_shards"
                break
            sid = claim["shard"]
        else:
            units = expand_units(foray)
            sid = next(
                (shard_id(unit, foray) for unit in units if shard_id(unit, foray) not in seen),
                None,
            )
            if sid is None:
                report.stopped = "no_units"
                break
        seen.add(sid)
        if claim is not None:
            report.claimed.append(sid)

        result = run_foray(
            config.foray,
            out,
            max_units=1,
            device=device_id,
            signing_key=signing_key,
            shards=[sid],
        )
        verified = verify_foray(out, require_signature=config.require_signature)
        if not verified["valid"]:
            report.errors.extend(verified["errors"][:3])
            report.stopped = "verification_failed"
            break
        report.units += 1
        report.receipts.extend(result["receipts"])
        active += clock() - unit_started
        report.active_seconds = active

        if config.publish and client is not None:
            report.published = _publish(client, out)

        if once:
            report.stopped = "once"
            break

        # Duty cycle: active / elapsed never exceeds share / 100.
        desired_elapsed = active / (int(config.share) / 100.0)
        remaining = desired_elapsed - (clock() - started)
        if remaining > 0:
            sleep(max(remaining, float(config.interval_seconds)))

    report.active_seconds = active
    data = report.to_dict()
    data["startedAt"] = _utc_now()
    data["device"] = device_id
    data["share"] = int(config.share)
    data["maxMinutes"] = float(config.max_minutes)
    return data
