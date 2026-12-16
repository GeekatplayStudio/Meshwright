"""
The face of a curved cut (docs/design/PART_CUTTING.md, stage 3): a smooth surface through the
points of a loop, as a height over a flat base.

**A height over a base, never a free surface.** The base faces the pull direction, and the face
has one height over each place of it. So it cannot fold over itself, and the two parts always
come apart along the base's direction as far as the face is concerned (what the model has round
the cut is another matter: drawn_loop.in_the_way). The distance of a corner of the model from the
cut is its height over the base less the face's height there, and that number is all that changes
between a flat cut and this one: engine/cut.py splits the faces as it always did. The model is not
bent to make the cut flat: a bent edge is no longer straight, and the parts would not add up.

**The surface goes through every point of the loop**, and bends as little as it can between them
(a thin-plate spline). Past the loop it is held level beyond a margin, where a spline would run off.

**Both sides get the same triangles.** The outline is closed once, with corners inside it, and the
other part takes a mirror copy, so the two faces fit whatever the triangles are. Corners inside
come from engine/cap_mesh.py, then from cutting long edges in half and turning edges the Delaunay way, which keeps the outline
itself untouched however crumpled the skin is: an outline corner added or dropped would open the part.

**A joint stands on a pad**: a level patch under it and for a wall's width round it, at the height
the surface has at the joint's middle, with a slope from there to the surface that is done before
the outline is reached. So joints are made exactly as on a flat cut, and the edge stays on the loop.

Millimetres in the cut's flat view (cut._basis), as everywhere in engine/drawn_cut.py.
"""
from __future__ import annotations

import numpy as np

from engine import connectors as CON
from engine import cut as CUT

POINTS = (4, 60)
# Steeper than this against the pull direction and the parts wedge instead of parting: a print 0.1 mm
# fat on each side then keeps the faces more than half a millimetre apart (0.2 times the slope).
STEEP_DEG = 70.0
PAD_STEEP_DEG = 65.0             # the slope round a pad
PAD_SPARE_MM = 0.5               # at least this much of that slope between a pad and the cut's edge
OFF_MM = 0.02                    # no edge inside it is further than this from the smooth surface
SPACING_MM = 1.0                 # the trial: 0.05 mm of error with a 1 mm grid, 7.6 without
FACE_MOST = 20_000               # triangles in one cut face, about
SHEET_MOST = 3_500               # and in the one drawn
CELLS = 192                      # the surface is worked out once, on a grid this fine, and read from it
MARGIN = 0.25                    # how far past the loop it goes on bending, as a share of the loop's size
TOO_CLOSE = 0.004                # two points nearer than this share of the way round
ROUNDS = 14                      # halvings of an edge

FOLDS = "This loop folds back on itself, so the parts could not be pulled apart. Try two cuts."
STEEP = ("This loop is so steep in one place that the parts would jam instead of pulling apart. Move its points there "
         "nearer level, or try two cuts.")
NOT_ROUND = ("This loop does not go round anything. Turn the model as you click, so the points go right round the limb "
             "and come back to the first.")


class LoopError(CUT.CutError):
    """This loop gives no cut; the message says what to change, `code` which kind of thing it is."""

    def __init__(self, message, code: str = "loop"):
        super().__init__(message)
        self.code = code


def crossing(a, b, c, d) -> np.ndarray:
    """Which segments a-b properly cross which c-d (2D): a table."""
    def side(p, q, r):
        return (q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0])
    a, b, c, d = a[:, None], b[:, None], c[None], d[None]
    return (side(a, b, c) * side(a, b, d) < 0) & (side(c, d, a) * side(c, d, b) < 0)


