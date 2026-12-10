"""
What will need supports, for one way of standing the model on the plate.

A downward-facing surface prints on thin air unless it is steep enough to build on
the layer below. How steep is enough depends on the printer: filament bridges out
to about 45 degrees from the horizontal, resin to about 30. Anything flatter than
that, and not resting on the plate itself, is an **overhang**: the slicer will put
supports under it.

`measure` reports, for an "up" direction in the model's own frame (the plate is
below, square to it):

* the overhanging surface and its area projected onto the plate (the footprint of
  the supports), in mm², and a rough support volume (that footprint times how high
  it is above the plate, which over-counts supports that land on the model below);
* the area resting on the plate (what holds the print down);
* the large flat layers (horizontal faces, facing up or down), which a resin printer
  has to peel off its film in one go;
* the height of the print;
* **islands**: points lower than everything round them, which start in mid-air and
  need a support each however gentle the surface round them.

Nothing here changes the model. The viewport draws the same overhangs itself, from
the same threshold, so this is the measurement the overlay stands for.
"""
from __future__ import annotations

import numpy as np

# Below this many degrees from the horizontal, a surface facing down needs support.
THRESHOLD_DEG = {"fdm": 45.0, "resin": 30.0}
MIN_THRESHOLD_DEG, MAX_THRESHOLD_DEG = 5.0, 85.0
# A face whose highest corner is within this of the lowest point (mm, at least a share
# of the model's size) rests on the plate: it prints in the first layer. The service
# passes the printer's layer height; this is for a printer not chosen.
ON_PLATE_MM = 0.2
ON_PLATE_SHARE = 1e-4
# A face this nearly level (|cos| of its tilt) counts as a flat layer.
FLAT_COS = 0.98
# Exactly at the threshold counts as needing support (the safe side of a tie).
EDGE = 1e-6
# Islands closer together than this (mm) are one support.
ISLAND_MM = 2.0
MAX_ISLANDS = 200


def threshold_for(technology: str, threshold_deg: float = 0.0) -> float:
    """The overhang angle to use: the one given (5 to 85 degrees), or the printer's own."""
    if threshold_deg:
        return float(min(max(float(threshold_deg), MIN_THRESHOLD_DEG), MAX_THRESHOLD_DEG))
    return THRESHOLD_DEG.get(str(technology or "fdm").lower(), THRESHOLD_DEG["fdm"])


def unit(vector) -> np.ndarray:
    v = np.asarray(vector, dtype=np.float64).reshape(3)
    n = float(np.linalg.norm(v))
    if not np.isfinite(n) or n < 1e-12:
        raise ValueError("The up direction must be three numbers, not all zero, such as [0, 0, 1].")
    return v / n


class Faces:
    """What every measurement needs from the mesh, worked out once."""

    def __init__(self, mesh):
        vertices = np.asarray(mesh.vertices, dtype=np.float64)
        finite = np.isfinite(vertices).all(axis=1)
        if not finite.all():
            # A corner that is not a number is put on a good one; its faces weigh nothing.
            vertices = vertices.copy()
            vertices[~finite] = vertices[finite][0] if finite.any() else 0.0
        self.vertices = vertices
        self.faces = np.asarray(mesh.faces, dtype=np.int64)
        corners = self.vertices[self.faces]
        cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        double = np.linalg.norm(cross, axis=1)
        if not finite.all():
            double[~finite[self.faces].all(axis=1)] = 0.0
        self.areas = double / 2
        with np.errstate(invalid="ignore", divide="ignore"):
            self.normals = np.where(double[:, None] > 0, cross / np.where(double > 0, double, 1.0)[:, None], 0.0)
        self.centroids = corners.mean(axis=1)
        self.size = float(np.ptp(self.vertices, axis=0).max()) if len(self.vertices) else 0.0
        self._mesh = mesh
        self._hull = None

    def hull(self):
        """The convex hull (trimesh), or None when there is none (flat or broken)."""
        if self._hull is None:
            try:
                import trimesh

                hull = trimesh.Trimesh(self.vertices, self.faces, process=False).convex_hull
                self._hull = hull if len(hull.vertices) >= 4 else False
            except Exception:                    # noqa: BLE001 - flat or degenerate
                self._hull = False
        return self._hull or None

    def hull_points(self) -> np.ndarray:
        """The points the plate can touch: the convex hull's corners (all corners without one)."""
        hull = self.hull()
        return np.asarray(hull.vertices) if hull is not None else self.vertices


def measure(mesh, up=(0.0, 0.0, 1.0), threshold_deg: float = 45.0, unit_mm: float = 1.0,
            islands: bool = True, faces: Faces | None = None, on_plate_mm: float = ON_PLATE_MM) -> dict:
    """
    The overhangs of `mesh` stood with `up` (model frame) pointing up, at
    `threshold_deg` from the horizontal. `unit_mm`: what one model unit is in mm;
    `on_plate_mm`: how close to the plate a face prints in the first layer (the layer
    height). Returns the numbers described in the module notes, in mm and mm², plus
    "mask" (a bool per face: needs support) and "islands" (up to MAX_ISLANDS points,
    model units, lowest first).
    """
    f = faces if faces is not None else Faces(mesh)
    u = unit(up)
    mm = float(unit_mm)
    nz = f.normals @ u
    height = f.vertices @ u
    low, high = float(height.min()), float(height.max())
    tol = max(float(on_plate_mm) / mm, ON_PLATE_SHARE * f.size)
    top_corner = height[f.faces].max(axis=1) - low     # each face's highest corner above the plate
    on_plate = (top_corner <= tol) & (nz < -FLAT_COS)
    limit = -np.cos(np.radians(threshold_deg))
    mask = (nz < limit + EDGE) & ~on_plate & (f.areas > 0)
    projected = f.areas[mask] * -nz[mask]
    above = f.centroids[mask] @ u - low
    flat = (np.abs(nz) > FLAT_COS) & ~on_plate
    out = {
        "threshold_deg": float(threshold_deg),
        "up": u.round(6).tolist(),
        "faces": int(mask.sum()),
        "area_mm2": float(f.areas[mask].sum() * mm * mm),
        "projected_mm2": float(projected.sum() * mm * mm),
        "support_volume_mm3": float((projected * above).sum() * mm ** 3),
        "contact_mm2": float(f.areas[on_plate].sum() * mm * mm),
        "flat_mm2": float(f.areas[flat].sum() * mm * mm),
        "height_mm": float((high - low) * mm),
        "mask": mask,
    }
    if islands:
        found = find_islands(f, height, low + tol, mm, covered=mask)
        out["islands"] = found[:MAX_ISLANDS]
        out["island_count"] = len(found)
    return out


