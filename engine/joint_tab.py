"""
The locking tab: one rectangular joint that cannot turn and goes in one way round only
(docs/design/PART_CUTTING.md, section 4).

A tab stands on one part's cut face and the other part has a slot for it:

* **Rectangular**, so one joint is enough: it cannot turn.
* **One corner cut off**, on the tab and in the slot, so the parts go together one way.
  The cut is big enough to stop the tab with all the play its clearance and its taper
  give it (`corner_cut`); where the tab is too small for that, `one_way` says so.
* **A click ridge** along both wide sides and a groove for it in the slot. Can be off.
* **A slight taper** (TAPER_DEG a side), on the tab and in the slot alike: the tab starts
  with room to spare and comes to its clearance as it goes home.
* **A rounded base**, where a tab snaps; the slot's mouth is opened out to clear it.

**The fit.** A tab is drawn as levels: its outline at each height from the cut face. The
outline is five straight lines, and every level moves each line in or out by its own
amount, so the tab's sides, the cut corner and the ridge are all flat faces. The slot is
the same lines moved out again, so that the gap square to each flat side is the clearance
asked for, exactly, and nowhere else less: at the ridge and the rounded base both run at
45 degrees, so there the sideways step is larger. The slot's roof stands ROOF_MM further
off than that, because a roof printed over a hole sags a little.

Like the other joints, this is rings of corners that go into the caps as holes; no boolean
touches the model. Everything here is in millimetres, in the cut's flat view.

Nothing has been printed yet: the sizes are starting points (docs/design/PART_CUTTING.md,
section 8), and the ridge stands as proud as a snap pin's.
"""
from __future__ import annotations

import numpy as np

from engine import connectors as CON

# What a tab may be. Below the least it has neither the width to stay straight nor the
# depth to hold; the most are only there to catch a slip of the keyboard.
WIDTH_MM = (4.0, 60.0)
THICK_MM = (2.0, 30.0)
DEPTH_MM = (3.0, 40.0)
# On Auto: the trial's 10 x 6 x 9 mm tab suits a limb 20 mm across, so the thickness is
# 0.6 of the room (the radius there), the width 5/3 of that and the depth half as much again.
AUTO_THICK_SHARE = 0.6
AUTO_THICK_MM = (2.0, 10.0)
AUTO_WIDTH = 5.0 / 3.0
AUTO_WIDTH_MOST = 2.5                    # on a long face, up to this many times the thickness
AUTO_DEPTH = 1.5
AUTO_DEPTH_MM = (4.0, 15.0)
# Per side, between a tab and its slot: today's slip fit (connectors.CLEARANCE_MM).
CLEARANCE_MM = {"fdm": 0.2, "resin": 0.1}
TAPER_DEG = 1.0
ROOF_MM = 0.2                            # beyond the clearance: one layer of filament
BASE_SHARE, BASE_MOST_MM = 0.12, 0.8     # the rounded base's radius, by the thickness
BASE_STEPS = 4
CORNER_SHARE = 0.4                       # the corner cut off, by the thickness, at least
CORNER_MOST = 0.7                        # and at most
CORNER_SPARE_MM = 0.5
THIN_MM = 3.0                            # under this, filament layers can part: said, not refused

# The five lines round a tab, as outward directions in its own frame (x along the width, y
# across the thickness), anticlockwise: a narrow side, the cut corner, a wide side, the
# other narrow side, the other wide side.
_D = np.array([[1.0, 0.0], [np.sqrt(0.5), np.sqrt(0.5)], [0.0, 1.0], [-1.0, 0.0], [0.0, -1.0]])
_WIDE = np.array([0.0, 0.0, 1.0, 0.0, 1.0])
_SLOPE = float(np.tan(np.radians(TAPER_DEG)))


def base_radius(thick: float) -> float:
    return min(BASE_MOST_MM, BASE_SHARE * thick)


def _sideways(clearance: float):
    """How far a line moves for `clearance` square to it: (on the tapered sides, on the 45 degree ones)."""
    return clearance * float(np.hypot(1.0, _SLOPE)), clearance * float(np.hypot(1.0, 1.0 + _SLOPE))


def footprint(thick: float, clearance: float) -> float:
    """How far the slot's mouth reaches beyond the tab's own width and thickness, each side."""
    return base_radius(thick) + _sideways(clearance)[1]