# ------------------------------------------------------------------ the surface
class Surface:
    """
    The smooth surface through `loop` (model units, in order round the limb). `away`: the side its
    normal has to be on (None: by the right hand, round the loop); `at`: what heights and the joints'
    places are measured from (None: the surface's own middle). Raises LoopError, in words.

    `lift(flat)`: its height over the base at places of the flat view, in mm.
    """

    def __init__(self, loop, unit: float, away=None, at=None):
        loop = np.asarray(loop, dtype=np.float64).reshape(-1, 3)
        self.loop, self.unit = loop, float(unit)
        if not POINTS[0] <= len(loop) <= POINTS[1]:
            raise LoopError(f"A loop needs at least {POINTS[0]} points round the limb. Click a few more."
                            if len(loop) < POINTS[0] else f"A loop takes at most {POINTS[1]} points. Remove some.")
        self._centre = loop.mean(axis=0)
        p = (loop - self._centre) * self.unit
        steps = np.linalg.norm(np.roll(p, -1, axis=0) - p, axis=1)
        around = float(steps.sum())
        k = int(np.argmin(steps))
        if around <= 0 or steps[k] < TOO_CLOSE * around:
            raise LoopError(f"Points {k + 1} and {(k + 1) % len(p) + 1} of this loop are almost in the same place. Move "
                            "them apart, or remove one.", "loop_points")
        area = np.cross(p, np.roll(p, -1, axis=0)).sum(axis=0) / 2
        size = float(np.linalg.norm(area))
        if size < 0.03 * around ** 2 / (4 * np.pi):      # a circle's share is 1, a 10 by 1 oval's 0.3
            # A zigzag also encloses next to nothing, but says so by crossing itself.
            raise LoopError(FOLDS if self._zigzag(p) else NOT_ROUND, "loop_folds" if self._zigzag(p) else "loop")
        n = area / size
        found = self._along(p, n)
        if isinstance(found, LoopError):
            # The way the loop's area faces is nearly always the way out. Where it is not, look round it.
            u, v = CUT._basis(n)
            best = None
            for tilt in np.radians([12, 24, 36]):
                for turn in np.arange(12) * np.pi / 6:
                    way = np.cos(tilt) * n + np.sin(tilt) * (np.cos(turn) * u + np.sin(turn) * v)
                    other = self._along(p, way)
                    if not isinstance(other, LoopError) and (best is None or other[0] < best[1][0]):
                        best = way, other
            if best is None:
                raise found
            n, found = best
        if away is not None and float(np.dot(n, np.asarray(away, dtype=np.float64))) < 0:
            n = -n
        self.n = n / np.linalg.norm(n)
        self.u, self.v = CUT._basis(self.n)
        flat, high = np.column_stack([p @ self.u, p @ self.v]), p @ self.n
        self._fit(flat, high)
        self.steepest_deg = found[0]
        from engine.drawn_cut import middle_of

        ring = flat if CON._area(flat) > 0 else flat[::-1]
        middle = middle_of(ring)
        self._base = float(self._read(self._heights, middle[None])[0])
        self.at = self._centre + (middle[0] * self.u + middle[1] * self.v + self._base * self.n) / self.unit
        if at is not None:                               # heights and places as the one who sent it measures them
            self.at = np.asarray(at, dtype=np.float64).reshape(3)
            self._base = float((self.at - self._centre) @ self.n) * self.unit
        self._zero = np.array([self._centre @ self.u, self._centre @ self.v]) * self.unit
        self.ring = ring + self._zero                    # the loop in the flat view
        low, high = float(self._values.min()) - self._base, float(self._values.max()) - self._base
        self.span = low, high                            # no height anywhere is outside this

    @staticmethod
    def _zigzag(p) -> bool:
        _, _, axes = np.linalg.svd(p - p.mean(axis=0), full_matrices=False)
        flat = p @ axes[:2].T
        return bool(crossing(flat, np.roll(flat, -1, axis=0), flat, np.roll(flat, -1, axis=0)).any())

    def _along(self, p, n):
        """(how steep the surface gets inside the loop, degrees), seen along `n`; or why it cannot be one."""
        from scipy.interpolate import RBFInterpolator

        u, v = CUT._basis(n)
        flat, high = np.column_stack([p @ u, p @ v]), p @ n
        if crossing(flat, np.roll(flat, -1, axis=0), flat, np.roll(flat, -1, axis=0)).any():
            return LoopError(FOLDS, "loop_folds")
        # Two points over one place, at two heights: no surface has both.
        a, b = np.triu_indices(len(p), 1)
        apart = np.linalg.norm(flat[a] - flat[b], axis=1)
        if (np.abs(high[a] - high[b]) > np.tan(np.radians(80.0)) * np.maximum(apart, 1e-9)).any():
            return LoopError(FOLDS, "loop_folds")
        size = float(np.ptp(flat, axis=0).max())
        try:
            fit = RBFInterpolator(flat / size, high / size, kernel="thin_plate_spline", degree=1)
        except (np.linalg.LinAlgError, ValueError):
            return LoopError(FOLDS, "loop_folds")
        low = flat.min(axis=0) / size
        x, y = (np.linspace(low[i], low[i] + np.ptp(flat[:, i]) / size, 41) for i in (0, 1))
        places = np.stack(np.meshgrid(x, y, indexing="ij"), axis=-1)
        z = fit(places.reshape(-1, 2)).reshape(41, 41)
        steep = np.hypot(*np.gradient(z, np.maximum(np.diff(x[:2])[0], 1e-12), np.maximum(np.diff(y[:2])[0], 1e-12)))
        inside = CON._inside(places.reshape(-1, 2), *CON._edges([flat / size])).reshape(41, 41)
        most = float(np.degrees(np.arctan(steep[inside].max(initial=0.0))))
        return LoopError(STEEP, "loop_folds") if most > STEEP_DEG else (most,)

    def _fit(self, flat, high):
        from scipy import ndimage
        from scipy.interpolate import RBFInterpolator

        size = float(np.ptp(flat, axis=0).max())
        low, high_ = flat.min(axis=0) - MARGIN * size, flat.max(axis=0) + MARGIN * size
        self.size, self._step = size, float((high_ - low).max()) / CELLS
        count = np.ceil((high_ - low) / self._step).astype(int) + 1
        x, y = (low[i] + np.arange(count[i]) * self._step for i in (0, 1))
        fit = RBFInterpolator(flat / size, high / size, kernel="thin_plate_spline", degree=1)
        places = np.stack(np.meshgrid(x, y, indexing="ij"), axis=-1).reshape(-1, 2)
        self._low = low
        self._values = fit(places / size).reshape(count) * size
        self._heights = ndimage.spline_filter(self._values, order=3, mode="nearest")
        self._slopes = np.hypot(*np.gradient(self._values, self._step))

    def _read(self, table, places, order: int = 3) -> np.ndarray:
        from scipy import ndimage

        at = (np.asarray(places) - self._low) / self._step
        at = np.clip(at, 0.0, np.array(table.shape) - 1.0)
        return ndimage.map_coordinates(table, at.T, order=order, prefilter=False, mode="nearest")

    def flat(self, points) -> np.ndarray:
        return np.column_stack([points @ self.u, points @ self.v]) * self.unit

    def lift(self, flat) -> np.ndarray:
        return self._read(self._heights, np.asarray(flat).reshape(-1, 2) - self._zero) - self._base

    def slope(self, flat) -> np.ndarray:
        return self._read(self._slopes, np.asarray(flat).reshape(-1, 2) - self._zero, order=1)


