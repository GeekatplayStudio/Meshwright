"""
Pins and dowels across a cut, so the parts go back together in one way only
(roadmap 2.5.5).

A cut leaves two flat faces that meet. Here they get round holes and pins:

* **Pins**: a round peg stands on the lower part's cut face and the upper part has a
  hole for it.
* **Dowels**: both cut faces have a hole, and the dowels are separate small parts
  printed beside the model (standing up, so they come out round).
* **Snap pins** (2.12.0): pins with a ridge near the tip and a groove in the hole, so
  the parts click together and hold without glue.
* **Ball joint** (2.12.0): a ball on a neck stands on the lower part's cut face and the
  upper part has a round socket whose mouth is a little narrower than the ball, so it
  clicks in and then turns and tilts: for a posable arm or head. One per cut.

A dovetail is not offered: across a flat cut it has to slide in from the side, so its
slot must open at the model's edge, which a cut through a figure rarely allows.

**Keyed.** Two pins of different sizes on the main cut face, so the parts cannot be
put together turned round. Every other separate outline of the cut (each leg of a
figure cut through both legs) gets a pin of its own, sized from its own room, so no
part is left loose.

**Where.** A pin goes at the point of the cut face furthest from its edges, worked out
on a grid over each outline and refined around the best point; the key pin as far
from the first as the face allows where the part behind is deep enough for it too. The faces are measured in the cut's own flat view (the
plane's two directions), so nothing here depends on which way the cut faces.

**The wall.** A hole or a pin is refused, with the reason, where the material around
it would be thinner than the printer can make (`wall`): sideways, the edge of the cut
face; behind it, the lowest point of the part's surface anywhere over the hole and
its wall (`Behind`, exact against every face there, so a thin feature cannot slip
between samples). Each pin has its own depth.

**The fit.** The clearance is the gap on each side between a pin and its hole. A round
hole and a pin are both drawn as polygons whose flat sides lie on their circles (the
corners just outside), turned the same way, so side faces side and the gap is the
clearance asked for all round, exactly (a dowel turned in its hole loses at most
a fiftieth of a millimetre of it at the widest, 20 mm).

Built here as rings of corners on the cut plane plus a wall and an end for each; the
cut code puts each ring into its cap as a hole, so the cap meets the hole's wall
exactly and every part stays closed. No boolean touches the model: every face the cut
does not make is kept as it was.
"""
from __future__ import annotations

import numpy as np

from engine import i18n

KINDS = ("pin", "dowel", "snap", "ball")
# How far a snap pin's ridge stands proud of the hole wall: what has to give as it goes
# in (beyond the clearance). Filament bends a little more than resin, which cracks.
SNAP_PROUD_MM = {"fdm": 0.3, "resin": 0.15}
# A ball joint: the ball's diameter (auto between these), how much narrower than the
# ball the socket's mouth is across (what clicks), the neck's share of the ball's
# radius, and how far apart the parts sit (so they can tilt): at least BALL_GAP_MM.
BALL_MIN_MM, BALL_MAX_MM = 4.0, 16.0
BALL_GRIP_MM = {"fdm": 0.3, "resin": 0.2}
BALL_NECK = 0.55
BALL_GAP_MM = 1.5
ARC = 14                        # steps round a ball's curve
# Clearance per side between a pin and its hole, by technology: a common starting point
# for a slip fit, not a published figure. The person can change it, and the card says to
# try a test print first.
CLEARANCE_MM = {"fdm": 0.2, "resin": 0.1}
SEGMENTS = 48                   # corners round a pin or a hole
MIN_DIAMETER_MM = 2.0
MAX_DIAMETER_MM = 20.0
KEY_SHARE = 0.75                # the key pin's diameter, as a share of the main one's
MIN_DEPTH_MM = 2.0
# The wall round a hole is `wall` thick all round, the edge of its floor rounded: the material has to
# reach a wall past the hole's floor over the hole itself, less further out, and only as deep as the hole
# at the outside of the side wall. Checked on these rings, at fractions t of the wall out from the hole's
# side, each needing wall * sqrt(1 - t^2) below the floor. Asking the whole circle out to the side
# wall's edge for the floor and a wall (before 2.25.1) put a floor under the side wall too: at a wrist
# cut on a slant, 7 mm across with 5.8 mm of material behind its middle, even a 2 mm pin was refused.
# Rings across the wall where its room is measured. Between two rings a stepped surface
# could leave a little less (about 83 % of the wall at worst, between 0.5 and 0.75).
WALL_RINGS = (0.0, 0.5, 0.75, 0.9, 1.0)
DOWEL_SPACING_MM = 5.0
GRID = 2500                     # points tried over a cut face
MAX_PINS = 24                   # outlines given a pin, largest first
KEY_TRIES = 24                  # places tried for the key pin, far to near


