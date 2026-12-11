"""Mycelium: compact, portable vector storage on D4/E8 lattices."""

__version__ = "0.1.0"

from .db import BatchResult, GetItem, MyceliumDB, ScanItem, ScanPage
from .geometry.duoprism import duoprism, polygon_vertices
from .jsonutil import PayloadNotJSONError
from .geometry.polytope import Polytope
from .store.kv import MyceliumKV
from .store.lane_spec import LaneSpec
from .store.locking import DatabaseLockedError

__all__ = [
    "MyceliumDB",
    "MyceliumKV",
    "BatchResult",
    "GetItem",
    "ScanItem",
    "ScanPage",
    "LaneSpec",
    "DatabaseLockedError",
    "PayloadNotJSONError",
    "Polytope",
    "duoprism",
    "polygon_vertices",
    "__version__",
]