# ------------------------------------------------------------------ a joint's pad
def offset(polygon, by: float, steps: int = 6) -> np.ndarray:
    """A convex outline (anticlockwise) `by` further out all round, its corners rounded."""
    p = np.asarray(polygon, dtype=np.float64)
    e = np.roll(p, -1, axis=0) - p
    a = np.arctan2(-e[:, 0], e[:, 1])                    # the way out from each side
    before = np.roll(a, 1)
    turn = (a - before) % (2 * np.pi)
    out = []
    for k in range(len(p)):
        many = max(1, int(np.ceil(steps * turn[k] / (np.pi / 2))))
        t = before[k] + turn[k] * np.arange(many + 1) / many
        out.append(p[k] + by * np.column_stack([np.cos(t), np.sin(t)]))
    return np.vstack([ring[:-1] if len(ring) == 2 and turn[k] < 0.3 else ring for k, ring in enumerate(out)])


def outside(polygon, places) -> np.ndarray:
    """How far places are from a closed outline; nought inside it."""
    a, b = CON._edges([np.asarray(polygon, dtype=np.float64)])
    return np.where(CON._inside(places, a, b), 0.0, CON._segment_distance(places, a, b))


class Pad:
    """The level patch under one joint. `outline`: what stands on it; `room`: from that to the next thing that must not move."""

    def __init__(self, surface: Surface, outline, centre, wall: float, room: float):
        outline = np.asarray(outline, dtype=np.float64)
        self.outline = outline if CON._area(outline) > 0 else outline[::-1]
        self.wall = float(wall)
        self.lift = float(surface.lift(np.asarray(centre, dtype=np.float64)[None])[0])
        most = float(room) - self.wall
        self.ok, self.slope = False, 0.0
        if most < PAD_SPARE_MM - 1e-9:
            return
        # The widest slope there is room for is not always the gentlest: further out, the surface can be further off.
        for share in (1.0, 0.6, 0.35):
            self.slope = max(PAD_SPARE_MM, (most - 0.02) * share)
            if self._steepest(surface) <= np.tan(np.radians(PAD_STEEP_DEG)):
                self.ok = True
                return

    def _steepest(self, surface) -> float:
        """No place between the pad and the surface is steeper than this."""
        worst = 0.0
        for t in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
            places = offset(self.outline, self.wall + t * self.slope, 2)
            off = np.abs(surface.lift(places) - self.lift)
            worst = max(worst, float((surface.slope(places) + off * 6 * t * (1 - t) / self.slope).max()))
        return worst

    def edge(self) -> np.ndarray:
        """Its edge, with corners along the straight sides too: the slope beside it is in small triangles."""
        ring = offset(self.outline, self.wall)
        ahead = np.roll(ring, -1, axis=0)
        many = np.maximum(np.ceil(np.linalg.norm(ahead - ring, axis=1) / max(self.slope / 2, 0.4)), 1).astype(np.int64)
        of = np.repeat(np.arange(len(ring)), many)
        t = ((np.arange(len(of)) - np.repeat(np.cumsum(many) - many, many)) / many[of])[:, None]
        return ring[of] * (1 - t) + ahead[of] * t


