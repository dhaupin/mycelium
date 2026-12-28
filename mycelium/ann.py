"""Optional approximate search: an IVF index over MyceliumDB vectors.

Exact search stays the default. This module adds an inverted-file index that
narrows the scan to the lists nearest the query, trading recall for speed on
large collections. numpy only; no new dependency.
"""

import numpy as np

CHUNK = 4096


def _assign(vectors, centroids):
    out = np.empty(len(vectors), dtype=np.int64)
    for start in range(0, len(vectors), CHUNK):
        chunk = vectors[start : start + CHUNK]
        distance = ((chunk[:, None, :] - centroids[None, :, :]) ** 2).sum(2)
        out[start : start + len(chunk)] = distance.argmin(1)
    return out


def _kmeans(vectors, k, seed, iterations):
    rng = np.random.default_rng(seed)
    count = len(vectors)
    centroids = [vectors[int(rng.integers(count))]]
    nearest = ((vectors - centroids[0]) ** 2).sum(1)
    for _ in range(1, k):
        total = float(nearest.sum())
        index = (
            int(rng.choice(count, p=nearest / total))
            if total > 0
            else int(rng.integers(count))
        )
        centroids.append(vectors[index])
        nearest = np.minimum(nearest, ((vectors - centroids[-1]) ** 2).sum(1))
    centroids = np.array(centroids)
    for _ in range(iterations):
        assignment = _assign(vectors, centroids)
        moved = np.array(
            [
                vectors[assignment == slot].mean(0)
                if np.any(assignment == slot)
                else centroids[slot]
                for slot in range(k)
            ]
        )
        if np.allclose(moved, centroids):
            break
        centroids = moved
    return centroids


class IvfIndex:
    """A coarse-quantizer inverted file over a fixed set of vectors."""

    def __init__(self, vectors, nlist=64, nprobe=8, seed=7, iterations=12):
        vectors = np.asarray(vectors, dtype=np.float64)
        if vectors.ndim != 2 or not len(vectors):
            raise ValueError("vectors must be a non-empty (N, dim) array")
        self.vectors = vectors
        self.nlist = max(1, min(int(nlist), len(vectors)))
        self.nprobe = max(1, min(int(nprobe), self.nlist))
        self.centroids = _kmeans(vectors, self.nlist, seed, iterations)
        assignment = _assign(vectors, self.centroids)
        self.lists = [
            np.flatnonzero(assignment == slot) for slot in range(self.nlist)
        ]
        self.keys = None

    @classmethod
    def from_db(cls, db, nlist=64, nprobe=8, seed=7, iterations=12):
        count = len(db)
        if not count:
            raise ValueError("the database is empty")
        page = db.scan(limit=count, include_vectors=True)
        vectors = np.array([item.vector for item in page.items], dtype=np.float64)
        index = cls(vectors, nlist=nlist, nprobe=nprobe, seed=seed, iterations=iterations)
        index.keys = [item.key for item in page.items]
        return index

    def search(self, query, k=10, nprobe=None):
        """Return ``[(row_index, squared_l2), ...]`` best-first."""
        if isinstance(k, bool) or not isinstance(k, int) or k < 0:
            raise ValueError("k must be a non-negative integer")
        if nprobe is not None and (
            isinstance(nprobe, bool) or not isinstance(nprobe, int)
        ):
            raise ValueError("nprobe must be an integer or None")
        probe = self.nprobe if nprobe is None else max(1, min(nprobe, self.nlist))
        query = np.asarray(query, dtype=np.float64)
        coarse = ((self.centroids - query) ** 2).sum(1)
        closest = np.argsort(coarse)[:probe]
        candidates = np.concatenate([self.lists[slot] for slot in closest])
        if candidates.size == 0:
            return []
        distance = ((self.vectors[candidates] - query) ** 2).sum(1)
        order = np.argsort(distance)[:k]
        return [(int(candidates[item]), float(distance[item])) for item in order]

    def search_keys(self, query, k=10, nprobe=None):
        if self.keys is None:
            raise ValueError("this index has no keys; build it with from_db")
        return [
            (self.keys[row], distance)
            for row, distance in self.search(query, k, nprobe)
        ]


__all__ = ["IvfIndex"]