def roof(clearance: float) -> float:
    """The room between the tab's end and the slot's roof."""
    return clearance + ROOF_MM


def corner_needed(depth: float, clearance: float) -> float:
    """
    The least corner cut that stops a tab put in turned round. Turned, its whole corner meets
    the slot's cut one. It can first shift by the clearance both ways, and its end is
    narrower than its foot by the taper: that much play, on two sides and the corner.
    """
    return (2.0 + np.sqrt(2.0)) * (clearance + _SLOPE * depth)


def corner_cut(width: float, thick: float, depth: float, clearance: float) -> float:
    want = max(CORNER_SHARE * thick, corner_needed(depth, clearance) + CORNER_SPARE_MM)
    return float(min(want, CORNER_MOST * thick, 0.5 * width))


def one_way(width: float, thick: float, depth: float, clearance: float) -> bool:
    return corner_cut(width, thick, depth, clearance) > corner_needed(depth, clearance) + 0.05


def least_depth(thick: float, clearance: float, ridge: bool, technology: str = "fdm") -> float:
    """The shortest tab that holds, with room for its ridge between the base and the end."""
    least = DEPTH_MM[0]
    if ridge:
        bump, groove, low = _ridge(thick, clearance, technology)
        least = max(least, low + groove + 0.2 + bump + 0.3)
    return float(np.ceil(least * 10 - 1e-9) / 10)


def _ridge(thick, clearance, technology):
    """(how far the ridge stands out from the tab, the groove's half height, where the mouth's slope ends)."""
    flat, steep = _sideways(clearance)
    bump = clearance + CON.SNAP_PROUD_MM.get(technology, 0.3)
    return bump, bump + steep - flat, base_radius(thick) + steep - flat


def _corners(width, thick, cut, out) -> np.ndarray:
    """The five corners of the outline with each line moved out by `out` (one per line)."""
    reach = np.array([width / 2, (width / 2 + thick / 2 - cut) * np.sqrt(0.5), thick / 2, width / 2, thick / 2]) + out
    a, b = _D, np.roll(_D, -1, axis=0)
    ra, rb = reach, np.roll(reach, -1)
    det = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
    return np.column_stack([(ra * b[:, 1] - rb * a[:, 1]) / det, (rb * a[:, 0] - ra * b[:, 0]) / det])


def levels(width: float, thick: float, depth: float, clearance: float, ridge: bool = True,
           technology: str = "fdm"):
    """
    A tab and its slot, each as levels from the cut face inward: (height, how far each of the
    five lines is moved out, the five corners there). `width` and `thick` are the tab's at
    its foot, not counting the rounded base. Returns (tab, slot, facts).
    """
    flat, steep = _sideways(clearance)
    cut = corner_cut(width, thick, depth, clearance)
    r = base_radius(thick)
    bump, groove, low = _ridge(thick, clearance, technology)
    every = np.ones(5)

    tab = [(r - r * np.cos(a), (r - r * np.sin(a)) * every) for a in np.linspace(0.0, np.pi / 2, BASE_STEPS + 1)]
    slot = [(0.0, (r + steep) * every), (low, flat * every)]
    crest = None
    if ridge:
        if depth < least_depth(thick, clearance, True, technology) - 0.1 - 1e-9:
            raise CON.ConnectorError(f"A tab {depth:g} mm deep has no room for its click ridge. Make it at least "
                                     f"{least_depth(thick, clearance, True, technology):g} mm deep, or turn the "
                                     "click off.")
        crest = float(min(max(low + groove + 0.2, 0.6 * depth), depth - bump - 0.3))
        tab += [(crest - bump, 0.0 * every), (crest, bump * _WIDE), (crest + bump, 0.0 * every)]
        slot += [(crest - groove, flat * every), (crest, flat * (1 - _WIDE) + (bump + steep) * _WIDE),
                 (crest + groove, flat * every)]
    tab.append((depth, 0.0 * every))
    slot.append((depth + roof(clearance), flat * every))

    def built(shape):
        out = []
        for height, moved in shape:
            moved = moved - _SLOPE * height
            out.append((float(height), moved, _corners(width, thick, cut, moved)))
        return out

    facts = {"corner": cut, "ridge": bump if ridge else 0.0, "crest": crest, "base": r,
             "one_way": one_way(width, thick, depth, clearance)}
    return built(tab), built(slot), facts