class ConnectorError(ValueError):
    """A refusal written for the person: what is wrong and what to do."""


# ------------------------------------------------------------------ the flat view
# NO_KEY: no room for the key pin. Looked up when used (module __getattr__), so it is in
# the language of that moment rather than of whenever this module was imported.
def __getattr__(name):
    if name == "NO_KEY":
        return i18n.t("engine.connectors.no_key")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# The joins by the words the engine names them with (`word`), and the two sizes a
# diameter is chosen for (`what`), in the forms each sentence needs.
_WORDS = {"pin": "pin", "dowel": "dowel", "snap pin": "snap_pin", "ball joint": "ball_joint", "ball": "ball"}


def _word(word: str, form: str) -> str:
    """`word` ("pin", "ball joint"...) in the form a sentence needs: "acc", "gen", "gen_pl"."""
    slug = _WORDS.get(word)
    if slug is None:
        return word if form != "gen_pl" else word + "s"
    return i18n.t(f"engine.connectors.word.{slug}.{form}")


def _g(x) -> str:
    """A size as the English has always written it ("2.5"); with a decimal comma in Russian."""
    text = f"{x:g}"
    return text if i18n.language() == "en" else text.replace(".", ",")


def _segment_distance(points, a, b):
    """Distance from each point to the nearest of the segments a[i]-b[i] (all 2D)."""
    best = np.full(len(points), np.inf)
    if not len(a):
        return best
    ab = b - a
    length2 = np.maximum((ab * ab).sum(axis=1), 1e-300)
    step = max(1, int(4_000_000 // max(len(a), 1)))
    for start in range(0, len(points), step):
        p = points[start:start + step]
        ap = p[:, None, :] - a[None, :, :]
        t = np.clip((ap * ab[None]).sum(axis=2) / length2[None], 0.0, 1.0)
        nearest = a[None] + t[..., None] * ab[None]
        d = np.sqrt(((p[:, None, :] - nearest) ** 2).sum(axis=2))
        best[start:start + step] = d.min(axis=1)
    return best


def _inside(points, a, b):
    """Even-odd: inside the region the segments bound (outlines and holes alike)."""
    inside = np.zeros(len(points), dtype=bool)
    if not len(a):
        return inside
    step = max(1, int(4_000_000 // max(len(a), 1)))
    for start in range(0, len(points), step):
        p = points[start:start + step]
        y = p[:, 1:2]
        ya, yb = a[None, :, 1], b[None, :, 1]
        crosses = (ya > y) != (yb > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            x_at = a[None, :, 0] + (y - ya) * (b[None, :, 0] - a[None, :, 0]) / (yb - ya)
        hit = crosses & (p[:, 0:1] < x_at)
        inside[start:start + step] = (hit.sum(axis=1) % 2) == 1
    return inside


def _area(ring) -> float:
    x, y = ring[:, 0], ring[:, 1]
    return float((x * np.roll(y, -1) - np.roll(x, -1) * y).sum()) / 2.0


def _edges(rings):
    a = np.concatenate([r for r in rings])
    b = np.concatenate([np.roll(r, -1, axis=0) for r in rings])
    return a, b


def room(rings, points):
    """How far each point is from the nearest edge of the cut face, or -1 outside it."""
    a, b = _edges(rings)
    d = _segment_distance(points, a, b)
    return np.where(_inside(points, a, b), d, -1.0)


def _best_near(rings, point, spacing, rounds: int = 3):
    """Refine a point towards the most room, on ever finer grids around it."""
    best = np.asarray(point, dtype=np.float64)
    best_room = float(room(rings, best[None])[0])
    for _ in range(rounds):
        spacing /= 5.0
        offsets = np.stack(np.meshgrid(np.arange(-5, 6), np.arange(-5, 6)), axis=-1).reshape(-1, 2) * spacing
        tried = best[None] + offsets
        r = room(rings, tried)
        i = int(np.argmax(r))
        if r[i] > best_room:
            best, best_room = tried[i], float(r[i])
    return best, best_room


def outline_groups(rings):
    """
    The cut face's separate outlines, largest first: (area, [its outline ring, then
    the holes in it]). A hole belongs to the smallest outline round it, so an island
    inside a hole is an outline of its own.
    """
    outlines = [i for i, r in enumerate(rings) if _area(r) > 0]
    area = {i: _area(rings[i]) for i in outlines}
    edges = {i: _edges([rings[i]]) for i in outlines}
    own = {i: [rings[i]] for i in outlines}
    for j, r in enumerate(rings):
        if j in area:
            continue
        holder = [i for i in outlines if _inside(r[:1], *edges[i])[0]]
        if holder:
            own[min(holder, key=lambda i: area[i])].append(r)
    return [(area[i], own[i]) for i in sorted(outlines, key=lambda i: -area[i])]


def _grid_in(own, area, total, grid):
    """Points over one outline (its share of `grid`, and its middle), with their room."""
    lo, hi = own[0].min(axis=0), own[0].max(axis=0)
    span = np.maximum(hi - lo, 1e-9)
    count = int(np.clip(grid * area / max(total, 1e-300), 300, grid))
    spacing = float(np.sqrt(span[0] * span[1] / count)) or float(span.max() / 20)
    xs = np.arange(lo[0] + spacing / 2, hi[0], spacing)
    ys = np.arange(lo[1] + spacing / 2, hi[1], spacing)
    points = np.vstack([np.stack(np.meshgrid(xs, ys), axis=-1).reshape(-1, 2), own[0].mean(axis=0)[None]])
    r = room(own, points)
    keep = r > 0
    return points[keep], r[keep], spacing


def hole_room(depth_room, point, hole: float, clearance: float, wall: float) -> float:
    """
    How deep a pin may go into a hole of corner radius `hole` at `point`, the hole `clearance`
    deeper than the pin and `wall` round it (see WALL_RINGS). `depth_room(point, radius)`: how far
    the material goes behind the cut face within `radius` of `point`. A side exactly a wall off is
    not behind it.
    """
    edge = max(wall - 1e-4, 0.0)
    return min(depth_room(point, hole + t * edge) - clearance - wall * float(np.sqrt(max(1.0 - t * t, 0.0)))
               for t in WALL_RINGS)


def depth_for(d: float, fits: float, wall: float, typed=None, word: str = "pin") -> float:
    """
    How deep a pin of `d` goes: as typed, or half as deep again as it is wide (4 to 20
    mm), never past `fits` (what the material behind allows) and never under half its
    width (2 mm at least). Raises ConnectorError, in words, where it cannot.
    """
    least = max(MIN_DEPTH_MM, 0.5 * d)
    room_for = max(np.floor(fits * 2) / 2, 0.0)
    if typed:
        typed = float(typed)
        if typed < least - 1e-9:
            raise ConnectorError(i18n.t("engine.connectors.too_shallow", d=_g(d), word=_word(word, "acc"),
                                        least=_g(least)))
        if typed > fits + 1e-9:
            raise ConnectorError(i18n.t("engine.connectors.too_deep", room=_g(room_for), wall=_g(wall)))
        return typed
    depth = float(min(np.clip(1.5 * d, 4.0, 20.0), room_for))
    if depth < least:
        raise ConnectorError(i18n.t("engine.connectors.too_thin", least=_g(least), wall=_g(wall),
                                    words=_word(word, "gen_pl")))
    return depth


def _key_for(own, points, r, centre, d, depth, clearance, wall, depth_room):
    """The key pin: smaller, as far from the main one as there is room and depth. (pin, note)."""
    dk = round(d * KEY_SHARE * 2) / 2
    if dk < MIN_DIAMETER_MM:
        return None, i18n.t("engine.connectors.smallest_pin")
    need = hole_radius(d / 2 + clearance) + wall
    need_k = hole_radius(dk / 2 + clearance) + wall
    distance = np.linalg.norm(points - centre, axis=1)
    ok = np.flatnonzero((r >= need_k) & (distance >= need + need_k - wall))
    least = max(MIN_DEPTH_MM, 0.5 * dk)
    best = None
    if len(ok):
        order = ok[np.argsort(-distance[ok], kind="stable")]
        for k in order[::max(1, len(order) // KEY_TRIES)][:KEY_TRIES]:   # far to near
            room_for = np.floor(hole_room(depth_room, points[k], need_k - wall, clearance, wall) * 2) / 2
            if room_for >= depth - 1e-9:
                best = (k, depth)
                break
            if room_for >= least and (best is None or room_for > best[1]):
                best = (k, float(room_for))
    if best is None:
        return None, i18n.t("engine.connectors.no_key")
    k, key_depth = best
    return {"x": float(points[k][0]), "y": float(points[k][1]), "d": dk, "depth": key_depth, "role": "key"}, None


def grid_for(grids, k, own, area, total, grid: int = GRID):
    """`_grid_in` for outline `k`, kept in `grids` (a dict, or None) for whatever plans next on this face."""
    if grids is None:
        return _grid_in(own, area, total, grid)
    if k not in grids:
        grids[k] = _grid_in(own, area, total, grid)
    return grids[k]


def plan(rings, *, clearance: float, wall: float, depth_room, diameter=None, depth=None, keyed: bool = True,
         technology: str = "fdm", word: str = "pin", grid: int = GRID, grids=None):
    """
    Where the pins go on a cut face of `rings` (2D, mm; outlines anticlockwise, holes
    clockwise), how wide and how deep. Every outline gets a pin of its own, sized from
    its own room (or as typed); the first gets a smaller key pin as well when `keyed`.
    `depth_room(point, radius)`: how far the material goes behind the cut face within
    `radius` of `point`. Returns ([{x, y, d, depth, role}], outlines left without a
    pin, notes for the person). Raises ConnectorError when no outline takes a pin.
    `grids`: a dict the points tried on each outline are kept in, for labels after.
    """
    groups = outline_groups(rings)
    total = sum(area for area, _ in groups)
    pins, skipped, notes, refusal = [], 0, [], None
    for k, (area, own) in enumerate(groups):
        if sum(p["role"] != "key" for p in pins) >= MAX_PINS:
            skipped += 1
            continue
        try:
            points, r, spacing = grid_for(grids, k, own, area, total, grid)
            if not len(points):
                raise ConnectorError(too_narrow(wall, word))
            centre, most = _best_near(own, points[int(np.argmax(r))], spacing)
            # The widest the face takes, else (on Auto) a narrower one: a narrower hole reaches less far
            # toward where a slanted cut face runs out of material behind it.
            failed = None
            for d in _narrower(sizes(most, clearance, wall, diameter, word), diameter, word):
                try:
                    pin_depth = depth_for(d, hole_room(depth_room, centre, hole_radius(d / 2 + clearance), clearance,
                                                       wall), wall, depth, word)
                    break
                except ConnectorError as why:
                    failed = failed or why
            else:
                raise failed
        except ConnectorError as why:
            refusal = refusal or why
            skipped += 1
            continue
        main = not pins
        pins.append({"x": float(centre[0]), "y": float(centre[1]), "d": d, "depth": pin_depth,
                     "role": "main" if main else "extra"})
        if main and keyed:
            key, note = _key_for(own, points, r, centre, d, pin_depth, clearance, wall, depth_room)
            if key:
                pins.append(key)
            else:
                notes.append(note)
    if not pins:
        raise refusal or ConnectorError(too_narrow(wall, word))
    if skipped > 0 and len(groups) - skipped >= MAX_PINS:
        notes.append(i18n.t("engine.connectors.largest_only", count=MAX_PINS))
    if technology == "fdm" and min(p["d"] for p in pins) < 3.0:
        notes.append(i18n.t("engine.connectors.thin_pin"))
    return pins, skipped, notes


class Behind:
    """
    The material behind one side of a cut face: how far it goes from the cut plane
    within a circle, measured exactly against every face over that circle (the lowest
    point of each face there), so nothing slips between samples.
    `flat`: each corner in the cut's flat view; `height`: how far each corner is from
    the plane into this side (mm); `faces`: this side's faces.
    """

    def __init__(self, flat, height, faces, eps: float = 1e-9):
        faces = np.asarray(faces, dtype=np.int64)
        faces = faces[height[faces].max(axis=1) > eps]        # faces lying in the plane hold nothing
        self.flat, self.height, self.faces = flat, height, faces
        x, y = flat[:, 0][faces], flat[:, 1][faces]
        self.lo = np.column_stack([x.min(axis=1), y.min(axis=1)])
        self.hi = np.column_stack([x.max(axis=1), y.max(axis=1)])

    def within(self, centre, radius: float) -> float:
        cx, cy = float(centre[0]), float(centre[1])
        near = np.flatnonzero((self.hi[:, 0] >= cx - radius) & (self.lo[:, 0] <= cx + radius)
                              & (self.hi[:, 1] >= cy - radius) & (self.lo[:, 1] <= cy + radius))
        if not len(near):
            return float("inf")
        f = self.faces[near]
        p = self.flat[f] - np.array([cx, cy])                  # (k, 3, 2), the circle's centre at 0
        h = self.height[f]
        best = np.inf
        # Along each edge, the part inside the circle: its two ends.
        a, b = p, np.roll(p, -1, axis=1)
        ha, dh = h, np.roll(h, -1, axis=1) - h
        e = b - a
        A = (e * e).sum(axis=2)
        B = 2.0 * (a * e).sum(axis=2)
        C = (a * a).sum(axis=2) - radius * radius
        point = A <= 1e-300
        disc = B * B - 4.0 * A * C
        root = np.sqrt(np.maximum(disc, 0.0))
        A2 = np.where(point, 1.0, 2.0 * A)
        t0 = np.where(point, 0.0, (-B - root) / A2)
        t1 = np.where(point, 0.0, (-B + root) / A2)
        lo, hi = np.maximum(t0, 0.0), np.minimum(t1, 1.0)
        ok = np.where(point, C <= 0, disc >= 0) & (lo <= hi)
        if ok.any():
            best = min(best, float(np.minimum(ha + lo * dh, ha + hi * dh)[ok].min()))
        # Inside a face: the point of the circle where the face is lowest, if it is on the face.
        e1, e2 = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
        det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
        good = np.abs(det) > 1e-12 * np.maximum(A.max(axis=1), 1e-300)
        det = np.where(good, det, 1.0)
        dh1, dh2 = h[:, 1] - h[:, 0], h[:, 2] - h[:, 0]
        gx = (dh1 * e2[:, 1] - dh2 * e1[:, 1]) / det
        gy = (dh2 * e1[:, 0] - dh1 * e2[:, 0]) / det
        g = np.hypot(gx, gy)
        g_safe = np.where(g > 0, g, 1.0)
        qx = np.where(g > 0, -radius * gx / g_safe, 0.0) - p[:, 0, 0]
        qy = np.where(g > 0, -radius * gy / g_safe, 0.0) - p[:, 0, 1]
        s = (qx * e2[:, 1] - qy * e2[:, 0]) / det
        t = (e1[:, 0] * qy - e1[:, 1] * qx) / det
        inside = good & (s >= 0) & (t >= 0) & (s + t <= 1)
        if inside.any():
            best = min(best, float((h[:, 0] + s * dh1 + t * dh2)[inside].min()))
        return float(best)

    def within_box(self, centre, half_w: float, half_h: float, angle: float) -> float:
        """
        As `within`, over a rectangle: `half_w` along `angle` (in the flat view) and
        `half_h` across it, centred on `centre`. Exact: the lowest point of each face over
        the box is a corner of the face inside it, a corner of the box on the face, or
        where an edge of the face crosses the box's edge.
        """
        cx, cy = float(centre[0]), float(centre[1])
        reach = float(np.hypot(half_w, half_h))
        near = np.flatnonzero((self.hi[:, 0] >= cx - reach) & (self.lo[:, 0] <= cx + reach)
                              & (self.hi[:, 1] >= cy - reach) & (self.lo[:, 1] <= cy + reach))
        if not len(near):
            return float("inf")
        f = self.faces[near]
        c, s_ = np.cos(angle), np.sin(angle)
        q = self.flat[f] - np.array([cx, cy])
        p = np.stack([q[..., 0] * c + q[..., 1] * s_, -q[..., 0] * s_ + q[..., 1] * c], axis=-1)   # box frame
        h = self.height[f]
        best = np.inf
        # Each edge's part inside the box (Liang-Barsky): its two ends.
        a, d = p, np.roll(p, -1, axis=1) - p
        dh = np.roll(h, -1, axis=1) - h
        t0, t1 = np.zeros(h.shape), np.ones(h.shape)
        ok = np.ones(h.shape, dtype=bool)
        for axis, half in ((0, half_w), (1, half_h)):
            dd = d[..., axis]
            flat = np.abs(dd) < 1e-12
            ok &= ~(flat & (np.abs(a[..., axis]) > half))
            safe = np.where(flat, 1.0, dd)
            ta, tb = (-half - a[..., axis]) / safe, (half - a[..., axis]) / safe
            t0 = np.where(flat, t0, np.maximum(t0, np.minimum(ta, tb)))
            t1 = np.where(flat, t1, np.minimum(t1, np.maximum(ta, tb)))
        ok &= t0 <= t1
        if ok.any():
            best = min(best, float(np.minimum(h + t0 * dh, h + t1 * dh)[ok].min()))
        # The box's corners that lie on a face.
        e1, e2 = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
        det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
        good = np.abs(det) > 1e-12 * np.maximum((e1 * e1).sum(axis=1), 1e-300)
        det = np.where(good, det, 1.0)
        dh1, dh2 = h[:, 1] - h[:, 0], h[:, 2] - h[:, 0]
        for kx, ky in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            qx, qy = kx * half_w - p[:, 0, 0], ky * half_h - p[:, 0, 1]
            u_ = (qx * e2[:, 1] - qy * e2[:, 0]) / det
            v_ = (e1[:, 0] * qy - e1[:, 1] * qx) / det
            on = good & (u_ >= 0) & (v_ >= 0) & (u_ + v_ <= 1)
            if on.any():
                best = min(best, float((h[:, 0] + u_ * dh1 + v_ * dh2)[on].min()))
        return float(best)


# ------------------------------------------------------------------ the shapes
def ring(centre, u, v, radius: float, segments: int = SEGMENTS):
    """Corners round `centre` in the plane of u and v, anticlockwise seen from u x v."""
    angle = np.arange(segments) * (2 * np.pi / segments)
    return (np.asarray(centre, dtype=np.float64)[None]
            + radius * (np.cos(angle)[:, None] * u[None] + np.sin(angle)[:, None] * v[None]))


def hole_radius(radius: float, segments: int = SEGMENTS) -> float:
    """Corner radius of a polygon whose flat sides lie on a circle of `radius`."""
    return radius / np.cos(np.pi / segments)


def tube(a, b):
    """Faces joining ring a to ring b, corner for corner (ids)."""
    a, b = np.asarray(a), np.asarray(b)
    a1, b1 = np.roll(a, -1), np.roll(b, -1)
    return np.concatenate([np.column_stack([a, a1, b1]), np.column_stack([a, b1, b])])


def fan(ring_ids, centre_id):
    ring_ids = np.asarray(ring_ids)
    return np.column_stack([np.full(len(ring_ids), centre_id), ring_ids, np.roll(ring_ids, -1)])


def orient(vertices, faces, want):
    """Turn each face whose normal points against `want` (one direction per face)."""
    faces = np.array(faces, dtype=np.int64)
    if not len(faces):
        return faces
    t = vertices[faces]
    normal = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    flip = (normal * want).sum(axis=1) < 0
    faces[flip] = faces[flip][:, ::-1]
    return faces


def _limits(word: str):
    """(smallest, largest, smallest on Auto, largest on Auto, what it is called) for a kind."""
    if word == "ball joint":
        return BALL_MIN_MM, BALL_MAX_MM, BALL_MIN_MM, BALL_MAX_MM, "ball"
    return MIN_DIAMETER_MM, MAX_DIAMETER_MM, 3.0, 10.0, "pin"


def _narrower(d: float, typed, word: str) -> list:
    """`d`, then (with no size typed) every half millimetre down to the smallest there is."""
    if typed:
        return [d]
    least = _limits(word)[0]
    return [d - 0.5 * k for k in range(int(np.floor((d - least) * 2 + 1e-9)) + 1)]


def sizes(most_room: float, clearance: float, wall: float, diameter=None, word: str = "pin"):
    """
    A pin's (or a ball's) diameter: as asked, or about half the room at the best point,
    rounded to half a millimetre and kept between 3 and 10 mm (a ball: 4 to 16; down to
    the smallest where no more fits), never more than fits with its clearance and wall
    round it, measured to the hole's corners. Raises ConnectorError when not even the
    smallest fits.
    """
    least, most, auto_lo, auto_hi, what = _limits(word)
    fits = 2.0 * ((most_room - wall) * np.cos(np.pi / SEGMENTS) - clearance)
    if diameter:
        d = float(diameter)
        if not least <= d <= most:
            raise ConnectorError(i18n.t("engine.connectors.choose_size", what=_word(what, "acc"), least=_g(least),
                                        most=_g(most)))
        if d > fits + 1e-9:
            if fits >= least:
                raise ConnectorError(i18n.t("engine.connectors.does_not_fit", d=_g(d), what=_word(what, "nom"),
                                            wall=_g(wall), largest=_g(np.floor(fits * 2) / 2)))
            raise ConnectorError(too_narrow(wall, word))
        return d
    if fits < least:
        raise ConnectorError(too_narrow(wall, word))
    d = float(np.clip(np.round(most_room * 0.5 * 2) / 2, auto_lo, auto_hi))
    return float(min(d, np.floor(fits * 2) / 2))


# ------------------------------------------------------------------ revolved shapes
def _arc(cx_h, radius, h_from, h_to, steps=ARC):
    """(r, h) points on a circle of `radius` round the axis point at height cx_h, from height
    h_from to h_to (both on the circle), the right-hand half (r >= 0)."""
    a0 = np.arcsin(np.clip((h_from - cx_h) / radius, -1.0, 1.0))
    a1 = np.arcsin(np.clip((h_to - cx_h) / radius, -1.0, 1.0))
    angles = np.linspace(a0, a1, steps + 1)
    return [(float(radius * np.cos(a)), float(cx_h + radius * np.sin(a))) for a in angles]


def snap_profiles(d: float, depth: float, clearance: float, technology: str = "fdm"):
    """
    A snap pin as two outlines turned round its axis, (radius, height) from the cut face
    outward: the peg, with a ridge near its tip, and the hole, with the groove the ridge
    clicks into (the clearance all round it once in). The last point of each is on the
    axis: the end. Returns (peg, hole, ridge proud of the hole wall in mm).
    """
    r, c = d / 2, clearance
    proud = SNAP_PROUD_MM.get(technology, 0.3)
    bump = c + proud                                   # the ridge, out from the peg
    if depth < 2 * bump + 0.6 - 1e-9:
        raise ConnectorError(i18n.t("engine.connectors.snap_short", depth=_g(depth), clearance=_g(c),
                                    least=_g(np.ceil((2 * bump + 0.6) * 2) / 2)))
    at = float(max(2 * bump + 0.5, 0.6 * depth))       # the ridge's crest, from the face
    at = min(at, depth - bump - 0.3)
    peg = [(r, 0.0), (r, at - bump), (r + bump, at), (r, at + bump), (r, depth), (0.0, depth)]
    h = r + c
    hole = [(h, 0.0), (h, at - bump), (h + bump, at), (h, at + bump), (h, depth + c), (0.0, depth + c)]
    return peg, hole, proud


def ball_profiles(ball: float, clearance: float, technology: str = "fdm"):
    """
    A ball joint as two outlines turned round the axis, (radius, height) from each cut
    face outward: the ball on its neck (lower part) and the socket (upper part), with
    the parts `gap` apart once joined. The socket's mouth is BALL_GRIP_MM narrower across
    than the ball, so the ball clicks past it and stays. Returns (ball, socket, facts).
    """
    R, c = ball / 2, clearance
    Rs = R + c
    grip = BALL_GRIP_MM.get(technology, 0.3)
    mouth = R - grip / 2                               # radius of the socket's mouth
    neck = BALL_NECK * R
    below = float(np.sqrt(max(Rs * Rs - mouth * mouth, 0.0)))   # mouth below the ball's centre
    gap = float(max(BALL_GAP_MM, np.sqrt(max(R * R - neck * neck, 0.0)) - below + 0.5))
    centre = gap + below                               # from the lower cut face
    neck_top = centre - float(np.sqrt(R * R - neck * neck))
    ball_shape = [(neck, 0.0)] + _arc(centre, R, neck_top, centre + R)
    ball_shape[-1] = (0.0, centre + R)
    socket = _arc(below, Rs, 0.0, below + Rs)          # from the upper cut face
    socket[0] = (mouth, 0.0)
    socket[-1] = (0.0, below + Rs)
    # How far it tilts before the neck meets the mouth's rim (the faces may meet sooner).
    tilt = np.degrees(np.arctan2(mouth, below) - np.arcsin(min(1.0, (neck + c) / Rs)))
    facts = {"gap": gap, "neck": 2 * neck, "mouth": 2 * mouth, "height": centre + R,
             "socket_depth": below + Rs, "tilt": float(max(0.0, tilt)), "grip": grip}
    return ball_shape, socket, facts


def revolved(profile, centre, n, u, v, start: int, cavity: bool):
    """
    Corners and faces of `profile` ((r, h) pairs, the first on the cut face, the last on
    the axis) turned round the axis through `centre` along `n`. Corners are numbered from
    `start`; faces face out of the solid (`cavity`: into the hollow, as a hole's walls
    do). Returns (corners, faces, ids of the ring on the cut face).
    """
    corners, faces, rings = [], [], []
    count = start
    for r, h in profile[:-1]:
        pts = ring(centre + n * h, u, v, hole_radius(r))
        corners.append(pts)
        rings.append(np.arange(count, count + len(pts)))
        count += len(pts)
    apex_r, apex_h = profile[-1]
    corners.append((centre + n * apex_h)[None])
    apex = count
    allp = np.vstack(corners)
    sign = -1.0 if cavity else 1.0

    def want(face_ids, a, b):
        (r0, h0), (r1, h1) = a, b
        nr, nh = (h1 - h0), -(r1 - r0)                   # the outline's outward normal
        mid = allp[face_ids - start].mean(axis=1) - centre
        radial = mid - np.outer(mid @ n, n)
        lengths = np.linalg.norm(radial, axis=1, keepdims=True)
        radial = radial / np.maximum(lengths, 1e-12)
        return sign * (nr * radial + nh * n[None])

    for k in range(len(rings) - 1):
        f = tube(rings[k], rings[k + 1])
        faces.append(orient(allp, f - start, want(f, profile[k], profile[k + 1])) + start)
    f = fan(rings[-1], apex)
    faces.append(orient(allp, f - start, want(f, profile[-2], profile[-1])) + start)
    return allp, np.vstack(faces), rings[0]


def too_narrow(wall: float, word: str = "pin") -> str:
    least, _, _, _, what = _limits(word)
    return i18n.t("engine.connectors.too_narrow", what=_word(what, "gen"), least=_g(least), wall=_g(wall),
                  words=_word(word, "gen_pl"))