def padded(surface: Surface, pads, places) -> np.ndarray:
    """The height of the finished face: the surface, with its pads."""
    z = surface.lift(places)
    for pad in pads:
        far = pad.wall + pad.slope
        low, high = pad.outline.min(axis=0) - far, pad.outline.max(axis=0) + far
        near = np.flatnonzero(((places >= low) & (places <= high)).all(axis=1))
        if len(near):
            t = np.clip((outside(pad.outline, places[near]) - pad.wall) / pad.slope, 0.0, 1.0)
            t = t * t * (3 - 2 * t)
            z[near] = pad.lift + t * (z[near] - pad.lift)
    return z


# ------------------------------------------------------------------ triangles
_WHOLE = np.eye(3)


def halved(faces, middle):
    """
    Faces with some edges cut in half. `middle` (one row per face): the corner in the middle of the edges
    0-1, 1-2 and 2-0, or -1. Faces on both sides of an edge have to be given the same corner. Returns
    (faces, which row each came from, its corners as shares of that row's, (n, 3, 3)).
    """
    many = (middle >= 0).sum(axis=1)
    out, of, share = [], [], []

    def add(rows, corners, weights):
        out.append(corners)
        of.append(rows)
        share.append(weights)

    none = np.flatnonzero(many == 0)
    add(none, faces[none], np.broadcast_to(_WHOLE, (len(none), 3, 3)))
    half = (_WHOLE + np.roll(_WHOLE, -1, axis=0)) / 2     # row i: the middle of edge i, i+1
    names = np.vstack([_WHOLE, half])                    # 0-2 the corners, 3-5 the middles
    for count, pieces, first in ((1, ((0, 3, 2), (3, 1, 2)), None), (2, ((3, 1, 4), (0, 3, 4), (0, 4, 2)), None),
                                 (3, ((0, 3, 5), (3, 1, 4), (5, 4, 2), (3, 4, 5)), None)):
        rows = np.flatnonzero(many == count)
        if not len(rows):
            continue
        m = middle[rows]
        # Turned so that the first edge is the cut one, or the third the only whole one.
        turn = np.argmax(m >= 0, axis=1) if count == 1 else (np.argmax(m < 0, axis=1) + 1) % 3 if count == 2 \
            else np.zeros(len(rows), dtype=np.int64)
        order = (turn[:, None] + np.arange(3)) % 3
        six = np.column_stack([np.take_along_axis(faces[rows], order, 1), np.take_along_axis(m, order, 1)])
        back = np.zeros((len(rows), 3, 3))               # a turned corner, in the row's own
        back[np.arange(len(rows))[:, None], np.arange(3), order] = 1.0
        for piece in pieces:
            add(rows, six[:, piece], np.einsum("pc,rco->rpo", names[list(piece)], back))
    return np.vstack(out), np.concatenate(of), np.concatenate(share)


