"""
Which way up to print a model: three good ways to stand it, each with its numbers.

Turning a model about the vertical changes nothing that matters to the print, so a
way of standing it is just which of its own directions points up. Directions tried:

* the six faces of its box (±X, ±Y, ±Z: every one of the 24 square-on turns is one
  of these, turned about the vertical),
* each large flat face of its convex hull laid on the plate (what a person would try
  first: stand it on its base, its back, a cut face),
* an even spread over the sphere between them, so nothing in between is missed.

Each is measured as `overhang.measure` would measure it, on the whole model or, past
SAMPLE_FACES faces, on an evenly spread sample of them, to rank them; the few best
and the six square-on turns are then measured on every face before anything is
chosen. Three are offered, each for a reason:

* **Fewest supports**: the least area to support (the supports' footprint on the
  plate, what the person is shown), so never more than the best square-on turn;
* **Balanced**: supports and print height together (a shorter print is a quicker
  one), at least ANGLE_APART from the first;
* **Steadiest** (filament: the most area on the plate, among those needing at most
  STEADY_SLACK times the fewest supports) or **Gentlest layers** (resin: the least
  flat area to peel off the film at once, likewise), apart from both.

Something must hold the print on the plate: a face of its own (at least
MIN_CONTACT_MM2 on it, or a quarter of the most any way has) or as much support in
its lowest BASE_MM. A way
balanced on an edge with every surface just steep enough needs none on paper and
falls over in practice, so it is offered only if nothing else is left. Steadiest must
stand on a face. Ways taller than the printer can build are left out when it is
known.

Nothing here changes the model: picking one is the service's turn, one Undo step.
"""
from __future__ import annotations

import numpy as np

from engine import overhang as OH

SAMPLE_FACES = 250_000
SPHERE_POINTS = 120
HULL_FACES = 40
# Ways of standing it closer than this (degrees) are the same way.
ANGLE_APART = 20.0
STEADY_SLACK = 1.5
# How much print height counts against support area in Balanced.
HEIGHT_WEIGHT = 0.5
# The best this many by the sampled ranking are measured on every face.
EXACT = 8
# Standing on a face: at least this much on the plate (mm²), or a quarter of the most
# any way up has, whichever is less.
MIN_CONTACT_MM2 = 25.0
# Supports under the lowest this many mm hold the print on the plate.
BASE_MM = 2.0
CHUNK = 16
TWIN_MM2 = 1.0           # two ways whose areas differ by under this (plus 2%) come to the same
TWIN_MM = 0.5            # ... and heights by under this


def _sphere(n: int) -> np.ndarray:
    """`n` directions spread evenly over the sphere (a Fibonacci lattice)."""
    i = np.arange(n) + 0.5
    z = 1 - 2 * i / n
    r = np.sqrt(np.clip(1 - z * z, 0, 1))
    angle = np.pi * (3 - np.sqrt(5)) * i
    return np.column_stack([r * np.cos(angle), r * np.sin(angle), z])


def _hull_downs(f: OH.Faces, count: int) -> np.ndarray:
    """Up directions that lay the largest flat faces of the convex hull on the plate."""
    try:
        hull = f.hull()
        if hull is None:
            return np.zeros((0, 3))
        areas = np.asarray(hull.facets_area) if len(hull.facets) else np.zeros(0)
        normals = np.asarray(hull.facets_normal) if len(hull.facets) else np.zeros((0, 3))
        # Single triangles of the hull that are no facet are faces too.
        lone = np.setdiff1d(np.arange(len(hull.faces)),
                            np.concatenate(hull.facets) if len(hull.facets) else np.zeros(0, dtype=np.int64))
        areas = np.concatenate([areas, hull.area_faces[lone]])
        normals = np.concatenate([normals, hull.face_normals[lone]])
        order = np.argsort(-areas)[:count]
        return -normals[order]
    except Exception:                            # noqa: BLE001 - a flat or broken hull: no such candidates
        return np.zeros((0, 3))


def candidates(f: OH.Faces, current_up=(0.0, 0.0, 1.0)) -> np.ndarray:
    """Every up direction tried (unit rows), the current one first, then the six axes."""
    axes = np.vstack([np.eye(3), -np.eye(3)])
    dirs = np.vstack([OH.unit(current_up)[None], axes, _hull_downs(f, HULL_FACES), _sphere(SPHERE_POINTS)])
    dirs = dirs[np.linalg.norm(dirs, axis=1) > 1e-9]
    dirs = dirs / np.linalg.norm(dirs, axis=1, keepdims=True)
    # Drop near-repeats (keeping the first, so the current way and the axes stay).
    kept = []
    for d in dirs:
        if not kept or (np.asarray(kept) @ d).max() < np.cos(np.radians(1.0)):
            kept.append(d)
    return np.asarray(kept)


def _sample(f: OH.Faces, limit: int):
    """Rows of every face, or of an even spread of `limit` of them, and the area scale."""
    n = len(f.areas)
    if n <= limit:
        return np.arange(n), 1.0
    pick = np.linspace(0, n - 1, limit).astype(np.int64)
    return pick, float(f.areas.sum() / max(f.areas[pick].sum(), 1e-300))