def find_islands(f: Faces, height: np.ndarray, floor: float, unit_mm: float, covered=None) -> list:
    """
    Points that start a layer in mid-air: lower than every corner they share an edge
    with, above `floor`, and the lowest point of their own piece within about
    ISLAND_MM round them (a bump on a wall is lower than its corners but not than the
    wall below it; another piece beside it holds nothing up). Corners at the same
    place (a seam) count as one. A point on a face in `covered` (a bool per face:
    overhangs already supported) is held up with them and is not counted: an island
    is what the overhangs miss, such as the tip of a steep spike pointing down.
    Grouped within ISLAND_MM, lowest first, as [x, y, z] in model units. Not seen:
    a point buried inside another piece, which a slicer would not support.
    """
    if not len(f.faces):
        return []
    # What does not depend on the way up is worked out once per Faces (the search
    # measures islands for several ways).
    cache = f.__dict__.setdefault("_island_cache", {})
    if "edges" not in cache:
        import trimesh.grouping

        # Corners at the same place are one point, so a seam does not hide a neighbour.
        first, same = trimesh.grouping.unique_rows(f.vertices)
        same = np.asarray(same, dtype=np.int64).reshape(-1)
        tri = same[f.faces]
        a = np.concatenate([tri[:, 0], tri[:, 1], tri[:, 2]])
        b = np.concatenate([tri[:, 1], tri[:, 2], tri[:, 0]])
        keep = a != b
        cache["edges"] = (first, same, tri, a[keep], b[keep])
    first, same, tri, a, b = cache["edges"]
    count = len(first)
    h = np.full(count, np.inf)
    np.minimum.at(h, same, height)
    lowest_near = np.full(count, np.inf)
    np.minimum.at(lowest_near, a, h[b])
    np.minimum.at(lowest_near, b, h[a])
    eps = 1e-9 * max(f.size, 1.0)
    held = np.zeros(count, dtype=bool)
    if covered is not None and np.any(covered):
        held[tri[np.asarray(covered, dtype=bool)].reshape(-1)] = True
    lonely = np.flatnonzero((h < lowest_near - eps) & (h > floor) & np.isfinite(lowest_near) & ~held)
    if not len(lonely):
        return []
    points = f.vertices[first]
    # The lowest point of each piece in each ISLAND_MM cell; a candidate must be the
    # lowest of its piece in its own cell and the 26 round it.
    if "piece" not in cache:
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components

        graph = coo_matrix((np.ones(len(a), dtype=bool), (a, b)), shape=(count, count))
        cache["piece"] = connected_components(graph, directed=False)[1].astype(np.int64)
    piece = cache["piece"]
    grid = cache.get(("grid", unit_mm))
    if grid is None:
        cell = np.floor(points * unit_mm / ISLAND_MM).astype(np.int64)
        cell -= cell.min(axis=0) - 1                      # from 1, so a neighbour at -1 is still >= 0
        span = cell.max(axis=0) + 2
        pieces = int(piece.max()) + 1
        if float(pieces) * float(span.prod()) > 2.0 ** 62:
            grid = ()                                     # a model too large to grid this finely
        else:
            keys = ((piece * span[0] + cell[:, 0]) * span[1] + cell[:, 1]) * span[2] + cell[:, 2]
            order = np.argsort(keys, kind="stable")
            sorted_keys = keys[order]
            starts = np.flatnonzero(np.r_[True, sorted_keys[1:] != sorted_keys[:-1]])
            grid = (cell, span, order, starts, sorted_keys[starts])
        cache[("grid", unit_mm)] = grid
    if not grid:
        return []
    cell, span, order, starts, unique_keys = grid

    def key(c, p):
        return ((p * span[0] + c[:, 0]) * span[1] + c[:, 1]) * span[2] + c[:, 2]
    lowest_in = np.minimum.reduceat(h[order], starts)
    best = np.full(len(lonely), np.inf)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                k = key(cell[lonely] + np.array([dx, dy, dz]), piece[lonely])
                at = np.clip(np.searchsorted(unique_keys, k), 0, len(unique_keys) - 1)
                hit = unique_keys[at] == k
                best[hit] = np.minimum(best[hit], lowest_in[at[hit]])
    lonely = lonely[h[lonely] <= best + eps]
    if not len(lonely):
        return []
    pts = points[lonely][np.argsort(h[lonely], kind="stable")]
    # One per ISLAND_MM cell, the lowest in it.
    group = np.floor(pts * unit_mm / ISLAND_MM).astype(np.int64)
    _, kept = np.unique(group, axis=0, return_index=True)
    return pts[np.sort(kept)].round(4).tolist()