def turned(points, centre, angle: float) -> np.ndarray:
    """Points of a tab's own frame, in the cut's flat view."""
    c, s = np.cos(angle), np.sin(angle)
    p = np.asarray(points, dtype=np.float64)
    return np.column_stack([p[:, 0] * c - p[:, 1] * s, p[:, 0] * s + p[:, 1] * c]) + np.asarray(centre)


def mouth(width, thick, clearance, centre, angle) -> np.ndarray:
    """
    The slot's outline on the cut face, where it is widest: what needs the wall round it. Its cut
    corner is counted as whole, as it is when the depth behind it is measured, so the two agree.
    """
    reach = footprint(thick, clearance)
    a, b = width / 2 + reach, thick / 2 + reach
    return turned([(a, -b), (a, b), (-a, b), (-a, -b)], centre, angle)


def lofted(shape, centre, angle, origin, u, v, into, unit, start: int, cavity: bool):
    """
    Corners and faces of `shape` (from `levels`) standing on the cut face at `centre` (flat
    view, mm) and going `into` (the cut's direction, or its opposite). `origin`: the point
    of the cut plane at (0, 0) of the flat view. Corners are numbered from `start`; faces
    face out of the solid (`cavity`: into the hollow). Returns (corners, faces, ids of the
    ring on the cut face), as connectors.revolved does.
    """
    sign = -1.0 if cavity else 1.0
    directions = turned(_D, (0.0, 0.0), angle)
    directions = directions[:, :1] * u + directions[:, 1:] * v
    corners, rings = [], []
    for height, _, ring in shape:
        flat = turned(ring, centre, angle)
        corners.append(origin + (flat[:, :1] * u + flat[:, 1:] * v + height * into) / unit)
        rings.append(np.arange(5) + 5 * len(rings))
    points = np.vstack(corners)
    faces = []
    for k in range(len(rings) - 1):
        rise = shape[k + 1][0] - shape[k][0]
        out = shape[k + 1][1] - shape[k][1]
        # `tube` joins corner i to corner i + 1, which is the side on line i + 1.
        side = np.roll(np.arange(5), -1)
        want = sign * (rise * directions[side] - out[side][:, None] * into)
        faces.append(CON.orient(points, CON.tube(rings[k], rings[k + 1]), np.vstack([want, want])))
    end = rings[-1]
    fan = np.column_stack([np.full(3, end[0]), end[1:4], end[2:5]])          # five corners, always convex
    faces.append(CON.orient(points, fan, np.broadcast_to(sign * into, (3, 3))))
    return points, np.vstack(faces) + start, rings[0] + start


