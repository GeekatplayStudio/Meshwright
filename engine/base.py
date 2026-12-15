"""
Does the model stand on the plate, or only touch it?

A model from an image or text generator rarely has a flat bottom: feet are rounded,
a base is lumpy, a figure leans on one toe. Printed like that the first layer is a
few specks of plastic, which come loose halfway through the print or let the model
rock while the nozzle pushes it. The cure is usually small: cut a sliver off the
bottom so it stands on a flat face (Cut's flat bottom, engine/cut.py).

What is measured, with the model standing as it is (Z up):

* **contact**: the area the first layer prints, the model's cross-section half a
  first layer (0.1 mm) above its lowest point. That is what holds it to the plate,
  flat bottom or not.
* **footprint**: the area of the model's outline seen from above (its convex hull),
  which is how far it could spread on the plate.
* **needed**: enough to hold: MIN_CONTACT_MM2, or NEED_SHARE of the footprint for a
  model too small to have that much.
* Each part on the plate is judged by its own base; a part floating above is not on
  it, and a small loose piece below everything else is said as that (remove it).
* **flatten_mm**: the least to cut off the bottom so the cut face is at least
  `needed`, in steps of STEP_MM, never more than MAX_CUT_MM nor MAX_CUT_SHARE of the
  model's height (more than that changes the model, not just its base). None when no
  such cut is found: then it should be stood another way, or given a plinth.
* **A flat base that is tilted** (a generated figure on a plinth a few degrees off):
  it touches the plate along one edge, often on more than `needed`, and the rest of
  the base prints as a shallow overhang in the air. It counts as uneven when its
  largest flat face, the one the model would rest on, is tilted by MIN_TILT_DEG or
  more and the plate holds less than half of it. The fix is a cut up to where the
  face ends, when that is within the cut allowed, or else a small turn (at most
  LEVEL_MAX_DEG, for a model in one part) that sets the whole face down.

Nothing here changes the model.
"""
from __future__ import annotations

import numpy as np

# A base of this many mm² holds a print (engine/orient_print.py, the same rule).
MIN_CONTACT_MM2 = 25.0
# ...or this share of its outline seen from above, for a model too small to have that
# much (a 10 mm cube stands on 100 mm², so needs 25; a 6 mm rod, 8.5 of its 28).
NEED_SHARE = 0.3
# The first layer, at the height it is printed at: half a 0.2 mm first layer.
FIRST_LAYER_MM = 0.1
# The most a flat cut may take off: this much, and never more than this share of the height.
MAX_CUT_MM = 2.0
MAX_CUT_SHARE = 0.05
STEP_MM = 0.1
MAX_LOCATION_POINTS = 400
# A flat base: faces within FLAT_MM of one plane (planes within FLAT_DEG are one). Tilted by
# less than MIN_TILT_DEG it is level; by more than MAX_TILT_DEG it is a side, not a base.
FLAT_DEG = 2.0
FLAT_MM = 0.2
MIN_TILT_DEG = 0.5
MAX_TILT_DEG = 15.0
# The most Make printable turns a model to level its base: more would show.
LEVEL_MAX_DEG = 5.0
# How many of the planes the model could rest on are looked at, largest first, found
# from the lowest point in each cell of a GRID x GRID net over its underside.
HULL_PLANES = 24
GRID = 128


def _hull_area(points2d: np.ndarray) -> float:
    """The area of the convex hull of 2D points (0 for a line or a point)."""
    if len(points2d) < 3:
        return 0.0
    try:
        from scipy.spatial import ConvexHull

        return float(ConvexHull(points2d).volume)       # in 2D, `volume` is the area
    except Exception:                                    # noqa: BLE001 - all on one line
        return 0.0


def _locate(points: np.ndarray):
    """The viewport's highlight payload (as the diagnostics give it), or None."""
    pts = np.asarray(points, dtype=float).reshape(-1, 3)
    if not len(pts):
        return None
    total = len(pts)
    if total > MAX_LOCATION_POINTS:
        pts = pts[np.linspace(0, total - 1, MAX_LOCATION_POINTS).astype(int)]
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    return {"points": np.round(pts, 3).tolist(), "total": int(total),
            "center": np.round((lo + hi) / 2, 3).tolist(), "extent": round(float(np.linalg.norm(hi - lo)), 3)}


def _used(vertices, faces) -> np.ndarray:
    """Which vertices `faces` use (a mask: far quicker than np.unique on a big model)."""
    mask = np.zeros(len(vertices), dtype=bool)
    mask[faces.ravel()] = True
    return mask


