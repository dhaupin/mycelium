"""Mycelium: 4D-geometry experiments."""

from .geometry.duoprism import duoprism, polygon_vertices
from .geometry.polytope import Polytope

__all__ = ["Polytope", "duoprism", "polygon_vertices"]