# ------------------------------------------------------------------ the size that fits
def _along(rings, step: float = 0.25, most: int = 1500) -> np.ndarray:
    """Points along the outlines, close enough together to find the room by."""
    a, b = CON._edges(rings)
    length = np.linalg.norm(b - a, axis=1)
    step = max(step, float(length.sum()) / most)
    count = np.maximum(np.ceil(length / step).astype(np.int64), 1)
    if len(a) > 2 * most:                        # corners closer together than that: some are enough
        return a[:: len(a) // most]
    edge = np.repeat(np.arange(len(a)), count)
    t = (np.arange(len(edge)) - np.repeat(np.cumsum(count) - count, count)) / count[edge]
    return a[edge] + t[:, None] * (b - a)[edge]


def facing(rings) -> tuple:
    """
    (which way the face is longest, in radians; how wide it is across its narrowest way): the
    smallest rectangle round its outline has a side along an edge of the hull. A face as
    long one way as another keeps the cut's own direction, so a round limb's tab does not
    lie at an angle that happens to suit one corner of its outline.
    """
    from scipy.spatial import ConvexHull, QhullError

    points = np.vstack(rings)
    try:
        hull = points[ConvexHull(points).vertices]
    except QhullError:
        return 0.0, 0.0
    e = np.roll(hull, -1, axis=0) - hull
    e = e[np.linalg.norm(e, axis=1) > 0]
    angle = np.concatenate([[0.0], np.arctan2(e[:, 1], e[:, 0])])
    c, s = np.cos(angle)[:, None], np.sin(angle)[:, None]
    x = hull[:, 0] * c + hull[:, 1] * s
    y = -hull[:, 0] * s + hull[:, 1] * c
    long, across = np.ptp(x, axis=1), np.ptp(y, axis=1)
    narrowest = float(min(long.min(), across.min()))
    area = long * across
    k = 0 if area[0] <= 1.02 * area.min() else int(np.argmin(area))
    turn = angle[k] + (np.pi / 2 if across[k] > 1.02 * long[k] else 0.0)
    return float((turn + np.pi / 2) % np.pi - np.pi / 2), narrowest


def _share_that_fits(x, y, least, most, reach, wall):
    """
    How far from the `least` size (0) to the `most` (1) a tab can grow before one of the outline's
    points (|x|, |y| from its centre, in its frame) is nearer than `wall` to its slot, which reaches
    `reach` beyond the tab. -1: not even the least fits. `x`, `y`: (places, points).
    """
    def clear(share):
        w, t = (least[i] + share * (most[i] - least[i]) for i in (0, 1))
        dx = np.maximum(x - (w / 2 + reach)[:, None], 0.0)
        dy = np.maximum(y - (t / 2 + reach)[:, None], 0.0)
        return (dx * dx + dy * dy).min(axis=1) >= (wall + 0.005) ** 2      # the points are a little apart

    low, high = np.zeros(len(x)), np.ones(len(x))
    fits, whole = clear(low), clear(high)
    for _ in range(7):
        middle = (low + high) / 2
        good = clear(middle)
        low, high = np.where(good, middle, low), np.where(good, high, middle)
    return np.where(whole, 1.0, np.where(fits, low, -1.0))


def size_at(rings, centres, angles, *, clearance, wall, room, width=None, thick=None):
    """
    The tab that suits the face at each of `centres`, turned to each of `angles`: as given,
    or on Auto from the `room` there, and down to the least size where no more fits. Returns
    (share of what Auto wants that fits, (places, angles); the sizes as a function of (share,
    place, angle)).
    """
    centres = np.asarray(centres, dtype=np.float64).reshape(-1, 2)
    t_most = float(thick) if thick else float(np.clip(np.round(2 * AUTO_THICK_SHARE * room) / 2, *AUTO_THICK_MM))
    t_least = float(thick) if thick else min(THICK_MM[0], t_most)
    w_most = float(width) if width else max(WIDTH_MM[0], float(np.round(2 * AUTO_WIDTH * t_most) / 2))
    w_least = float(width) if width else WIDTH_MM[0]
    reach = footprint(t_most, clearance)
    outline = _along(rings)
    out = np.empty((len(centres), len(angles)))
    for j, angle in enumerate(angles):
        c, s = np.cos(angle), np.sin(angle)
        d = outline[None] - centres[:, None]
        x, y = np.abs(d[..., 0] * c + d[..., 1] * s), np.abs(-d[..., 0] * s + d[..., 1] * c)
        out[:, j] = _share_that_fits(x, y, (w_least, t_least), (w_most, t_most), reach, wall)

    def half_down(value, least):
        return max(least, float(np.floor(value * 2 + 1e-9) / 2))

    def sizes(share, place, angle):
        share = float(np.clip(share, 0.0, 1.0))
        t = t_most if thick else half_down(t_least + share * (t_most - t_least), t_least)
        if width:
            return float(width), t
        w = half_down(w_least + share * (w_most - w_least), w_least)
        # A long face takes a wider tab than a round one: what is clear beyond it, along it.
        c, s = np.cos(angle), np.sin(angle)
        d = outline - centres[place]
        x, y = np.abs(d[:, 0] * c + d[:, 1] * s), np.abs(-d[:, 0] * s + d[:, 1] * c)
        beside = x[y < t / 2 + reach + wall]
        clear = 2 * (float(beside.min()) - reach - wall) if len(beside) else w
        return max(w, half_down(min(AUTO_WIDTH_MOST * t, 0.7 * clear, WIDTH_MM[1]), w_least)), t

    return out, sizes


def auto_depth(thick: float, fits: float, least: float) -> float:
    """How deep a tab goes on Auto: by its thickness, and what the material allows; under `least`: none."""
    want = float(np.clip(AUTO_DEPTH * thick, max(least, AUTO_DEPTH_MM[0]), max(least, AUTO_DEPTH_MM[1])))
    if want <= fits:
        near = float(np.round(want * 2) / 2)
        near = near if near <= fits else float(np.floor(want * 2) / 2)
        # With a wide clearance the shortest tab is itself what is wanted, and the half millimetre under it
        # is too short: that was then put down to missing material, with any amount of it there.
        return near if near >= least - 1e-9 else float(least)
    return float(max(np.floor(fits * 2) / 2, np.floor(fits * 10) / 10 if fits < least + 0.5 else 0.0))


def place(own, grid, *, clearance: float, wall: float, depth_room, technology: str = "fdm", ridge: bool = True):
    """
    Where one tab goes on one outline of the cut face (`own`: the outline, then the holes in
    it) and how big: where it has the widest room, turned to suit the face, and as deep as
    the part behind it allows. `grid`: the points tried and their room (connectors.grid_for).
    `depth_room(centre, half width, half thickness, angle)`: how far the material goes over a slot
    that size and the wall round it.

    Returns {"x", "y", "angle", "width", "thick", "depth"}, or None where not even the
    smallest tab has its wall round it, or {"shallow": most depth found} where the face is
    wide enough and the part behind it is not deep enough.
    """
    points, r, spacing = grid
    if not len(points):
        return None
    best, room = CON._best_near(own, points[int(np.argmax(r))], spacing)
    best, room = CON._best_near(own, best, spacing / 25)
    far = np.flatnonzero(r >= 0.5 * room)
    far = far[np.argsort(-r[far], kind="stable")]
    centres = np.vstack([best[None], points[far[:: max(1, len(far) // 40)]][:40]])
    along, _ = facing([own[0]])
    angles = along + np.radians([0, 90, 15, -15, 30, -30, 45, -45, 60, -60, 75, -75])
    share, sizes = size_at(own, centres, angles, clearance=clearance, wall=wall, room=room)
    if share.max() < 0:
        return None
    # The size first (to a twentieth: a hair more room is no reason to turn it); then, between places as good, nearer the middle and along the face.
    off = np.linalg.norm(centres - best, axis=1) / max(room, 1e-9)
    score = np.floor(np.clip(share, 0.0, 1.0) * 20) / 20 - 0.1 * off[:, None] - 0.02 * np.array([0, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1])
    ranked = [np.unravel_index(k, share.shape) for k in np.argsort(-np.where(share < 0, -np.inf, score), axis=None)]
    ranked = [(int(i), int(j)) for i, j in ranked if share[i, j] >= 0]

    def deepest(i, w, t, angle):
        reach = footprint(t, clearance)
        return depth_room(centres[i], w / 2 + reach, t / 2 + reach, angle) - roof(clearance) - wall

    def attempt(order):
        """The first place, and size, whose part behind is deep enough to hold it; else the deepest for its size."""
        found, shallow = None, 0.0
        for part in (1.0, 0.75, 0.5, 0.25, 0.0):              # smaller where the part behind is thin
            for i, j in order:
                w, t = sizes(min(share[i, j], 1.0) * part, i, angles[j])
                fits, least = deepest(i, w, t, angles[j]), least_depth(t, clearance, ridge, technology)
                shallow = max(shallow, fits)
                depth = auto_depth(t, fits, least)
                if depth < least - 1e-9:
                    continue
                here = {"x": float(centres[i][0]), "y": float(centres[i][1]), "angle": float(angles[j]),
                        "width": w, "thick": t, "depth": depth}
                if depth >= t:
                    return here, shallow
                if found is None or depth / t > found["depth"] / found["thick"]:
                    found = here
        return found, shallow

    found, shallow = attempt(ranked[:4])
    if found is None or found["depth"] < found["thick"]:
        # Nothing much behind the middle of the face: look behind every place tried, and go where it is deep.
        turn = {}
        for i, j in ranked:
            turn.setdefault(i, j)
        want = AUTO_DEPTH * AUTO_THICK_SHARE * room
        deep = {i: deepest(i, WIDTH_MM[0], THICK_MM[0], angles[j]) for i, j in turn.items()}
        better = sorted(turn, key=lambda i: -(min(deep[i] / max(want, 1e-9), 1.0) + score[i, turn[i]]))
        again, most = attempt([(i, turn[i]) for i in better[:8]])
        shallow = max(shallow, most)
        if again is not None and (found is None or again["depth"] / again["thick"] > found["depth"] / found["thick"]):
            found = again
    return found or {"shallow": float(shallow)}
