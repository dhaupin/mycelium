"""Compare the machine class two receipts were measured on.

The regression gates judge latency, QPS, and RSS, and those numbers only mean
something when the baseline and the candidate came from the same class of
machine. Every harness records ``hardware`` in its receipt, but until now no
gate read it, so a baseline generated on a workstation was silently used as the
yardstick for runs on a CI runner.

``cores`` must match exactly and ``ram_gb`` must agree within tolerance. That
separates the runner shapes (2c/8GB, 4c/16GB) from each other and from a
sandbox, which is the distinction that matters. ``cpu`` is reported but never
compared: GitHub's hosted pool rotates CPU models between runs, so an exact
model match would flake on legitimate pairs.

The two harnesses record ``cores`` differently - ``search_perf`` uses
``sched_getaffinity`` and ``stream_scale`` uses ``os.cpu_count`` - so this only
compares receipts from the same harness, which is what the gates do.
"""

from __future__ import annotations

# Wide enough for the same runner shape reporting 7.8 vs 8.0 GB, narrow enough
# to keep the 2c/8GB and 4c/16GB shapes apart.
RAM_TOLERANCE = 0.25


def _shape(hardware) -> tuple[int, float] | None:
    if not isinstance(hardware, dict):
        return None
    cores = hardware.get("cores")
    ram = hardware.get("ram_gb")
    if isinstance(cores, bool) or not isinstance(cores, (int, float)):
        return None
    if isinstance(ram, bool) or not isinstance(ram, (int, float)):
        return None
    if cores <= 0 or ram <= 0:
        return None
    return int(cores), float(ram)


def describe(hardware) -> str:
    shape = _shape(hardware)
    if shape is None:
        return "unrecorded"
    cores, ram = shape
    cpu = hardware.get("cpu") or "unknown cpu"
    return f"{cores} cores, {ram:g} GB, {cpu}"


def mismatch(baseline, candidate) -> str | None:
    """Why the two receipts are from different classes, or None if they agree."""
    left, right = _shape(baseline), _shape(candidate)
    if left is None or right is None:
        return None
    (base_cores, base_ram), (cand_cores, cand_ram) = left, right
    if base_cores != cand_cores:
        return f"cores differ: baseline {base_cores}, candidate {cand_cores}"
    if abs(cand_ram - base_ram) > base_ram * RAM_TOLERANCE:
        return f"ram_gb differs: baseline {base_ram:g}, candidate {cand_ram:g}"
    return None


def summary(baseline, candidate) -> dict:
    return {
        "baseline": describe(baseline),
        "candidate": describe(candidate),
        "comparable": _shape(baseline) is not None and _shape(candidate) is not None,
        "mismatch": mismatch(baseline, candidate),
    }
