"""EFI: typed functions served by sidecars, not arbitrary code evaluation."""

from __future__ import annotations

import numpy as np

from .contract import EfiFunction, EfiRegistry, SrvError, SrvFunction, SrvRegistry


def _echo(args):
    return dict(args)


def _l2_topk(args):
    query = np.asarray(args["query"], dtype=np.float64)
    rows = np.asarray(args["rows"], dtype=np.float64)
    k = int(args.get("k", 5))
    if query.ndim != 1 or rows.ndim != 2 or rows.shape[1] != query.shape[0]:
        raise ValueError("rows must be N x D and query must be D")
    if k < 1 or k > rows.shape[0]:
        raise ValueError("k must be between 1 and the row count")
    distances = np.sum((rows - query) ** 2, axis=1)
    order = np.argsort(distances, kind="stable")[:k]
    return {
        "indices": [int(index) for index in order],
        "distances": [float(distances[index]) for index in order],
    }


def _count(args, backend):
    kwargs = {
        name: args[name]
        for name in ("where", "prefix", "after", "before", "collection")
        if name in args
    }
    return {"count": backend.count(**kwargs)}


def _stats(args, backend):
    return backend.stats()


def builtin_registry(backend=None) -> SrvRegistry:
    registry = SrvRegistry()
    registry.register(
        EfiFunction(
            "echo",
            "Return the arguments unchanged.",
            _echo,
            {"type": "object"},
            {"type": "object"},
        )
    )
    registry.register(
        EfiFunction(
            "l2_topk",
            "Return stable top-k squared L2 matches for a query and rows.",
            _l2_topk,
            {
                "type": "object",
                "required": ["query", "rows"],
                "properties": {
                    "query": {"type": "array", "items": {"type": "number"}},
                    "rows": {"type": "array", "items": {"type": "array"}},
                    "k": {"type": "integer", "minimum": 1},
                },
            },
            {
                "type": "object",
                "properties": {
                    "indices": {"type": "array", "items": {"type": "integer"}},
                    "distances": {"type": "array", "items": {"type": "number"}},
                },
            },
        )
    )
    if backend is not None:
        registry.register(
            EfiFunction(
                "store_stats",
                "Return the sidecar store statistics.",
                lambda args: _stats(args, backend),
                {"type": "object"},
                {"type": "object"},
            )
        )
        registry.register(
            EfiFunction(
                "count",
                "Count matching records in the sidecar store.",
                lambda args: _count(args, backend),
                {"type": "object"},
                {"type": "object", "properties": {"count": {"type": "integer"}}},
            )
        )
    return registry


__all__ = [
    "EfiFunction",
    "EfiRegistry",
    "SrvError",
    "SrvFunction",
    "SrvRegistry",
    "builtin_registry",
]