def _flat_base(vertices, faces, low, mm, used_mask):
    """
    The largest flat face the part would rest on if tipped onto it, tilted at most
    MAX_TILT_DEG: {normal, area (mm²), tilt (degrees), rise (mm: how far above the
    lowest point the face ends), level_area (mm²: the largest level face it already
    rests on)}, or None.

    The planes it can rest on are the down-facing facets of the convex hull of its low
    points, whatever its triangles are like. A face belongs to a plane when its corners
    are within FLAT_MM of it and it faces down within MAX_TILT_DEG of the plane (which
    only keeps walls out), so a finely meshed, slightly uneven base counts as one; the
    plane is then fitted to those corners.
    """
    from scipy.spatial import ConvexHull

    points = vertices[used_mask]
    tol = FLAT_MM / mm
    reach = float(np.ptp(points[:, :2], axis=0).max()) * np.tan(np.radians(MAX_TILT_DEG)) + tol
    low_points = points[points[:, 2] <= low + reach]
    # The planes it can rest on depend only on its underside: the lowest point in each
    # cell of a GRID x GRID net over it is enough for the hull, and keeps it quick.
    span = np.maximum(np.ptp(low_points[:, :2], axis=0), 1e-12)
    cell = np.minimum((low_points[:, :2] - low_points[:, :2].min(axis=0)) / span * GRID, GRID - 1).astype(np.int64)
    key = cell[:, 0] * GRID + cell[:, 1]
    order = np.lexsort((low_points[:, 2], key))
    first = np.ones(len(order), dtype=bool)
    first[1:] = key[order[1:]] != key[order[:-1]]
    under = low_points[order[first]]
    try:
        hull = ConvexHull(under, qhull_options="QJ")         # joggled: a level base is all in one plane
    except Exception:                                    # noqa: BLE001 - a flat sheet, too few points
        return None
    cos_max = np.cos(np.radians(MAX_TILT_DEG))
    facing = np.flatnonzero(hull.equations[:, 2] < -cos_max)
    if not len(facing):
        return None
    corners = under[hull.simplices[facing]]
    sizes = np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1)
    # The faces that could be in a base: low, and facing down.
    near = faces[vertices[faces, 2].min(axis=1) <= low + reach]
    tri = vertices[near]
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    double = np.linalg.norm(cross, axis=1)
    keep = (double > 0) & (cross[:, 2] < -cos_max * double)
    tri, cross, double = tri[keep], cross[keep], double[keep]
    if not len(tri):
        return None
    normals = cross / double[:, None]
    best, level_area, tried = None, 0.0, []
    for k in facing[np.argsort(-sizes)][:HULL_PLANES]:
        n0 = hull.equations[k, :3]
        d0 = -hull.equations[k, 3]                       # on the plane n0 . x = d0; the part is below
        if any(float(n0 @ n) > np.cos(np.radians(FLAT_DEG)) and abs(d0 - d) <= tol for n, d in tried):
            continue                                     # a facet of a plane already tried
        tried.append((n0, d0))
        member = (normals @ n0 > cos_max) & ((d0 - tri @ n0).max(axis=1) <= tol)
        if not member.any():
            continue
        area = float(double[member].sum()) / 2 * mm * mm
        corners_in = tri[member].reshape(-1, 3)
        centred = corners_in - corners_in.mean(axis=0)
        normal = np.linalg.svd(centred, full_matrices=False)[2][-1]
        if normal @ n0 < 0:
            normal = -normal
        # Anything beyond a plane tilted at most MAX_TILT_DEG is among the low points.
        if float((low_points @ normal).max()) > float((corners_in @ normal).max()) + tol:
            continue                                     # fitted, something lies beyond it: not a base
        tilt = float(np.degrees(np.arccos(np.clip(-normal[2], -1.0, 1.0))))
        if tilt < MIN_TILT_DEG:
            level_area = max(level_area, area)
            continue
        if best is None or area > best["area"]:
            best = {"normal": normal, "area": area, "tilt": tilt,
                    "rise": (float(corners_in[:, 2].max()) - low) * mm}
    if best is not None:
        best["level_area"] = level_area
    return best