def _keys(faces, count):
    e = np.stack([faces, np.roll(faces, -1, axis=1)], axis=2)
    return np.minimum(e[..., 0], e[..., 1]) * np.int64(count) + np.maximum(e[..., 0], e[..., 1])


def flipped(flat, faces, fixed, rounds: int = 300):
    """
    The same area in better triangles: an edge between two of them is turned where that makes the flatter
    angles less flat (Delaunay), never one of `fixed` (sorted keys). Many at once, none sharing a triangle.
    """
    faces, count = faces.copy(), len(flat)
    for _ in range(rounds):
        key = _keys(faces, count).ravel()
        order = np.argsort(key, kind="stable")
        k = key[order]
        first = np.flatnonzero(np.r_[True, k[1:] != k[:-1]])
        size = np.diff(np.r_[first, len(k)])
        first = first[size == 2]
        if not len(first):
            break
        at = np.searchsorted(fixed, k[first])
        free = (at >= len(fixed)) | (fixed[np.minimum(at, max(len(fixed) - 1, 0))] != k[first]) if len(fixed) \
            else np.ones(len(first), dtype=bool)
        one, two = order[first[free]], order[first[free] + 1]
        t1, i1, t2, i2 = one // 3, one % 3, two // 3, two % 3
        a, b, c = faces[t1, i1], faces[t1, (i1 + 1) % 3], faces[t1, (i1 + 2) % 3]
        d = faces[t2, (i2 + 2) % 3]
        ok = (faces[t2, i2] == b) & (c != d)
        pa, pb, pc, pd = flat[a], flat[b], flat[c], flat[d]

        def cross(p, q):
            return p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]

        def dot(p, q):
            return p[:, 0] * q[:, 0] + p[:, 1] * q[:, 1]

        sin_c, cos_c = cross(pa - pc, pb - pc), dot(pa - pc, pb - pc)
        sin_d, cos_d = cross(pb - pd, pa - pd), dot(pb - pd, pa - pd)
        scale = np.sqrt(dot(pa - pc, pa - pc) * dot(pb - pc, pb - pc) * dot(pa - pd, pa - pd) * dot(pb - pd, pb - pd))
        over = (sin_c * cos_d + cos_c * sin_d) / np.maximum(scale, 1e-300)
        long = np.maximum(dot(pa - pb, pa - pb), dot(pc - pd, pc - pd))
        ok &= (over < -1e-9) & (cross(pa - pc, pd - pc) > 1e-12 * long) & (cross(pb - pd, pc - pd) > 1e-12 * long)
        if ok.any():                                     # an edge that is there already is not made twice
            new = np.minimum(c, d) * np.int64(count) + np.maximum(c, d)
            ok &= k[np.minimum(np.searchsorted(k, new), len(k) - 1)] != new
        rows = np.flatnonzero(ok)
        if not len(rows):
            break
        rank = np.empty(len(rows), dtype=np.int64)
        rank[np.argsort(over[rows], kind="stable")] = np.arange(len(rows))
        best = np.full(len(faces), len(rows), dtype=np.int64)
        np.minimum.at(best, t1[rows], rank)
        np.minimum.at(best, t2[rows], rank)
        rows = rows[(best[t1[rows]] == rank) & (best[t2[rows]] == rank)]
        new = np.minimum(c[rows], d[rows]) * np.int64(count) + np.maximum(c[rows], d[rows])
        rows = rows[np.unique(new, return_index=True)[1]]
        faces[t1[rows]] = np.column_stack([c[rows], a[rows], d[rows]])
        faces[t2[rows]] = np.column_stack([d[rows], b[rows], c[rows]])
    return faces