def score(f: OH.Faces, dirs: np.ndarray, threshold_deg: float, unit_mm: float = 1.0,
          on_plate_mm: float = OH.ON_PLATE_MM) -> dict:
    """
    Overhang footprint, support volume, height, area on the plate and flat area for
    each direction in `dirs`, in mm units, measured as `overhang.measure` measures
    them on a sample of the faces. Arrays, one value per direction.
    """
    pick, scale = _sample(f, SAMPLE_FACES)
    hull = f.hull_points()
    mm = float(unit_mm)
    tol = max(float(on_plate_mm) / mm, OH.ON_PLATE_SHARE * f.size)
    limit = -np.cos(np.radians(threshold_deg))
    k = len(dirs)
    out = {key: np.zeros(k) for key in ("support_volume_mm3", "projected_mm2", "height_mm", "contact_mm2",
                                        "flat_mm2", "base_mm2")}
    base = BASE_MM / mm
    n32 = f.normals[pick].astype(np.float32)
    c32 = f.centroids[pick].astype(np.float32)
    corners = f.vertices[f.faces[pick]].astype(np.float32)        # sample x 3 x 3
    a32 = f.areas[pick].astype(np.float32)
    for start in range(0, k, CHUNK):
        d = dirs[start:start + CHUNK]
        d32 = d.T.astype(np.float32)
        nz = n32 @ d32                                     # faces x directions
        lift = hull @ d.T
        low, high = lift.min(axis=0), lift.max(axis=0)
        low32 = low.astype(np.float32)
        above = c32 @ d32 - low32
        top = np.maximum(np.maximum(corners[:, 0] @ d32, corners[:, 1] @ d32), corners[:, 2] @ d32) - low32
        on_plate = (nz < -OH.FLAT_COS) & (top <= tol)
        over = (nz < limit + OH.EDGE) & ~on_plate & (a32[:, None] > 0)
        foot = np.where(over, a32[:, None] * -nz, 0.0)
        rows = slice(start, start + len(d))
        out["projected_mm2"][rows] = foot.sum(axis=0) * scale * mm * mm
        out["base_mm2"][rows] = np.where(above <= base, foot, 0.0).sum(axis=0) * scale * mm * mm
        out["support_volume_mm3"][rows] = (foot * above).sum(axis=0) * scale * mm ** 3
        out["contact_mm2"][rows] = (a32[:, None] * on_plate).sum(axis=0) * scale * mm * mm
        out["flat_mm2"][rows] = (a32[:, None] * ((np.abs(nz) > OH.FLAT_COS) & ~on_plate)).sum(
            axis=0) * scale * mm * mm
        out["height_mm"][rows] = (high - low) * mm
    return out


def turn_to(up) -> np.ndarray:
    """The smallest rotation that turns the model's `up` direction to +Z (3 x 3)."""
    u = OH.unit(up)
    z = np.array([0.0, 0.0, 1.0])
    c = float(u @ z)
    if c > 1 - 1e-12:
        return np.eye(3)
    if c < -1 + 1e-12:
        return np.diag([1.0, -1.0, -1.0])                 # half a turn about X
    axis = np.cross(u, z)
    s = float(np.linalg.norm(axis))
    k = axis / s
    kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + s * kx + (1 - c) * (kx @ kx)


def _apart(chosen, d) -> bool:
    return all(float(np.dot(c, d)) < np.cos(np.radians(ANGLE_APART)) for c in chosen)


def _close(a: float, b: float, slack: float) -> bool:
    return abs(a - b) <= 0.02 * max(abs(a), abs(b)) + slack


def _twin(s: dict, i: int, j: int) -> bool:
    """Ways i and j come to the same numbers (a symmetric model's mirror-image sides)."""
    return (_close(s["projected_mm2"][i], s["projected_mm2"][j], TWIN_MM2)
            and _close(s["height_mm"][i], s["height_mm"][j], TWIN_MM)
            and _close(s["contact_mm2"][i], s["contact_mm2"][j], TWIN_MM2))