def _turn_down(normal) -> list:
    """The rotation that turns `normal` to point straight down (Rodrigues), as rows."""
    n = np.asarray(normal, dtype=np.float64)
    target = np.array([0.0, 0.0, -1.0])
    axis = np.cross(n, target)
    s, c = float(np.linalg.norm(axis)), float(n @ target)
    if s < 1e-12:
        return np.eye(3).tolist()
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return (np.eye(3) + k + k @ k * ((1 - c) / (s * s))).tolist()


def _part(vertices, faces, low, mm, cap):
    """One part standing on the plate at `low`: its contact, footprint, need and the least cut."""
    from engine import cut as CUT

    used = _used(vertices, faces)
    z = vertices[:, 2]
    height_mm = (float(z[used].max()) - low) * mm
    footprint = _hull_area(vertices[used][:, :2]) * mm * mm
    needed = max(min(MIN_CONTACT_MM2, NEED_SHARE * footprint), 1e-6)
    # Only faces that reach below the highest cut matter to any section here.
    reach = low + max(cap, FIRST_LAYER_MM) / mm
    near = faces[z[faces].min(axis=1) <= reach + 1e-12]

    def area_at(h_mm: float) -> float:
        return CUT.section_area(vertices, near, (0.0, 0.0, low + h_mm / mm), (0.0, 0.0, 1.0)) * mm * mm

    contact = area_at(min(FIRST_LAYER_MM, height_mm / 2)) if height_mm > 0 else 0.0
    flatten, after = None, None
    # A tilted flat base: only for a model that touches on under half its outline (nothing
    # bigger could be under it), and only a base that is a real share of the outline, not
    # one facet of a ball, on a model that does not already rest on a level face enough.
    flat = _flat_base(vertices, faces, low, mm, used) if 0 < height_mm and contact < 0.5 * footprint else None
    if flat is not None and contact < 0.5 * flat["area"] and flat["area"] >= max(needed, NEED_SHARE * footprint) \
            and flat["level_area"] < needed:
        # A flat base, tilted: level it by cutting up to where the face ends, if that is allowed.
        h = max(2 * STEP_MM, round(float(np.ceil(flat["rise"] / STEP_MM - 1e-9)) * STEP_MM, 4))
        if h <= cap + 1e-9:
            flatten, after = h, area_at(h)
        return {"contact": contact, "footprint": footprint, "needed": needed, "uneven": True,
                "flatten": flatten, "after": after, "height_mm": height_mm, "tilt": flat["tilt"],
                "flat_area": flat["area"], "normal": flat["normal"],
                "score": min(contact / needed, contact / flat["area"])}
    if contact < needed:
        steps = int(np.floor(cap / STEP_MM + 1e-9))
        for k in range(2, steps + 1):                    # 0.2 mm first: a cut thinner than a layer does nothing
            h = round(k * STEP_MM, 4)
            area = area_at(h)
            if area >= needed:
                flatten, after = h, area
                break
    return {"contact": contact, "footprint": footprint, "needed": needed, "uneven": contact < needed,
            "flatten": flatten, "after": after, "height_mm": height_mm, "tilt": None, "score": contact / needed}