def graded(rings, pads, spacing: float, most: int, height, off_mm: float = OFF_MM, corners: int = 0):
    """
    The area inside `rings` (flat view; outlines anticlockwise, holes clockwise) and round the pads, in triangles as
    near even-sided as the outline allows: those of a flat face (cap_mesh), divided where the surface needs it, and
    evened out. Returns (places: the rings' corners as given, then each pad's edge, then those inside; faces,
    anticlockwise; how many corners each of the pads has). `height(places)`: the finished face, which an edge leaves
    by no more than about `off_mm`. `corners`: no more than that many on each pad's edge, for a drawing.
    """
    from engine import cap_mesh as CAP

    every, edges = _every(rings, pads, corners)
    inner, _, faces = CAP.fill(every)
    flat, faces = _divided(every, np.vstack(every + [inner]), np.asarray(faces, dtype=np.int64), pads, spacing, most,
                           height, off_mm)
    return flat, faces, [len(e) for e in edges]


def _every(rings, pads, corners: int = 0):
    edges = [pad.edge() for pad in pads]
    if corners:
        edges = [e[thinned(e, corners)] for e in edges]
    return [np.asarray(r, dtype=np.float64) for r in rings] + [e[::-1] for e in edges], edges


def evened(flat, faces, held: int):
    """The corners past the first `held` moved halfway to the middle of those round them, where that folds nothing."""
    n = len(flat)
    i, j = faces.ravel(), np.roll(faces, -1, axis=1).ravel()
    i, j = np.r_[i, j], np.r_[j, i]
    many = np.maximum(np.bincount(i, minlength=n), 1)
    middle = np.column_stack([np.bincount(i, flat[j, k], minlength=n) / many for k in (0, 1)])
    out = flat.copy()
    out[held:] += (middle[held:] - flat[held:]) * 0.5

    def twice(p):
        a, b, c = p[faces[:, 0]], p[faces[:, 1]], p[faces[:, 2]]
        return (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])

    least = np.minimum(0.2 * twice(flat), twice(flat))
    for _ in range(6):
        bad = np.unique(faces[twice(out) < least])
        bad = bad[bad >= held]
        if not len(bad):
            return out
        out[bad] = flat[bad]
    return flat


