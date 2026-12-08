"""Mycelium: 4D-geometry experiments."""

__version__ = "0.1.0"

from .geometry.duoprism import duoprism, polygon_vertices
from .geometry.polytope import Polytope

__all__ = ["Polytope", "duoprism", "polygon_vertices"]
