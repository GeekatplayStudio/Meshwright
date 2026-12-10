"""
Part labels: the same letters engraved in both faces of a cut, so the parts of a
model cut in pieces can be matched up (roadmap: part labels).

A label is cut *into* the face, never raised, so the two faces still meet flat. Each
face reads the right way round seen from outside it (the upper face's letters are the
mirror image of the lower's, in place). Up is the model's up where the cut stands on
edge, and the model's back on a level cut.

**Where.** On each separate outline of the cut face, at the point with the most room
that keeps the whole label, with `margin` of material round it, clear of the face's
edges, of any pins or dowels, and of the lines later cuts will follow (Cut to fit); the
label is turned a quarter, or set on the slant, if it fits only that way. Later cuts split the face into the
joints they will leave, and each gets a label; several on one cut are numbered: A1,
A2... At most MAX_LABELS per cut, largest first.

**Size.** As typed, or the largest of a few sizes that fits, from 15 mm down to the
smallest the printer makes legible (5 mm letters in filament, where a stroke is about
a millimetre; 3 mm in resin).

**Depth.** 0.6 mm in filament (two or three layers), 0.4 mm in resin, checked against
the part behind (`connectors.Behind`), with `margin` of wall under the letters.
"""
from __future__ import annotations

import numpy as np

from engine import connectors as CON
from engine import text_mesh as TM

HEIGHTS_MM = (15.0, 12.0, 10.0, 8.0, 7.0, 6.0, 5.0, 4.0, 3.0)
MIN_HEIGHT_MM = {"fdm": 5.0, "resin": 3.0}
DEPTH_MM = {"fdm": 0.6, "resin": 0.4}
MAX_HEIGHT_MM = 40.0
TRIES = 8                       # best places checked for depth, per size and turn
MAX_LABELS = 24                 # places labelled per cut, largest first
# How the letters may lie, in quarter turns from upright: upright first, then reading
# upward, then on the slant either way (a thin curved wall between two later cuts).
TURNS = (0.0, 1.0, 0.5, -0.5)
FINE_GRID = 20000               # points tried again on a place where the usual grid found none


def letter(k: int) -> str:
    """A, B, ... Z, AA, AB ...: the k-th cut's label (from 0)."""
    out = ""
    k += 1
    while k:
        k, r = divmod(k - 1, 26)
        out = chr(65 + r) + out
    return out


def _rotate(points, angle):
    c, s = np.cos(angle), np.sin(angle)
    return points @ np.array([[c, s], [-s, c]])