def _divided(every, flat, faces, pads, spacing, most, height, off_mm):
    """
    Triangles of the area in the outlines `every` (whose corners come first in `flat`) divided until they follow
    `height` and are no larger than they may be there.
    """
    held = sum(len(r) for r in every)
    fixed, start = [], 0
    for ring in every:
        ids = np.arange(start, start + len(ring))
        fixed.append(np.column_stack([ids, np.roll(ids, -1)]))
        start += len(ring)
    fixed = np.vstack(fixed)
    middle = flat.mean(axis=0)
    scale = max(float(np.ptp(flat, axis=0).max()), 1e-9)

    def wanted(places):
        """How long an edge may be here: short on the slope round a pad."""
        out = np.full(len(places), spacing)
        for pad in pads:
            off = outside(pad.outline, places) - pad.wall
            fine = min(spacing, max(pad.slope / 3, spacing / 4))
            out = np.where(off < pad.slope, fine, np.minimum(out, fine + np.maximum(off - pad.slope, 0.0)))
        return out

    for _ in range(ROUNDS):
        count = len(flat)
        sealed = np.unique(fixed.min(axis=1) * np.int64(count) + fixed.max(axis=1))
        faces = flipped((flat - middle) / scale, faces, sealed)
        if len(faces) >= 0.97 * most:
            break
        key = _keys(faces, count)
        keys, again = np.unique(key, return_inverse=True)
        a, b = keys // count, keys % count
        half = (flat[a] + flat[b]) / 2
        long = np.linalg.norm(flat[a] - flat[b], axis=1)
        z = height(flat)
        off = np.abs(height(half) - (z[a] + z[b]) / 2)
        need = np.maximum(long / (1.5 * wanted(half)), np.where(long > spacing / 6, off / off_mm, 0.0))
        need[np.isin(keys, sealed)] = 0.0
        cut = need > 1.0
        if not cut.any():
            break
        room = max(int(most - len(faces)) // 2, 1)       # each edge cut makes two triangles more
        if cut.sum() > room:
            cut[np.argsort(need, kind="stable")[:-room]] = False
        number = np.where(cut, count + np.cumsum(cut) - 1, -1)
        faces = halved(faces, number[again.reshape(key.shape)])[0]
        flat = np.vstack([flat, half[cut]])
        flat = evened(flat, faces, held)
    for _ in range(3):
        count = len(flat)
        flat = evened(flat, faces, held)
        sealed = np.unique(fixed.min(axis=1) * np.int64(count) + fixed.max(axis=1))
        faces = flipped((flat - middle) / scale, faces, sealed)
    return flat, faces


def spacing_for(size: float, area: float, most: int) -> float:
    """How far apart the corners inside a cut face are, for one `size` across and no more than `most` triangles."""
    return max(float(np.clip(size / 24, 0.2, SPACING_MM)), float(np.sqrt(2.2 * max(area, 0.0) / most)))


def thinned(ring, most: int) -> np.ndarray:
    """Which corners of an outline (3D) to draw, when there are more than a drawing needs."""
    if len(ring) <= most:
        return np.arange(len(ring))
    along = np.r_[0.0, np.cumsum(np.linalg.norm(np.roll(ring, -1, axis=0) - ring, axis=1))]
    return np.unique(np.searchsorted(along[:-1], np.arange(most) * along[-1] / most, side="left") % len(ring))


# ------------------------------------------------------------------ a coarse model
def refined(V, F, surface: Surface):
    """
    The model with its faces near the cut divided where they are too large to follow the curve: a box has two
    triangles a side, and a curve across them would come out as straight lines. The shape does not change: every
    new corner is on an edge that was there. Returns None where nothing has to be divided (nearly always on a
    sculpt), else (corners, faces, the face each came from, its corners as shares of that face's).
    """
    unit = surface.unit
    tol = float(np.clip(1e-4 * surface.size, 0.005, 0.05))
    low, high = surface.ring.min(axis=0) - 0.1 * surface.size - 1.0, surface.ring.max(axis=0) + 0.1 * surface.size + 1.0
    origin = share = None
    V0 = len(V)
    for _ in range(ROUNDS):
        # Faces in the box round the loop, that reach a height the surface has.
        flat, z = surface.flat(V), ((V - surface.at) @ surface.n) * unit
        side = ((flat[:, 0] < low[0]) * 1 + (flat[:, 0] > high[0]) * 2 + (flat[:, 1] < low[1]) * 4
                + (flat[:, 1] > high[1]) * 8 + (z < surface.span[0]) * 16 + (z > surface.span[1]) * 32).astype(np.uint8)
        rows = np.flatnonzero((side[F[:, 0]] & side[F[:, 1]] & side[F[:, 2]]) == 0)
        f = F[rows]
        edge = np.linalg.norm(V[np.roll(f, -1, axis=1)] - V[f], axis=2) * unit
        big = edge.max(axis=1) > 0.25                     # shorter than that, no curve is missed
        rows, f, edge = rows[big], f[big], edge[big]
        if not len(rows):
            break
        used, f = np.unique(f, return_inverse=True)
        f = f.reshape(-1, 3)
        p, h = flat[used], z[used]
        d = h - surface.lift(p)
        a, b = f, np.roll(f, -1, axis=1)
        seen, off = [d[f]], np.zeros(f.shape)
        for t in (0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875):
            true = (h[a] + t * (h[b] - h[a])).ravel() - surface.lift((p[a] + t * (p[b] - p[a])).reshape(-1, 2))
            true = true.reshape(f.shape)
            seen.append(true)
            off = np.maximum(off, np.abs(true - (d[a] + t * (d[b] - d[a]))))
        seen.append((h[f].mean(axis=1) - surface.lift(p[f].mean(axis=1)))[:, None])
        seen = np.concatenate(seen, axis=1)
        worst = off.max(axis=1)
        meets = (seen.min(axis=1) <= worst) & (seen.max(axis=1) >= -worst)
        marked = (off > tol) & meets[:, None] & (edge > 0.1)
        if not marked.any():
            break
        ends = np.column_stack([used[a[marked]], used[b[marked]]])
        count = len(V)
        keys = np.unique(ends.min(axis=1) * np.int64(count) + ends.max(axis=1))
        # Every face with one of those edges, whether it meets the cut or not.
        touched = np.zeros(count, dtype=bool)
        touched[keys // count] = touched[keys % count] = True
        near = np.flatnonzero(touched[F].sum(axis=1) >= 2)
        key = _keys(F[near], count)
        at = np.minimum(np.searchsorted(keys, key), len(keys) - 1)
        middle = np.where(keys[at] == key, count + at, -1)
        cut = (middle >= 0).any(axis=1)
        near, middle = near[cut], middle[cut]
        made, of, part = halved(F[near], middle)
        V = np.vstack([V, (V[keys // count] + V[keys % count]) / 2])
        keep = np.ones(len(F), dtype=bool)
        keep[near] = False
        if origin is None:
            origin, share = np.arange(len(F)), None
        # Shares are kept only for faces that were divided: the rest are whole.
        was = origin[near][of]
        if share is None:
            whole, ones = len(F), np.zeros((0, 3, 3))
        else:
            whole, ones = share
        old = np.broadcast_to(_WHOLE, (len(near), 3, 3)).copy()
        divided = near >= whole
        old[divided] = ones[near[divided] - whole]
        part = np.einsum("rpc,rco->rpo", part, old[of])
        kept_ones = ones[keep[whole:]]
        origin = np.concatenate([origin[keep], was])
        F = np.vstack([F[keep], made])
        share = int(keep[:whole].sum()), np.concatenate([kept_ones, part])
    if len(V) == V0:
        return None
    whole, ones = share
    return V, F, origin, (whole, ones)


def carried(values, origin, share) -> np.ndarray:
    """Texture coordinates per face corner, on the faces `refined` gave."""
    values = np.asarray(values)
    out = values[origin]
    whole, ones = share
    out[whole:] = np.einsum("rpc,rcx->rpx", ones, values[origin[whole:]].astype(np.float64)).astype(values.dtype)
    return out