def best(mesh, technology: str = "fdm", threshold_deg: float = 0.0, unit_mm: float = 1.0,
         current_up=(0.0, 0.0, 1.0), on_plate_mm: float = OH.ON_PLATE_MM, max_height_mm: float = 0.0) -> dict:
    """
    The ways to stand `mesh` (see the module notes; three, or fewer when no third
    stands on a face), each measured on every face: {"options": [{"reason", "up",
    "matrix", "current", <overhang.measure numbers>, "islands"...}], "current": the
    way it stands now, measured the same, "threshold_deg", "tried"}. `max_height_mm`
    (0: unknown) leaves out ways taller than the printer builds.
    """
    technology = str(technology or "fdm").lower()
    threshold = OH.threshold_for(technology, threshold_deg)
    f = OH.Faces(mesh)
    dirs = candidates(f, current_up)
    s = score(f, dirs, threshold, unit_mm, on_plate_mm)
    # The few best by the sample, and the six square-on turns, measured on every face.
    exact = set(np.argsort(s["projected_mm2"], kind="stable")[:EXACT].tolist()) | set(np.flatnonzero(np.abs(dirs).max(axis=1) > 1 - 1e-9).tolist())
    exact |= set(np.argsort(s["projected_mm2"] / max(float(s["projected_mm2"].max()), 1e-12)
                            + HEIGHT_WEIGHT * s["height_mm"] / max(float(s["height_mm"].max()), 1e-12),
                            kind="stable")[:EXACT].tolist())
    exact.add(0)                             # the way it stands now: candidates() puts it first
    measured = set()

    def remeasure(indices):
        for i in sorted(set(indices) - measured):
            m = OH.measure(mesh, dirs[i], threshold, unit_mm, islands=False, faces=f, on_plate_mm=on_plate_mm)
            for key in ("projected_mm2", "support_volume_mm3", "contact_mm2", "flat_mm2", "height_mm"):
                s[key][i] = m[key]
            measured.add(i)

    def choose():
        """The ways offered, by the numbers as they stand (sampled, or exact where measured)."""
        area, height, contact = s["projected_mm2"], s["height_mm"], s["contact_mm2"]
        usable = np.ones(len(dirs), dtype=bool)
        if max_height_mm and (height <= max_height_mm + 1e-6).any():
            usable &= height <= max_height_mm + 1e-6
        # Something must hold it on the plate: a face of its own, or supports. A way balanced
        # on an edge or a point with every surface just steep enough needs no supports on
        # paper and falls over in practice. Steadiest must stand on a face.
        floor = min(MIN_CONTACT_MM2, 0.25 * float(contact[usable].max()))
        holds = (contact >= floor) | (s["base_mm2"] >= max(floor, 1e-9))
        held = usable & holds
        if held.any():
            usable = held
        chosen, reasons = [], []

        def take(index, reason):
            chosen.append(dirs[index])
            reasons.append((int(index), reason))

        def new(i) -> bool:
            """Far enough from the ways already chosen, and not the same numbers as one."""
            return _apart(chosen, dirs[i]) and not any(_twin(s, i, j) for j, _ in reasons)

        pool = np.flatnonzero(usable)
        fewest = pool[np.lexsort((height[pool], s["support_volume_mm3"][pool], area[pool]))[0]]
        take(fewest, "fewest_supports")
        worst = max(float(area[pool].max()), 1e-12)
        tallest = max(float(height[pool].max()), 1e-12)
        balanced = area / worst + HEIGHT_WEIGHT * height / tallest
        # Balanced trades a little support for a shorter print, so it must be shorter than
        # the fewest (otherwise the fewest beats it on both), and, when the way it stands
        # now holds, better than that on one count at least.
        now_holds = bool(holds[0])
        for i in pool[np.argsort(balanced[pool], kind="stable")]:
            if height[i] >= height[fewest] - TWIN_MM:
                continue
            if now_holds and area[i] >= area[0] - TWIN_MM2 and height[i] >= height[0] - TWIN_MM:
                continue
            if new(i):
                take(i, "balanced")
                break
        third = "gentlest_layers" if technology == "resin" else "steadiest"
        # Within half as much again as the fewest, or a tenth of the worst when the fewest is none.
        near_best = area <= STEADY_SLACK * float(area[fewest]) + 0.1 * worst
        key = s["flat_mm2"] if technology == "resin" else -contact
        # And it must beat every way already offered at its own count.
        better = (s["flat_mm2"] < 0.9 * min(s["flat_mm2"][j] for j, _ in reasons) if technology == "resin"
                  else contact > 1.1 * max(contact[j] for j, _ in reasons))
        for i in pool[np.lexsort((area[pool], key[pool]))]:
            if near_best[i] and better[i] and contact[i] >= floor and new(i):
                take(i, third)
                break
        return reasons, now_holds

    # A way chosen on sampled numbers is measured exactly and the choice made again,
    # so a sampled figure never beats an exact one by its sampling error.
    remeasure(exact)
    for _ in range(4):
        reasons, now_holds = choose()
        missing = {i for i, _ in reasons} - measured
        if not missing:
            break
        remeasure(missing)
    else:
        reasons, now_holds = choose()          # once more, on the last ones measured

    now = OH.unit(current_up)
    here = OH.measure(mesh, now, threshold, unit_mm, islands=True, faces=f, on_plate_mm=on_plate_mm)
    here.pop("mask")
    options = []
    for index, reason in reasons:
        d = dirs[index]
        current = bool(float(d @ now) > 1 - 1e-6)
        if current:
            m = dict(here)                   # the way it stands now: measured just above
        else:
            m = OH.measure(mesh, d, threshold, unit_mm, islands=True, faces=f, on_plate_mm=on_plate_mm)
            m.pop("mask")
        m.update(reason=reason, matrix=turn_to(d).round(9).tolist(), current=current)
        options.append(m)
    # Nothing of its own on the plate and no supports at its foot: it would topple.
    here["held"] = now_holds
    return {"options": options, "current": here, "threshold_deg": threshold, "tried": int(len(dirs)),
            "technology": technology}
