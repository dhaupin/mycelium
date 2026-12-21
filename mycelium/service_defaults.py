"""Automatic tuning defaults for the HTTP query service.

A service runs one query per request thread. Without a concurrency cap, each
native scan starts one Rayon worker per CPU and concurrent requests
oversubscribe the host. A fine IVF profile also spends latency on more probes
and candidates than the service recall target needs. These helpers scale the
native pool with request concurrency and cap IVF settings to the measured
service profile. Explicit options always win, and a single-request service
keeps its stored quality settings.
"""

from __future__ import annotations

import os

AUTO_NPROBE_DIVISOR = 20
AUTO_NPROBE_FLOOR = 4
AUTO_CANDIDATES_FLOOR = 150


def auto_native_threads(
    max_concurrent: int | None,
    *,
    workers: int = 1,
    cpu_count: int | None = None,
) -> int | None:
    """Return the native scan thread count, or None to keep the default.

    ``None`` means an unbounded request cap: one thread per query is the only
    safe choice. One concurrent request keeps the native default so a single
    client still gets every core. Replicas multiply the request concurrency
    because each worker has its own request cap.
    """
    if max_concurrent == 1:
        return None
    if max_concurrent is None:
        return 1
    if max_concurrent < 1:
        raise ValueError("max_concurrent must be a positive integer or None")
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ValueError("workers must be a positive integer")
    cpus = os.cpu_count() if cpu_count is None else cpu_count
    if not isinstance(cpus, int) or isinstance(cpus, bool) or cpus < 1:
        cpus = 1
    return max(1, cpus // (max_concurrent * workers))


def apply_index_defaults(
    db,
    *,
    max_concurrent: int | None = None,
    workers: int = 1,
    nprobe: int | None = None,
    candidates: int | None = None,
    service_defaults: bool = True,
) -> dict | None:
    """Apply explicit overrides and automatic service caps to an opened DB.

    Automatic tuning runs only when ``service_defaults`` is true and the
    service allows more than one concurrent request. It caps IVF ``nprobe`` at
    ``max(4, round(nlist / 20))`` and halves ``candidates`` down to a floor of
    150. Explicit ``nprobe``/``candidates`` values are always applied, even at
    concurrency one or with automatic defaults disabled.
    """
    store = getattr(db, "store", db)
    automatic = bool(service_defaults) and max_concurrent != 1
    if nprobe is None and candidates is None and not automatic:
        return None
    index_name = getattr(store, "index_name", None)
    if (
        automatic
        and nprobe is None
        and candidates is None
        and index_name in ("flat", "graph")
    ):
        return None
    store._ensure_index()
    index = getattr(store, "_index", None)
    if index is None:
        return None
    if nprobe is not None:
        index.nprobe = nprobe
    elif automatic and hasattr(index, "nprobe"):
        nlist = getattr(index, "nlist", None)
        stored = getattr(index, "nprobe", None)
        if (
            isinstance(nlist, int)
            and not isinstance(nlist, bool)
            and nlist > 0
            and isinstance(stored, int)
            and not isinstance(stored, bool)
            and stored > 0
        ):
            cap = max(AUTO_NPROBE_FLOOR, round(nlist / AUTO_NPROBE_DIVISOR))
            index.nprobe = min(stored, cap)
    if candidates is not None:
        index.candidates = candidates
    elif automatic and hasattr(index, "candidates"):
        stored = getattr(index, "candidates", None)
        if (
            isinstance(stored, int)
            and not isinstance(stored, bool)
            and stored > 0
        ):
            target = max(AUTO_CANDIDATES_FLOOR, stored // 2)
            index.candidates = min(stored, target)
    return {
        "nprobe": getattr(index, "nprobe", None),
        "candidates": getattr(index, "candidates", None),
    }
