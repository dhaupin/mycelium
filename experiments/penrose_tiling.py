"""Generate a Penrose tiling and write an interactive viewer.

Run: python -m experiments.penrose_tiling
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from mycelium.geometry.penrose import PHI, penrose_tiling
from mycelium.viz import save_penrose_html

OUT = Path(__file__).resolve().parent / "out"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    tiling = penrose_tiling(radius=34.0)
    elapsed = time.time() - t0

    thick_thin = tiling.thick_thin_ratio()
    stats = {
        "vertices": tiling.n_vertices,
        "edges": len(tiling.edges),
        "rhombi": len(tiling.rhombi),
        "thick_thin_ratio": round(thick_thin, 6),
        "phi": round(PHI, 6),
        "seconds": round(elapsed, 3),
    }
    print(
        f"Penrose tiling: {tiling.n_vertices} vertices, {len(tiling.rhombi)} rhombi, "
        f"thick/thin {thick_thin:.4f} (phi {PHI:.4f}) in {elapsed:.2f}s"
    )
    save_penrose_html(OUT / "penrose.html", tiling, "Penrose tiling (pentagrid)")
    (OUT / "penrose.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(f"wrote {OUT/'penrose.html'}")


if __name__ == "__main__":
    main()