def measure(mesh, unit_mm: float = 1.0, groups=None) -> dict:
    """
    How `mesh` (model units, Z up; `unit_mm` millimetres in one unit) stands on the
    plate: contact_mm2, footprint_mm2, needed_mm2, uneven, flatten_mm (mm, or None),
    contact_after_mm2 (the cut face's area, or None), max_cut_mm, height_mm, parts (how
    many parts stand on the plate), loose (the lowest point is a small loose piece below
    the rest), and location (the points that touch the plate, for the viewport).
    tilt_deg: how far the worst part's flat base is tilted, when that is why it is
    uneven (else None), with base_mm2 its area; level_matrix: when no cut is enough and
    the model is one part tilted at most LEVEL_MAX_DEG, the rotation (3x3 rows) that
    sets the whole face down (MeshService.rotate), else None.

    `groups`: the model's parts (lists of face numbers, MeshService._parts). Each part
    that reaches the plate is measured on its own, so parts laid out side by side are
    each judged by their own base, and the figures said are the worst part's; one cut
    height serves them all. A part floating above the plate is not on it.
    """
    mm = float(unit_mm)
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    if not len(faces) or mm <= 0:
        raise ValueError("There is no model to measure.")
    z = vertices[:, 2]
    low, high = float(z.min()), float(z.max())
    height_mm = (high - low) * mm
    parts = [faces[np.asarray(g, dtype=np.int64)] for g in groups if len(g)] if groups is not None and len(groups) > 1 \
        else [faces]
    on_plate = [f for f in parts if float(z[f].min()) <= low + FIRST_LAYER_MM / mm + 1e-12]
    tallest = max((float(z[f].max()) - low) * mm for f in on_plate)
    # A speck below everything else: the parts on the plate are a sliver of the model's height.
    loose = len(on_plate) < len(parts) and tallest < min(3.0, 0.1 * height_mm)
    cap = min(MAX_CUT_MM, MAX_CUT_SHARE * min((float(z[f].max()) - low) * mm for f in on_plate)) if not loose \
        else 0.0
    measured = [_part(vertices, f, low, mm, cap) for f in on_plate]
    uneven = [m for m in measured if m["uneven"]] if not loose else measured
    worst = min(uneven or measured, key=lambda m: m["score"])
    flatten = None
    if uneven and not loose and all(m["flatten"] is not None for m in uneven):
        flatten = max(m["flatten"] for m in uneven)
    after = None
    if flatten is not None:
        after = min(m["after"] for m in uneven if m["flatten"] == flatten)
    touching = vertices[z <= low + FIRST_LAYER_MM / mm]
    tilt = worst.get("tilt") if uneven and not loose else None
    level = None
    # Compared as said ("5°"), so what is said and what is done agree.
    if tilt is not None and flatten is None and len(parts) == 1 and round(tilt, 1) <= LEVEL_MAX_DEG:
        level = _turn_down(worst["normal"])
    return {
        "contact_mm2": round(worst["contact"], 2),
        "footprint_mm2": round(worst["footprint"], 1),
        "needed_mm2": round(worst["needed"], 2),
        "uneven": bool(uneven),
        "flatten_mm": flatten,
        "contact_after_mm2": round(after, 1) if after is not None else None,
        "max_cut_mm": round(cap, 2),
        "height_mm": round(height_mm, 2),
        "parts": len(on_plate),
        "loose": bool(loose),
        "gap_mm": round(tallest, 2) if loose else None,
        "tilt_deg": round(tilt, 1) if tilt is not None else None,
        "base_mm2": round(worst["flat_area"], 0) if tilt is not None else None,
        "level_matrix": level,
        "location": _locate(touching),
    }


def words(base: dict) -> str:
    """One sentence on how the model stands, for the report and the alert."""
    contact = base["contact_mm2"]
    area = f"{contact:.1f} mm²" if contact < 10 else f"{contact:.0f} mm²"
    if base.get("loose"):
        return (f"Its lowest point is a small loose piece, {base['gap_mm']:g} mm tall, below the rest of the model, "
                "which would print on its own and leave the rest in the air. Remove it under Pieces, then check "
                "again.")
    many = base.get("parts", 1) > 1
    it = "One of its parts" if many and base["uneven"] else "Each part" if many else "It"
    if not base["uneven"]:
        return (f"{it} stands on {area} of the plate or more, enough to hold it." if many
                else f"It stands on {area} of the plate, enough to hold it.")
    if base.get("tilt_deg") is not None:
        lead = (f"{it} stands on a flat base of {base['base_mm2']:.0f} mm² that is tilted by {base['tilt_deg']:g}°, "
                f"so it touches the plate on one side ({area}) and the rest of the base prints in the air.")
        if base["flatten_mm"] is not None:
            return (f"{lead} Cutting {base['flatten_mm']:g} mm off the bottom would level it, on "
                    f"{base['contact_after_mm2']:.0f} mm².")
        if base.get("level_matrix") is not None:
            return f"{lead} Turning it {base['tilt_deg']:g}° would set the whole base down on the plate."
        return f"{lead} Stand it on that face (Stand for printing), or give it a plinth."
    if base["max_cut_mm"] < 2 * STEP_MM:
        return (f"{it} touches the plate on only {area}, so it may come loose or rock while it prints. It is too "
                "small to cut a flat base off: stand it another way (Stand for printing), or give it a plinth.")
    if base["flatten_mm"] is not None:
        return (f"{it} touches the plate on only {area}, so it may come loose or rock while it prints. "
                f"Cutting {base['flatten_mm']:g} mm off the bottom would give it a flat base of "
                f"{base['contact_after_mm2']:.0f} mm².")
    return (f"{it} touches the plate on only {area}, so it may come loose or rock while it prints, and a flat "
            f"cut of up to {base['max_cut_mm']:g} mm would not give it enough to stand on. Stand it another "
            "way (Stand for printing), or give it a plinth.")
