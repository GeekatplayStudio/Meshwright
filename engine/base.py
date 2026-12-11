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


def _part(vertices, faces, low, mm, cap):
    """One part standing on the plate at `low`: its contact, footprint, need and the least cut."""
    from engine import cut as CUT

    used = np.unique(faces)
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
    if contact < needed:
        steps = int(np.floor(cap / STEP_MM + 1e-9))
        for k in range(2, steps + 1):                    # 0.2 mm first: a cut thinner than a layer does nothing
            h = round(k * STEP_MM, 4)
            area = area_at(h)
            if area >= needed:
                flatten, after = h, area
                break
    return {"contact": contact, "footprint": footprint, "needed": needed, "uneven": contact < needed,
            "flatten": flatten, "after": after, "height_mm": height_mm}


def measure(mesh, unit_mm: float = 1.0, groups=None) -> dict:
    """
    How `mesh` (model units, Z up; `unit_mm` millimetres in one unit) stands on the
    plate: contact_mm2, footprint_mm2, needed_mm2, uneven, flatten_mm (mm, or None),
    contact_after_mm2 (the cut face's area, or None), max_cut_mm, height_mm, parts (how
    many parts stand on the plate), loose (the lowest point is a small loose piece below
    the rest), and location (the points that touch the plate, for the viewport).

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
    worst = min(uneven or measured, key=lambda m: m["contact"] / m["needed"])
    flatten = None
    if uneven and not loose and all(m["flatten"] is not None for m in uneven):
        flatten = max(m["flatten"] for m in uneven)
    after = None
    if flatten is not None:
        after = min(m["after"] for m in uneven if m["flatten"] == flatten)
    touching = vertices[z <= low + FIRST_LAYER_MM / mm]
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
