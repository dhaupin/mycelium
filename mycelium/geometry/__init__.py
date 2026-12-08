"""4D geometry primitives."""

from .duoprism import duoprism, polygon_vertices
from .polytope import Polytope

__all__ = ["Polytope", "duoprism", "polygon_vertices"]