def _box_hits(centres, A, B, a, b):
    """Whether each box (centre, half sizes A, B) touches any segment a-b."""
    hit = np.zeros(len(centres), dtype=bool)
    if not len(a):
        return hit
    d = b - a
    step = max(1, int(2_000_000 // len(a)))
    for start in range(0, len(centres), step):
        p0 = a[None] - centres[start:start + step, None]           # (k, s, 2)
        t0 = np.zeros(p0.shape[:2])
        t1 = np.ones(p0.shape[:2])
        ok = np.ones(p0.shape[:2], dtype=bool)
        for axis, half in ((0, A), (1, B)):
            dd = d[None, :, axis]
            flat = np.abs(dd) < 1e-12
            ok &= ~(flat & (np.abs(p0[..., axis]) > half))
            with np.errstate(divide="ignore", invalid="ignore"):
                ta = (-half - p0[..., axis]) / dd
                tb = (half - p0[..., axis]) / dd
            t0 = np.where(flat, t0, np.maximum(t0, np.minimum(ta, tb)))
            t1 = np.where(flat, t1, np.minimum(t1, np.maximum(ta, tb)))
        hit[start:start + step] = (ok & (t0 <= t1)).any(axis=1)
    return hit


def _spots(own, grid, back, w, h, margin, pins, lines):
    """
    Centres (in this frame: `own` turned by `back`) where a w x h box fits with
    `margin`, best first. `grid`: the points tried on the outline as it lies, and their
    room, which turning does not change.
    """
    points, r, _ = grid
    if not len(points):
        return points
    points = _rotate(points, back)
    a_half, b_half = w / 2, h / 2
    A, B = a_half + margin, b_half + margin
    keep = r >= min(A, B)
    points, r = points[keep], r[keep]
    unsure = r < np.hypot(A, B)
    if unsure.any():
        ea, eb = CON._edges(own)
        bad = _box_hits(points[unsure], A, B, ea, eb)
        ok = np.ones(len(points), dtype=bool)
        ok[np.flatnonzero(unsure)[bad]] = False
        points, r = points[ok], r[ok]
    score = r.copy()
    for (x, y, radius) in pins:
        dx = np.maximum(np.abs(points[:, 0] - x) - a_half, 0.0)
        dy = np.maximum(np.abs(points[:, 1] - y) - b_half, 0.0)
        clear = np.hypot(dx, dy) - radius
        keep = clear >= margin
        points, r, score = points[keep], r[keep], np.minimum(score[keep], clear[keep] + min(a_half, b_half))
    for (q, e) in lines:
        m = np.array([-e[1], e[0]])
        reach = a_half * abs(m[0]) + b_half * abs(m[1])
        keep = np.abs((points - q) @ m) - reach >= margin
        points, score = points[keep], score[keep]
    return points[np.argsort(-score, kind="stable")]


def _names(texts, shown: int = 3) -> str:
    """A1, A2 and A3 / A1, A2, A3 and 97 more."""
    if len(texts) <= shown + 1:
        return texts[0] if len(texts) == 1 else f"{', '.join(texts[:-1])} and {texts[-1]}"
    return f"{', '.join(texts[:shown])} and {len(texts) - shown} more"


def _cells(rings, lines):
    """
    The cut face split along the lines later cuts will follow, each piece an outline
    with its holes, largest first: every joint those cuts leave gets a label of its own.
    """
    import manifold3d

    shape = manifold3d.CrossSection([np.asarray(r, dtype=np.float64) for r in rings], manifold3d.FillRule.EvenOdd)
    lo = np.min([r.min(axis=0) for r in rings], axis=0)
    hi = np.max([r.max(axis=0) for r in rings], axis=0)
    far = 4.0 * float(np.max(hi - lo)) + 1.0
    pieces = [shape]
    for q, e in lines:
        q, e = np.asarray(q, dtype=np.float64), np.asarray(e, dtype=np.float64)
        m = np.array([-e[1], e[0]])
        halves = [manifold3d.CrossSection([np.array([q - e * far, q + e * far, q + e * far + m * 2 * far,
                                                     q - e * far + m * 2 * far])]),
                  manifold3d.CrossSection([np.array([q + e * far, q - e * far, q - e * far - m * 2 * far,
                                                     q + e * far - m * 2 * far])])]
        pieces = [part for piece in pieces for half in halves
                  for part in [piece ^ half] if not part.is_empty() and part.area() > 1e-9]
    groups = []
    for piece in pieces:
        for part in piece.decompose():
            polygons = [np.asarray(p, dtype=np.float64) for p in part.to_polygons() if len(p) >= 3]
            groups += CON.outline_groups(polygons)
    return sorted(groups, key=lambda g: -g[0])


def plan(rings, texts, *, margin: float, depth_box, up_angle: float = 0.0, pins=(), lines=(),
         height=None, depth=None, technology: str = "fdm", grids=None):
    """
    Labels for a cut face of `rings` (2D mm, the lower part's view; outlines
    anticlockwise). `texts(count)`: the text for each of `count` places, largest
    first. `pins`: (x, y, radius) to keep clear of; `lines`: (point, unit direction) of
    later cuts, which split the face into places of their own. `up_angle`: which way is
    up for the text, in this view. `depth_box(point, half_w, half_h, angle)`: how far
    the material goes behind the face over that rectangle.

    Returns ([{"outline", "text", "x", "y", "turn", "height", "depth", "rings"}],
    notes). `rings`: the letters' outlines placed on the face, as seen from the lower
    part (mirror them for the upper). Raises TM.TextError for text the font cannot make,
    and for a size typed that fits nowhere. `grids`: the points pins were planned on
    (connectors.plan), reused when nothing splits the face.
    """
    if lines:
        groups, grids = _cells(rings, lines), None
    else:
        groups = CON.outline_groups(rings)
    total = sum(area for area, _ in groups)
    count = min(len(groups), MAX_LABELS)
    texts = list(texts(count))
    for t in texts:
        TM.clean(t)
    least = MIN_HEIGHT_MM.get(technology, 5.0)
    cut_depth = float(depth) if depth else DEPTH_MM.get(technology, 0.6)
    if height:
        height = float(height)
        if not least <= height <= MAX_HEIGHT_MM:
            raise TM.TextError(f"Choose letters from {least:g} to {MAX_HEIGHT_MM:g} mm tall, or leave the size on "
                               f"Auto: smaller ones do not print clearly on this printer.")
    sizes = [height] if height else [s for s in HEIGHTS_MM if s >= least]
    back = -up_angle + np.pi / 2                 # turns this view so the text's up is +y
    placed, no_room, too_thin = [], [], []
    for k, ((area, own), text) in enumerate(zip(groups[:count], texts)):
        found, shallow = None, False
        # The usual grid first; where nothing fits on it, a much finer one over this place
        # alone (a label that only just fits a thin curved wall has a narrow window).
        for grid in (CON.grid_for(grids, k, own, area, total), None):
            if grid is None:
                grid = CON._grid_in(own, area, area, FINE_GRID)
            for size in sizes:
                shape, w, h = TM.outlines(text, size)
                for turn in TURNS:
                    b = back - turn * np.pi / 2               # this frame: the letters' up is +y
                    frame = [_rotate(r, b) for r in own]
                    frame_pins = [(*_rotate(np.array([[x, y]]), b)[0], radius) for x, y, radius in pins]
                    for centre in _spots(frame, grid, b, w, h, margin, frame_pins, ())[:TRIES]:
                        at = _rotate(centre[None], -b)[0]
                        # Under the letters: the depth and a wall; round them: the depth.
                        if (depth_box(at, w / 2, h / 2, -b) >= cut_depth + margin - 1e-9
                                and depth_box(at, w / 2 + margin, h / 2 + margin, -b) >= cut_depth - 1e-9):
                            found = (at, turn, size, shape)
                            break
                        shallow = True
                    if found:
                        break
                if found:
                    break
            if found or shallow:
                break
        if not found:
            (too_thin if shallow else no_room).append(text)
            continue
        at, turn, size, shape = found
        angle = -back + turn * np.pi / 2
        placed.append({"outline": k, "text": text, "x": float(at[0]), "y": float(at[1]), "turn": turn,
                       "height": size, "depth": cut_depth,
                       "rings": [_rotate(r, angle) + at for r in shape]})
    if height and not placed:
        raise TM.TextError(f"There is no room for {height:g} mm letters on this cut face: choose a smaller size, "
                           "or leave the size on Auto.")
    notes = []
    smallest = "" if height else f" (even {least:g} mm tall)"
    if no_room:
        notes.append(f"No room for the label{'s' if len(no_room) > 1 else ''} {_names(no_room)}{smallest} on "
                     f"{'those parts' if len(no_room) > 1 else 'that part'} of the cut face: write on it by hand, "
                     "or cut somewhere wider.")
    if too_thin:
        notes.append(f"The part behind the cut face is too thin for the label{'s' if len(too_thin) > 1 else ''} "
                     f"{_names(too_thin)} to be cut in with a wall under {'them' if len(too_thin) > 1 else 'it'}: "
                     "write on it by hand, or cut somewhere thicker.")
    if len(groups) > count:
        notes.append(f"Only the {count} largest parts of the cut face were labelled.")
    return placed, notes
