"""
The full-motion ball joint ("posable"): a ball on a neck, with both cut faces shaped so
the limb can tilt a long way before anything touches (docs/design/PART_CUTTING.md §4).

Today's ball joint (engine/connectors.py `ball_profiles`) keeps the cut faces flat, so
their edges meet after 16 to 19 degrees. Here every surface that could meet is a sphere
about the middle of the ball, C, and a sphere turning about its own middle goes nowhere:

* the body's cut face becomes a hollow of radius `hollow_radius`;
* the limb's end is rounded to `end_radius`, a little smaller, so it sits in the hollow;
* the ball sits in a socket inside the limb, whose mouth is a little narrower than the ball;
* from the mouth outwards the limb is opened just as far as the neck sweeps at full tilt
  and no further. (The trial opened a plain cone out from C. That took the rim off thick
  limbs, which is why its gap at the edge grew to 3.3 mm; this opening leaves the rim.)

**The limb takes its rounded end from the body.** The rounding is not a shape added to the
limb: it is the piece of the model just below the cut, inside the end sphere, moved from
one part to the other. So the limb goes on in the model's own surface, with its own
texture and colour, right down to a seam about a third of a millimetre wide, whatever
the outline is (oval, lopsided, tapering, leaning), and a body wider than the limb loses
a round dimple under the limb and nothing else.

**Words used here.** The *ball part* carries the ball and the hollow; the *socket part*
has the socket and the rounded end. `flip` False: the ball is on the lower part. In the
working frame everything is in millimetres, C is the origin and z runs along the cut's
normal from the ball part into the socket part, so the cut plane is z = -height.

**How far it tilts** is measured on the finished parts, not taken from the plan (`tilt`).
Turning about C never changes a point's distance from C, so a point can only ever touch
points at its own distance: that is what makes it safe to leave most of the model out,
and it is used twice, independently (see `tilt`).

Every angle and millimetre here is geometry. Nothing has been printed: whether a joint
of these sizes holds a pose, or clicks, in real plastic or resin is not known.
"""
from __future__ import annotations

import numpy as np

from engine import connectors as CON

KIND = "posable"
FITS = ("hold", "free")
# Clearance, each side, mm. The design's table ("Clearance and the fit test strip"): Poseable
# 0.15 to 0.20 in filament and 0 to 0.2 in resin; Free 0.30 to 0.40 in filament and above
# 0.3 in resin. Within those ranges the pick is ours: the tight end for a filament joint
# that should hold (the smallest ball in the table also needs it to reach 40 degrees),
# the middle for the others, and 0.35 for a free resin joint.
CLEARANCE_MM = {("fdm", "hold"): 0.15, ("fdm", "free"): 0.35,
                ("resin", "hold"): 0.10, ("resin", "free"): 0.35}
CLEARANCE_MAX_MM = 0.6          # our choice: beyond it the mouth opens so far that little tilt is left
NECK_SHARE = 0.40               # the neck's width as a share of the ball's: the design
# The ball sizes the app already offers (4 to 16 mm), and how much narrower than the ball the
# mouth is (0.3 mm across in filament, 0.2 in resin): the same as today's ball joint.
BALL_MIN_MM, BALL_MAX_MM = CON.BALL_MIN_MM, CON.BALL_MAX_MM
GRIP_MM = CON.BALL_GRIP_MM
# The rest are our own choices, none of them tried in a print.
FACE_EXTRA_MM = 0.10            # between the shaped faces, on top of the clearance: the ball can move by
#                                 the clearance in its socket, and the faces must still not rub
COVER_MM = 0.05                 # the limb's rounded end reaches this far past the outline's furthest point
RIM_MM = 0.6                    # the least width left at the limb's rim, between its skin and the opening
SIDE_SPARE_DEG = 2.0            # the sides of a straight limb would meet this much after the neck stops it
RISE_MAX = 0.75                 # the ball's middle, above the cut, at most this share of the outline's reach
NECK_LONG, NECK_TOO_LONG = 3.0, 5.0   # the neck's length in neck widths: mentioned, refused
WALL_MM = 1.2                   # three 0.4 mm lines; the service hands its printer's own wall
ROOT_MM = 0.5                   # how far the neck goes into the body under the hollow
SAG_MM = 0.008                  # the furthest a flat facet lies from the round it stands for
OFF_CENTRE = 0.9                # the ball may leave the roomiest point for a more central one with this
#                                 share of its room: the further the furthest edge, the bigger the hollow
GOOD_TILT_DEG = 40.0            # the design's mark for a finished posable joint (§7, stage 2)
HAIR_MM = 1e-3                  # see _tools
GAP_TOLD_MM = 1.5               # a gap at the edge wider than this is mentioned (today's joint shows 1.5 to 4.8)
OVAL = 1.1                      # a limb this much further across one way than the other is called oval
GAP_SHARE = 0.5                 # more than this share of the ball all the way round: refused, the faces no longer meet
SPECK_MM = 0.5                  # a window or a crumb this near the rim is surface detail, not a hole
DIRECTIONS = 12

# What made each face (`made` in a shaped part). SKIN is the model's own surface; CEILING is
# where the hollow's flat top cut into a part of the body that rises beside the limb.
SKIN, BALL, NECK, HOLLOW, SOCKET, OPENING, END, CEILING = range(8)
_INNER = 9                      # faces inside the solids being joined: none may be left
_STRAY = 10                     # the far side of the opening tool: it must meet nothing


class JointError(ValueError):
    """
    The joint cannot be made here; the message says why and what to do, `code` which kind of thing it is.
    From `plan`: `limits`, the ball sizes that can be made at this place (None where none can), and
    `flip`, the side they are for.
    """

    def __init__(self, message, code: str = "other"):
        super().__init__(message)
        self.code = code                                 # posable_size, posable_room, folded or other
        self.limits, self.flip = None, None


# The outline of the cut crosses itself: each part's face is then closed with triangles of its own and some
# of them lie over each other, which a flat joint never notices. Repair does not unfold a surface.
FOLDED = ("The model's surface folds over itself where this cut goes, so a posable ball cannot be made here. Move the "
          "cut a little along the limb, or use a locking tab or pins.")


# ------------------------------------------------------------------ the plan
def _smallest_opening(d, c, grip):
    """(the mouth's angle from the axis, the tilt at which the neck meets the mouth), radians."""
    R = d / 2
    mouth = np.arcsin((R - grip / 2) / (R + c))
    return float(mouth), float(mouth - np.arcsin(NECK_SHARE * R / (R + c)))


def _edge_gaps(reach, end, hollow, half_neck, theta):
    """The gap at the edge along a straight wall `reach` from the axis (mm, per point)."""
    reach = np.minimum(reach, end * (1 - 1e-12))
    round_rim = -np.sqrt(end * end - reach * reach)
    opened_rim = -(reach - half_neck / np.cos(theta)) / np.tan(theta)     # where the opening meets the wall
    return np.maximum(round_rim, opened_rim) + np.sqrt(hollow * hollow - reach * reach)


def _gap_words(most, joint):
    """The gap at the edge, why it is there and what to do. `joint`: how wide the limb is each way."""
    oval = joint["reach_mm"] > OVAL * joint["thickness_mm"] / 2
    return (f"A gap of up to about {most:.1f} mm will show at this joint's edge, "
            + ("because the limb is wider one way than the other here. Cut where it is rounder, or choose a locking "
               "tab." if oval else
               "because the limb leans or changes shape here. Turn the cut square to the limb, or choose a locking tab."))


def rim_gap(points, faces, frame, joint, start, mm: float = 1.0):
    """
    The widest gap the finished joint will show at its edge (mm), found before anything is cut: the
    body's edge is where the hollow's sphere comes out through the model's skin, and the limb's is
    where the sphere of its rounded end does, or its opening. `points`, `faces`: the model, whole;
    `start`: one True per face, those the cut goes through. None where the skin has no such edge.

    The plan's own figure takes the limb for straight and square to the cut: right for an oval,
    and 2.4 mm short for a limb that leans 35 degrees.
    """
    from scipy.spatial import cKDTree

    fr = _Frame(frame, joint, joint["flip"], mm)
    far, end = joint["hollow_radius_mm"], joint["end_radius_mm"]
    theta = np.radians(joint["opening_deg"])
    # Only what is near the joint is turned into its own frame: the rest of the model is most of it.
    around, reach = fr.back(np.zeros((1, 3)))[0], (far + 1e-6) / mm
    side = np.zeros(len(points), dtype=np.uint8)
    for axis in range(3):
        side |= ((points[:, axis] < around[axis] - reach) * (1 << 2 * axis)).astype(np.uint8)
        side |= ((points[:, axis] > around[axis] + reach) * (2 << 2 * axis)).astype(np.uint8)
    rows = np.flatnonzero((side[faces[:, 0]] & side[faces[:, 1]] & side[faces[:, 2]]) == 0)
    if not len(rows):
        return None
    t = fr.to(points[faces[rows]].reshape(-1, 3)).reshape(-1, 3, 3)
    close = _origin_distance(t) < far
    rows, t = rows[close], t[close]
    if not len(rows):
        return None
    # The skin joined to the cut inside the hollow, not whatever else comes near.
    piece = _pieces(None, np.unique(faces[rows], return_inverse=True)[1].reshape(-1, 3))
    t = t[np.isin(piece, np.unique(piece[np.asarray(start)[rows]]))]
    # A face of a coarse model can reach right across the joint: cut up where it is near, until its
    # edges are short beside the rim.
    fine, short = [], far / 15
    for _ in range(14):
        edges = np.linalg.norm(t - np.roll(t, -1, axis=1), axis=2)
        long = edges.max(axis=1) > short
        fine.append(t[~long])
        t = t[long]
        if not len(t) or len(t) > 200_000:
            break
        k, row = np.argmax(edges[long], axis=1), np.arange(len(t))      # halved across its longest edge
        p, q, r = t[row, k], t[row, (k + 1) % 3], t[row, (k + 2) % 3]
        m = (p + q) / 2
        t = np.concatenate([np.stack([p, m, r], axis=1), np.stack([m, q, r], axis=1)])
        t = t[_origin_distance(t) < far]
    t = np.concatenate(fine + [t])

    def edge(value):
        """Points along where `value` is nought on those faces."""
        h = value(t)
        ends = []
        for i in range(3):
            one, two = h[:, i], h[:, (i + 1) % 3]
            cross = (one < 0) != (two < 0)
            share = np.where(cross, one / np.where(cross, one - two, 1.0), np.nan)
            ends.append(t[:, i] + share[:, None] * (t[:, (i + 1) % 3] - t[:, i]))
        ends = np.stack(ends, axis=1)
        met = np.isfinite(ends[:, :, 0])
        pairs = ends[met.sum(axis=1) == 2]
        pairs = pairs[np.isfinite(pairs[:, :, 0])].reshape(-1, 2, 3)
        along = np.linspace(0, 1, 5)[:, None, None]
        return (pairs[:, 0] * (1 - along) + pairs[:, 1] * along).reshape(-1, 3)

    def body(x):                                         # the body is left outside the hollow
        return np.linalg.norm(x, axis=2) - far

    def limb(x):                                         # the limb: inside its rounded end, clear of its opening
        cone = x[:, :, 2] + (np.hypot(x[:, :, 0], x[:, :, 1]) - joint["neck_mm"] / 2 / np.cos(theta)) / np.tan(theta)
        return np.minimum(end - np.linalg.norm(x, axis=2), cone)

    a, b = edge(body), edge(limb)
    a = a[a[:, 2] < 0]                                   # above the ball's middle the hollow meets nothing
    if not len(a) or not len(b):
        return None
    return float(cKDTree(b).query(a)[0].max())


def _highest(depth, p, reach):
    """
    How high above the cut a ball of `reach` (the socket and its wall) can have its middle,
    from how far the material goes within a circle round the axis. Asked ring by ring: one
    question over the whole width would refuse a leaning or rounded limb that has the room.
    """
    rings = np.linspace(0.0, reach, 9)
    return min(float(depth(p, out)) - float(np.sqrt(reach * reach - inner * inner))
               for inner, out in zip(rings[:-1], rings[1:]))


def _place(own, area, at):
    """Where the axis goes on the cut face: (point, room to the nearest edge, reach to the furthest)."""
    ring = own[0]

    def reach(points):
        return np.sqrt(((points[:, None] - ring[None]) ** 2).sum(axis=2)).max(axis=1)

    if len(ring) > 400:                                  # only the outline's own hull can be furthest
        from scipy.spatial import ConvexHull, QhullError
        try:
            ring = ring[ConvexHull(ring).vertices]
        except QhullError:
            pass
    if at is not None:
        p = np.asarray(at, dtype=np.float64).reshape(1, 2)
        return p[0], float(CON.room(own, p)[0]), float(reach(p)[0])
    points, r, spacing = CON._grid_in(own, area, area, CON.GRID)
    if not len(points):
        return own[0].mean(axis=0), 0.0, float(reach(own[0].mean(axis=0)[None])[0])
    _, most = CON._best_near(own, points[int(np.argmax(r))], spacing)
    # Asking only for the most room would put the ball at any point along a long oval, or off
    # in the fat end of a lopsided outline, and the hollow must reach the furthest edge.
    ok = r >= OFF_CENTRE * most
    if not ok.any():
        ok = r >= r.max()
    points, r = points[ok], r[ok]
    far = reach(points)
    best = points[int(np.argmin(far))]
    best_far = float(far.min())
    for _ in range(4):
        spacing /= 4.0
        steps = np.stack(np.meshgrid(np.arange(-4, 5), np.arange(-4, 5)), axis=-1).reshape(-1, 2) * spacing
        tried = best[None] + steps
        f = np.where(CON.room(own, tried) >= OFF_CENTRE * most, reach(tried), np.inf)
        i = int(np.argmin(f))
        if f[i] < best_far:
            best, best_far = tried[i], float(f[i])
    return best, float(CON.room(own, best[None])[0]), best_far


def middle(rings):
    """Where `plan` puts the ball when it is not told: (u, v), or None where the outline takes none anyway."""
    groups = CON.outline_groups([np.asarray(r, dtype=np.float64) for r in rings])
    if len(groups) != 1 or len(groups[0][1]) > 1:
        return None
    area, own = groups[0]
    point, near, _ = _place(own, area, None)
    return tuple(point) if near > 0 else None


def plan(rings, depth_room, technology: str = "fdm", fit: str = "hold", ball_mm=None, clearance_mm=None,
         wall: float = WALL_MM, flip: bool = False, at=None, sizes: bool = True) -> dict:
    """
    The joint for a real cut outline, worked out or refused in words (JointError). All in mm.

    `rings`: the cut face's outlines in the frame's flat view, measured from frame.origin
    along frame.u and frame.v; outlines anticlockwise, holes clockwise.
    `sizes`: work out "limits", the sizes that can be made here (most of the time it takes).
    `depth_room`: how far the material goes behind the cut face within `radius` of a point,
    `f(point, radius)`: a pair (lower part, upper part), or one function for both.
    `at`: (u, v) puts the ball there instead of where there is most room.

    Returns the joint, as `shape`, `tilt`, `pull_out` and `peg` take it.
    """
    if fit not in FITS:
        raise JointError("Choose Poseable or Free for this joint.")
    if technology not in CON.BALL_GRIP_MM:
        raise JointError("The joint needs to know whether the printer uses filament or resin.")
    c = CLEARANCE_MM[technology, fit] if clearance_mm is None else float(clearance_mm)
    if not 0.0 <= c <= CLEARANCE_MAX_MM:
        raise JointError(f"Choose a clearance from 0 to {CLEARANCE_MAX_MM:g} mm for a posable ball: with more, the "
                         "ball would leave its socket.", "posable_size")
    wall, grip = float(wall), GRIP_MM[technology]
    lower, upper = depth_room if isinstance(depth_room, (tuple, list)) else (depth_room, depth_room)
    ball_side, socket_side = (upper, lower) if flip else (lower, upper)

    rings = [np.asarray(r, dtype=np.float64) for r in rings]
    groups = CON.outline_groups(rings)
    if not groups:
        raise JointError("The cut has no face to put a joint on. Move the cut so it passes through the model.")
    if len(groups) > 1:
        raise JointError(f"A posable ball joins one limb, and this cut passes through {len(groups)} separate places. "
                         "Move the cut so it crosses one arm, leg or neck only, or use pins.")
    area, own = groups[0]
    if len(own) > 1:
        raise JointError("The model is hollow where this cut goes, so there is no solid middle to hold a ball. Join "
                         "the parts before hollowing the model, or use pins.")
    p, near, far = _place(own, area, at)
    if near <= 0:
        raise JointError("The ball is outside the cut face. Move it in, or let its place be worked out.", "posable_room")

    # The largest ball with its clearance and a wall round it.
    most = min(2.0 * (near - wall - c), BALL_MAX_MM)
    if most < BALL_MIN_MM - 1e-9:
        raise JointError(f"This cut is too narrow for a posable ball: a {BALL_MIN_MM:g} mm ball with {wall:g} mm of wall "
                         f"round it needs a limb {2 * (BALL_MIN_MM / 2 + wall + c):.1f} mm thick, and this one is "
                         f"{2 * near:.1f} mm. Move the cut to a thicker place, or use a pin.", "posable_size")

    ring = own[0]
    along = [ring]                                       # the outline, and points along its long edges
    step = np.roll(ring, -1, axis=0) - ring
    for t in np.linspace(0, 1, 9)[1:-1]:
        along.append(ring + t * step)
    reach = np.linalg.norm(np.vstack(along) - p, axis=1)
    gap = c + FACE_EXTRA_MM
    sections = _sections(1.3 * far + gap)
    cover = (far + COVER_MM) / np.cos(np.pi / sections)
    tried = {}

    def size(d):
        """How a ball `d` across would sit: (what is wrong with it as a JointError, or None; the rest)."""
        d = float(d)
        if d in tried:
            return tried[d]
        R, Rs = d / 2, d / 2 + c
        half_neck = NECK_SHARE * R
        mouth, theta = _smallest_opening(d, c, grip)
        low = np.tan((theta + np.radians(SIDE_SPARE_DEG)) / 2)
        high = min(RISE_MAX, (far - RIM_MM - half_neck / np.cos(theta)) / np.tan(theta) / far)
        highest = _highest(socket_side, p, Rs + wall)
        hollow_room = float(ball_side(p, half_neck + wall))
        best = None
        # How high the ball sits above the cut. Higher: a narrower gap at the edge of a round
        # limb, a shallower hollow and a sturdier lip; but a deeper socket. For a long oval the
        # narrow sides want it lower. So: try them, keep the smallest gap among those that fit.
        for rise in np.linspace(low, max(low, high), 12):
            h = rise * far
            end = float(np.hypot(cover, h))
            hollow = end + gap
            fits_socket = h <= highest + 1e-9
            fits_hollow = hollow - h + wall <= hollow_room + 1e-9
            neck_long = (hollow - np.sqrt(R * R - half_neck * half_neck)) / (2 * half_neck)
            gaps = _edge_gaps(reach, end, hollow, half_neck, theta)
            row = (not (fits_socket and fits_hollow), float(gaps.max()))
            if best is None or row < best[0]:
                best = (row, h, end, hollow, fits_socket, fits_hollow, neck_long, gaps)
        (bad, _), h, end, hollow, fits_socket, fits_hollow, neck_long, gaps = best
        why = None
        if bad:
            side = "behind the ball" if not fits_hollow else "for the socket"
            need = hollow - h + wall if not fits_hollow else low * far + Rs + wall
            have = hollow_room if not fits_hollow else highest + Rs + wall
            part = ("lower" if (side == "behind the ball") != bool(flip) else "upper")
            why = JointError(f"There is not enough material {side}: a {d:g} mm ball needs {need:.1f} mm of the "
                             f"{part} part next to the cut, and there is {max(have, 0.0):.1f} mm. Move the cut to "
                             "a thicker place, " + ("choose a smaller ball, " if d > BALL_MIN_MM else "")
                             + "put the ball on the other part, or use a pin.", "posable_room")
        elif neck_long > NECK_TOO_LONG:
            why = JointError(f"This cut is too wide for a {d:g} mm ball: its neck would be {2 * half_neck:.1f} mm "
                             f"thick and {neck_long * 2 * half_neck:.0f} mm long. "
                             + ("Choose a bigger ball, move" if d + 0.5 <= most else "Move")
                             + " the cut to a narrower place, or use a locking tab or pins.", "posable_size")
        tried[d] = why, (d, R, Rs, half_neck, mouth, theta, h, end, hollow, neck_long, gaps)
        return tried[d]

    half = [k / 2 for k in range(int(round(2 * BALL_MIN_MM)), int(np.floor(most * 2 + 1e-9)) + 1)]

    def limits(d):
        """
        The smallest and largest ball that can be made here, to half a millimetre, round one (`d`) that
        can: every size offered has been asked for itself. A width alone says more than the socket allows.
        """
        out = []
        for row in ([x for x in reversed(half) if x <= d], [x for x in half if x >= d]):
            good, bad = -1, len(row)                     # the further from it, the less it fits
            while bad - good > 1:
                at_ = (good + bad) // 2
                good, bad = (at_, bad) if size(row[at_])[0] is None else (good, at_)
            out.append(float(row[good] if good >= 0 else d))
        return out

    def refuse(why):
        """With the sizes that can be made, where any can."""
        if sizes:
            fits = next((x for x in reversed(half) if size(x)[0] is None), None)
            why.limits = None if fits is None else limits(fits)
        raise why

    if ball_mm:
        d = float(ball_mm)
        if not BALL_MIN_MM <= d <= BALL_MAX_MM:
            refuse(JointError(f"Choose a ball between {BALL_MIN_MM:g} and {BALL_MAX_MM:g} mm across.", "posable_size"))
        if d > most + 1e-9:
            fits = next((x for x in reversed(half) if size(x)[0] is None), half[-1])
            refuse(JointError(f"A {d:g} mm ball does not fit this limb with {wall:g} mm of wall round it. The largest "
                              f"that fits is {fits:g} mm: choose that, or leave the size on Auto.", "posable_size"))
        why, facts = size(d)
        if why is not None:
            refuse(why)
    else:
        # Half the limb's width, as in the design's table; for an outline longer than it is wide,
        # half the mean of the two, so the neck is not a thin stalk in a big hollow.
        # Never under 0.7 of the reach where there is room: that keeps the neck under 3 times its width.
        want = min(max(near, (near + far) / 2 if far > 1.1 * near else near, 0.7 * far), most)
        want = max(min(np.round(want * 2) / 2, np.floor(most * 2 + 1e-9) / 2), BALL_MIN_MM)
        for d in np.arange(want, BALL_MIN_MM - 1e-9, -0.5):
            why, facts = size(d)
            if why is None or why.code == "posable_size":
                break
        if why is not None:
            refuse(why)
    d, R, Rs, half_neck, mouth, theta, h, end, hollow, neck_long, gaps = facts

    notes = []
    if neck_long > NECK_LONG:
        notes.append(f"The neck is long for its width ({neck_long * 2 * half_neck:.0f} mm by {2 * half_neck:.1f} mm), "
                     "so it is easier to snap. A cut at a narrower place gives a shorter neck.")
    if technology == "fdm" and 2 * half_neck < 3.0:
        notes.append(f"The neck is {2 * half_neck:.1f} mm thick. Printed standing up in filament it can snap along its "
                     "layers.")
    wide = {"thickness_mm": 2 * near, "reach_mm": far}
    if gaps.max() > GAP_TOLD_MM:
        notes.append(_gap_words(gaps.max(), wide))
    notes.append("Print one joint first to check the fit on your printer.")
    return {"kind": KIND, "fit": fit, "technology": technology, "flip": bool(flip),
            "u": float(p[0]), "v": float(p[1]), "diameter_mm": float(d), "clearance_mm": c, "wall_mm": wall,
            "height_mm": float(h), "depth_mm": float(h + Rs), "neck_mm": float(2 * half_neck),
            "grip_mm": grip, "mouth_mm": float(d - grip), "socket_radius_mm": float(Rs), "end_radius_mm": end,
            "hollow_radius_mm": hollow,
            "hollow_depth_mm": float(hollow - h), "neck_length_mm": float(neck_long * 2 * half_neck),
            "face_gap_mm": gap, "opening_deg": float(np.degrees(theta)), "mouth_deg": float(np.degrees(mouth)),
            "edge_gap_mm": [round(float(gaps.min()), 3), round(float(gaps.max()), 3)],
            "thickness_mm": 2 * near, "reach_mm": far, "sections": sections,
            "limits": {"diameter_mm": limits(float(d))} if sizes else None, "notes": notes}


# ------------------------------------------------------------------ solids of revolution
def _sections(radius):
    """How many flats round a circle of `radius` keep within SAG_MM of it."""
    n = np.pi / np.arccos(1 - min(SAG_MM / radius, 0.5))
    return int(np.clip(4 * np.ceil(n / 4), 48, 192))


def _arc(radius, a0, a1, sections, outside):
    """
    (r, z) points along a circle about C, angles from -z. `outside` False: on the circle, so
    the solid stays within the sphere. True: on tangents to it, so a space cut out with it
    holds the whole sphere, and the clearance is never less than asked.
    """
    steps = max(2, int(np.ceil((a1 - a0) / (2 * np.pi / sections))))
    a = np.linspace(a0, a1, steps + 1)
    out = 1.0
    if outside:
        half = (a1 - a0) / steps / 2
        a = np.concatenate([[a0], (a[:-1] + a[1:]) / 2, [a1]])
        out = np.concatenate([[1.0], np.full(steps, 1 / np.cos(half)), [1.0]])
    return np.column_stack([radius * out * np.sin(a), -radius * out * np.cos(a)])


def _lathe(profile, tags, sections, outside):
    """
    `profile`, (r, z) from its lowest point on the axis to its highest, turned round z.
    `tags`: one per stretch between points. `outside`: the flats, not the corners, lie on
    the rounds. Returns (vertices, faces facing out, tag per face).
    """
    profile = np.asarray(profile, dtype=np.float64)
    inner = profile[1:-1]
    scale = 1 / np.cos(np.pi / sections) if outside else 1.0
    a = np.arange(sections) * (2 * np.pi / sections)
    ring = np.column_stack([np.cos(a), np.sin(a)])
    v = np.concatenate([np.column_stack([r * scale * ring, np.full(sections, z)]) for r, z in inner]
                       + [[[0, 0, profile[0][1]]], [[0, 0, profile[-1][1]]]])
    i, j = np.arange(sections), (np.arange(sections) + 1) % sections
    bottom, top = len(v) - 2, len(v) - 1
    last = (len(inner) - 1) * sections
    f = [np.column_stack([np.full(sections, bottom), j, i])]
    t = [np.full(sections, tags[0])]
    for k in range(len(inner) - 1):
        lo, hi = k * sections, (k + 1) * sections
        f += [np.column_stack([i + lo, j + lo, j + hi]), np.column_stack([i + lo, j + hi, i + hi])]
        t.append(np.full(2 * sections, tags[k + 1]))
    f.append(np.column_stack([np.full(sections, top), i + last, j + last]))
    t.append(np.full(sections, tags[-1]))
    return v, np.concatenate(f), np.concatenate(t)


def _tools(joint):
    """The solids the joint is made with, in the working frame: {name: (vertices, faces, tags)}."""
    R, Rs = joint["diameter_mm"] / 2, joint["socket_radius_mm"]
    h, end, hollow = joint["height_mm"], joint["end_radius_mm"], joint["hollow_radius_mm"]
    w, gap, n = joint["neck_mm"] / 2, joint["face_gap_mm"], joint["sections"]
    theta, mouth = np.radians(joint["opening_deg"]), np.radians(joint["mouth_deg"])

    def cap(radius, top, tag, outside, lid=_INNER):
        arc = _arc(radius, 0.0, np.arccos(-top / radius), n, outside)
        profile = np.vstack([arc, [[0.0, top]]])
        return _lathe(profile, [tag] * (len(arc) - 1) + [lid], n, outside)

    ball = _arc(R, np.arcsin(w / R), np.pi, n, False)
    foot = -(hollow + min(ROOT_MM, joint["wall_mm"] / 2))
    peg = np.vstack([[[0.0, foot], [w, foot]], ball])
    # The opening: the edge of the neck tilted by theta, so at distance r from C it is at
    # theta + asin(w / r) from the axis. It ends just past the limb's rounded end, on a sphere,
    # so it cannot reach anything further out.
    out = end + gap / 2
    below = _arc(out, 0.0, theta + np.arcsin(w / out), n, False)
    socket = _arc(Rs, mouth, np.pi, n, True)
    return {
        # These two end a hair above the cut plane, not on it: on it they would share their flat
        # top with a flat shoulder, and manifold3d would give that part of the model's skin to the
        # tool. Beside the limb the hair is a micron of the body's, taken along.
        "end": cap(end, -h + HAIR_MM, END, False, END),
        # The hollow comes a little way above the cut plane: a body that rises beside the limb
        # would otherwise be left resting on the limb's rounded end.
        "hollow": cap(hollow, -h + gap, HOLLOW, True, CEILING),
        "walled": cap(hollow + joint["wall_mm"], -h + HAIR_MM, HOLLOW, False),
        "peg": _lathe(peg, [NECK, NECK] + [BALL] * (len(ball) - 1), n, False),
        "socket": _lathe(np.vstack([below, socket]),
                         [_STRAY] * (len(below) - 1) + [OPENING] + [SOCKET] * (len(socket) - 1), n, True),
    }


# ------------------------------------------------------------------ the working frame
class _Frame:
    """Model units to the working frame (mm, C at the origin, z into the socket part) and back."""

    def __init__(self, frame, joint, flip, mm):
        u, v, n = (np.asarray(frame[k], dtype=np.float64).reshape(3) for k in "uvn")
        if not np.allclose(np.stack([u, v, n]) @ np.stack([u, v, n]).T, np.eye(3), atol=1e-6) \
                or np.dot(_cross(u, v), n) < 0:
            raise JointError("The cut's directions are not square to each other, so the joint cannot be placed.")
        s = -1.0 if flip else 1.0
        self.turn = np.stack([u, s * v, s * n])
        self.origin = np.asarray(frame["origin"], dtype=np.float64).reshape(3)
        self.shift = np.array([joint["u"], s * joint["v"], joint["height_mm"]])
        self.mm = float(mm)

    def to(self, points):
        return (np.asarray(points, dtype=np.float64) - self.origin) @ self.turn.T * self.mm - self.shift

    def back(self, points):
        return (points + self.shift) / self.mm @ self.turn + self.origin


def _checked(part, name):
    v = np.asarray(part["vertices"], dtype=np.float64).reshape(-1, 3)
    f = np.asarray(part["faces"], dtype=np.int64).reshape(-1, 3)
    if not len(f) or not np.isfinite(v).all():
        raise JointError(f"The {name} part is empty, so there is nothing to join.")
    uv = part.get("corner_uv")
    if uv is not None and np.shape(uv)[:2] != (len(f), 3):
        raise JointError("The texture coordinates do not match this model. Reload it, then cut again.")
    values = {k: np.asarray(x) for k, x in (part.get("face_values") or {}).items() if x is not None}
    for k, x in values.items():
        if len(x) != len(f):
            raise JointError(f"The {k} data does not match this model. Reload it, then cut again.")
    return v, f, None if uv is None else np.asarray(uv), values


def _rows(a, b):
    """Which rows of `a` are in `b`, to the last bit."""
    kind = np.dtype((np.void, a.dtype.itemsize * a.shape[1]))
    a, b = (np.ascontiguousarray(x + 0.0).view(kind).ravel() for x in (a, b))     # + 0.0: -0 is 0
    return np.isin(a, b)


def _level(low, up):
    """
    How far off the plane a corner of the cut face can lie: engine/cut.py leaves a corner within
    a millionth of the model's size where it is. The size of both parts together: measured on
    a small arm alone, the cut face of a dense model lost the faces at such corners.
    """
    ends = np.vstack([p(v, axis=0) for v in (low, up) for p in (np.min, np.max)])
    return 2e-6 * max(float(np.ptp(ends, axis=0).max()), 1.0) + 1e-9 * float(np.abs(ends).max())


def _cut_faces(low, up, frame, mm):
    """
    The flat faces the two parts meet on: (the lower part's face numbers, the upper's). The cut
    gives both the same corners, to the last bit; that tells them from a flat shoulder that
    happens to lie in the same plane.
    """
    n = np.asarray(frame["n"], dtype=np.float64)
    origin = np.asarray(frame["origin"], dtype=np.float64)
    tolerance = _level(low[0], up[0])
    found = []
    for (v, f), way in ((low, 1.0), (up, -1.0)):
        rows = np.flatnonzero((np.abs((v - origin) @ n) <= tolerance)[f].all(axis=1))
        t = v[f[rows]]
        facing = _cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]) @ n * way
        found.append(rows[facing >= 0])
    (lv, lf), (uv_, uf) = low, up
    a, b = found
    if len(a) and len(b):
        a = a[_rows(lv[lf[a]].reshape(-1, 3), uv_[uf[b]].reshape(-1, 3)).reshape(-1, 3).all(axis=1)]
    if len(a) and len(b):
        b = b[_rows(uv_[uf[b]].reshape(-1, 3), lv[lf[a]].reshape(-1, 3)).reshape(-1, 3).all(axis=1)]
    if not len(a) or not len(b):
        raise JointError("The two parts do not meet on a flat cut here, so the joint cannot be made.")

    def size(v, f):
        return np.linalg.norm(_cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1).sum() / 2

    areas = size(lv, lf[a]), size(uv_, uf[b])
    if abs(areas[0] - areas[1]) > 1e-6 * max(areas):
        raise JointError(FOLDED, "folded")
    return a, b


def view(lower, upper, frame, mm: float = 1.0):
    """
    What `plan` needs, from the two parts of a flat cut as they lie: (rings, (depth behind the
    cut in the lower part, in the upper part)). For a caller that has no flat view of its own.
    """
    from engine import cut as CUT

    (lv, lf, _, _), (uv_, uf, _, _) = _checked(lower, "lower"), _checked(upper, "upper")
    a, _ = _cut_faces((lv, lf), (uv_, uf), frame, mm)
    u, v, n = (np.asarray(frame[k], dtype=np.float64) for k in "uvn")
    origin = np.asarray(frame["origin"], dtype=np.float64)

    def flat(p):
        return np.column_stack([(p - origin) @ u, (p - origin) @ v]) * mm

    try:
        loops = CUT._loops(lf[a], np.ones(len(lv), dtype=bool))
    except CUT.CutError as why:
        raise JointError(str(why)) from why
    rooms = []
    eps = _level(lv, uv_) * mm
    for p, f, way in ((lv, lf, -1.0), (uv_, uf, 1.0)):
        height = (p - origin) @ n * mm * way
        rooms.append(CON.Behind(flat(p), height, f, eps).within)
    return [flat(lv[np.asarray(loop)]) for loop in loops], tuple(rooms)


# ------------------------------------------------------------------ making it
def _solid(v, f, first_id):
    """A manifold3d solid whose faces can be told apart afterwards, or a refusal."""
    import manifold3d as M

    f = np.array(f, dtype=np.uint64, order="C")
    mesh = M.Mesh64(vert_properties=np.array(v, dtype=np.float64, order="C"), tri_verts=f,
                    run_index=np.array([0, 3 * len(f)], dtype=np.uint64),
                    run_original_id=np.array([first_id], dtype=np.uint32),
                    face_id=np.arange(len(f), dtype=np.uint64))
    try:
        out = M.Manifold(mesh)                           # 4.0 raises where 3.5 returns a status
        ok = out.status() == M.Error.NoError and out.num_tri() > 0
    except Exception:                                    # noqa: BLE001 - its own error type only exists in 4.0
        ok = False
    if not ok:
        raise JointError("The model is not a clean closed solid near this cut, so a posable ball cannot be made here. "
                         "Run Repair first, then cut again, or use a locking tab or pins.")
    return out


def _out(solid, ids):
    """(vertices, faces, which solid each face came from, its face number there)."""
    mesh = solid.to_mesh64()
    v = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
    f = np.asarray(mesh.tri_verts, dtype=np.int64).reshape(-1, 3)
    at = np.asarray(mesh.run_index, dtype=np.int64) // 3
    who = np.full(len(f), -1, dtype=np.int64)
    for k, rid in enumerate(np.asarray(mesh.run_original_id, dtype=np.int64)):
        who[at[k]:at[k + 1]] = ids.get(int(rid), -1)
    if (who < 0).any():
        raise JointError("The joint could not be made here. Move the cut a little, then try again.")
    return v, f, who, np.asarray(mesh.face_id, dtype=np.int64)


def _rim(v, f, patch):
    """
    The outline of the faces `patch`: (the corners of its main rim in pairs, how far the
    furthest other loop's corners are from it, how many separate areas the patch has).
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    p = f[patch]
    if not len(p):
        return None
    e = np.concatenate([p[:, [0, 1]], p[:, [1, 2]], p[:, [2, 0]]])
    big = np.int64(len(v))
    key, back = e[:, 0] * big + e[:, 1], e[:, 1] * big + e[:, 0]
    edge = e[~np.isin(key, back)]
    if not len(edge):
        return None

    def groups(pairs):
        graph = coo_matrix((np.ones(len(pairs), dtype=np.int8), (pairs[:, 0], pairs[:, 1])), shape=(big, big))
        return connected_components(graph, directed=False)[1]

    loop = groups(edge)[edge[:, 0]]
    _, loop = np.unique(loop, return_inverse=True)
    length = np.bincount(loop, weights=np.linalg.norm(v[edge[:, 1]] - v[edge[:, 0]], axis=1))
    main = loop == int(np.argmax(length))
    rim, others = edge[main], edge[~main]
    off = 0.0
    if len(others):
        t = np.linspace(0, 1, 9)[:, None, None]
        points = (v[rim[:, 0]] * (1 - t) + v[rim[:, 1]] * t).reshape(-1, 3)
        off = float(cKDTree(points).query(v[others.ravel()])[0].max())
    return rim, off, len(np.unique(groups(e)[p[:, 0]]))


def _origin_distance(t):
    """The distance from the origin to each triangle of `t` (n, 3, 3), exactly."""
    best = np.full(len(t), np.inf)
    for k in range(3):
        a, b = t[:, k], t[:, (k + 1) % 3]
        ab = b - a
        s = np.clip(-np.einsum("ij,ij->i", a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-300), 0, 1)
        best = np.minimum(best, np.linalg.norm(a + s[:, None] * ab, axis=1))
    normal = _cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    size = np.linalg.norm(normal, axis=1)
    ok = size > 1e-300
    unit = normal / np.where(ok, size, 1.0)[:, None]
    foot = np.einsum("ij,ij->i", t[:, 0], unit)
    over = ok.copy()
    for k in range(3):
        a, b = t[:, k], t[:, (k + 1) % 3]
        over &= np.einsum("ij,ij->i", _cross(b - a, foot[:, None] * unit - a), unit) >= 0
    return np.where(over, np.minimum(best, np.abs(foot)), best)


def _finish(out, home, model, local, frame, tags):
    """
    One finished part from what manifold3d gives: the model's corners and whole faces put
    back exactly as they came, the rest after them.

    `home`: the part this one was. Returns the finished part.
    """
    nv, nf, who, fid = out
    code = np.zeros(len(nf), dtype=np.int8)
    source_part = np.where(who < 2, who, -1)             # 0 and 1 are the parts, the rest tools
    for w, tag in tags.items():
        mine = who == w
        code[mine] = tag[fid[mine]]
    if np.isin(code, (_INNER, _STRAY)).any():
        raise JointError("Part of the limb bends back over the cut, so the joint cannot be made here. Move the cut, "
                         "or use a pin.")

    # Which corners are the model's own: an untouched corner comes back with its very numbers.
    came = np.full(len(nv), -1, dtype=np.int64)          # corner of the model: part * big + number
    big = np.int64(max(len(v) for v, _, _, _ in model) + 1)
    whole = np.zeros(len(nf), dtype=bool)
    turned = np.zeros(len(nf), dtype=np.int64)
    for part in (1 - home, home):                        # the home part last: its number wins on the seam
        rows = np.flatnonzero(source_part == part)
        sf = model[part][1][fid[rows]]
        same = (nv[nf[rows]][:, :, None, :] == local[part][sf][:, None, :, :]).all(axis=3)   # ours, theirs
        for mine in range(3):
            hit = same[:, mine].any(axis=1)
            came[nf[rows[hit], mine]] = part * big + sf[hit, np.argmax(same[hit, mine], axis=1)]
        for shift in range(3):
            fits = same[:, 0, shift] & same[:, 1, (shift + 1) % 3] & same[:, 2, (shift + 2) % 3]
            whole[rows[fits]] = True
            turned[rows[fits]] = shift
    # Whole faces first, in their own order with their own first corner; then pieces; then made.
    rank = np.where(whole, 0, np.where(source_part >= 0, 1, 2))
    order = np.lexsort((fid, source_part != home, rank))
    start = (-turned[order]) % 3
    nf = np.take_along_axis(nf[order], (start[:, None] + np.arange(3)) % 3, axis=1)
    fid, source_part, code, whole = fid[order], source_part[order], code[order], whole[order]

    used = np.unique(nf)
    origin = came[used]
    key = np.where(origin < 0, np.iinfo(np.int64).max, np.where(origin // big == home, origin % big, origin + big * 2))
    used = used[np.argsort(key, kind="stable")]
    number = np.full(len(nv), -1, dtype=np.int64)
    number[used] = np.arange(len(used))
    vertices = frame.back(nv[used])
    for part in (0, 1):
        mine = (came[used] >= 0) & (came[used] // big == part)
        vertices[mine] = model[part][0][came[used][mine] % big]
    faces = number[nf]

    caps = local[2]
    uv = None
    if model[home][2] is not None:
        uv_home = model[home][2]
        uv = np.empty((len(nf), 3, 2), dtype=np.float64)
        uv[:] = np.asarray(uv_home[caps[home][0]], dtype=np.float64).mean(axis=0)
        for part in (0, 1):
            rows = np.flatnonzero(source_part == part)
            uv[rows] = _uv_at(local[part][model[part][1][fid[rows]]], model[part][2][fid[rows]], nv[nf[rows]])
        uv = uv.astype(uv_home.dtype)
        for part in (0, 1):
            rows = np.flatnonzero(whole & (source_part == part))
            uv[rows] = model[part][2][fid[rows]]
    values = {}
    for name, mine in model[home][3].items():
        fill = np.empty((len(nf),) + mine.shape[1:], dtype=mine.dtype)
        fill[:] = mine[caps[home][0]]                    # the colour the cut gave its face
        for part in (0, 1):
            rows = source_part == part
            fill[rows] = model[part][3][name][fid[rows]]
        values[name] = fill
    return {"vertices": vertices, "faces": faces, "corner_uv": uv, "face_values": values,
            "source_part": source_part.astype(np.int8), "source": np.where(source_part >= 0, fid, -1),
            "made": code, "whole": whole, "loose": np.zeros(len(nf), dtype=bool)}


def _uv_at(t, uv, points):
    """The texture point at `points` (n, 3, 3) of the triangles `t`, by where they lie in them."""
    a, e0, e1 = t[:, 0], t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    d00, d01, d11 = (np.einsum("ij,ij->i", x, y) for x, y in ((e0, e0), (e0, e1), (e1, e1)))
    den = d00 * d11 - d01 * d01
    den = np.where(den > 1e-30, den, 1.0)
    e2 = points - a[:, None]
    d20, d21 = np.einsum("ikj,ij->ik", e2, e0), np.einsum("ikj,ij->ik", e2, e1)
    b = np.clip((d11[:, None] * d20 - d01[:, None] * d21) / den[:, None], 0, 1)
    c = np.clip((d00[:, None] * d21 - d01[:, None] * d20) / den[:, None], 0, 1)
    uv = np.asarray(uv, dtype=np.float64)
    return (1 - b - c)[..., None] * uv[:, None, 0] + b[..., None] * uv[:, None, 1] + c[..., None] * uv[:, None, 2]


def _pieces(v, f):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    v = np.empty(int(f.max()) + 1) if v is None else v
    ends = np.concatenate([f[:, [0, 1]], f[:, [1, 2]]])
    graph = coo_matrix((np.ones(len(ends), dtype=np.int8), (ends[:, 0], ends[:, 1])), shape=(len(v), len(v)))
    return connected_components(graph, directed=False)[1][f[:, 0]]


def shape(lower, upper, frame, joint, flip=None, mm: float = 1.0):
    """
    The joint made: `lower` and `upper` are the two parts of one flat cut, in place, with no
    gap, each {"vertices", "faces", "corner_uv" or None, "face_values": {name: per face}}.
    `frame`: {"origin", "u", "v", "n"}, n from the lower part to the upper. `mm`: millimetres in
    one unit of the model. Returns (lower, upper, info), still in place: each part as given plus
    "made" (what made each face, SKIN where it is the model's own), "source_part" (0 lower, 1
    upper, -1 made here) and "source" (the face number in that part). The limb's end comes
    from the other part, so `source_part` is not always the part's own.

    Raises JointError rather than return something open, in two pieces or too thin.
    """
    import manifold3d as M

    flip = joint.get("flip", False) if flip is None else bool(flip)
    model = [_checked(lower, "lower"), _checked(upper, "upper")]
    for key in (2, 3):
        a, b = model[0][key], model[1][key]
        if (a is None) != (b is None) or (key == 3 and set(a) != set(b)):
            raise JointError("The two parts do not carry the same texture and colours, so they cannot be joined. "
                             "Reload the model, then cut again.")
    caps = _cut_faces(model[0][:2], model[1][:2], frame, mm)
    fr = _Frame(frame, joint, flip, mm)
    h, wall = joint["height_mm"], joint["wall_mm"]
    local = [fr.to(model[0][0]), fr.to(model[1][0])]
    for k in (0, 1):
        # The cut's corners exactly level, and anything else that is level but for rounding, so
        # the two parts and the tools share one plane rather than cross it a hair apart.
        local[k][model[k][1][caps[k]].ravel(), 2] = -h
        level = np.abs(local[k][:, 2] + h) <= 1e-9 * max(1.0, float(np.abs(local[k]).max()))
        local[k][level, 2] = -h
    P, S = (1, 0) if flip else (0, 1)                    # the ball part, the socket part
    t = local[P][model[P][1][caps[P]]][:, :, :2]
    if not _holds_middle(t):
        raise JointError("The ball is outside the cut face. Move it in, or let its place be worked out.")

    # Only the piece the cut goes through is worked on; eyes, buttons and the like stay as they are.
    working, aside = [None, None], [None, None]
    for k in (0, 1):
        piece = _pieces(local[k], model[k][1])
        mine = piece == piece[caps[k][0]]
        working[k], aside[k] = np.flatnonzero(mine), np.flatnonzero(~mine)
        if len(aside[k]):
            tri = local[k][model[k][1][aside[k]]]
            near = _origin_distance(tri) < joint["hollow_radius_mm"]
            if k == P:
                near &= tri[:, :, 2].min(axis=1) < -h + joint["face_gap_mm"]
            if near.any():
                raise JointError("Another piece of the model lies where this joint goes. Join the pieces into one "
                                 "first (Weld pieces, or Make printable), or move the cut.")

    first = M.Manifold.reserve_ids(7)
    ids = {first + k: k for k in range(7)}               # 0, 1 the parts; 2 to 6 the tools
    solids = []
    for k in (0, 1):
        f = model[k][1][working[k]]
        used = np.flatnonzero(np.bincount(f.ravel(), minlength=len(local[k])))
        number = np.zeros(len(local[k]), dtype=np.int64)
        number[used] = np.arange(len(used))
        solids.append(_solid(local[k][used], number[f], first + k))
    tools, tag = {}, {}
    for k, (name, (v, f, t)) in enumerate(_tools(joint).items()):
        tools[name] = _solid(v, f, first + 2 + k)
        tag[name] = (2 + k, t)

    # 1. What the body loses, with a wall's thickness more: where that comes out of the body's
    # far side, the hollow would be too near it.
    beyond = solids[P] ^ tools["walled"]
    v, f, who, fid = _out(beyond, ids)
    in_cap = np.zeros(len(model[P][1]), dtype=bool)
    in_cap[caps[P]] = True
    piece = _pieces(v, f)
    middle = _piece_under(v, f, piece, (who == P) & in_cap[working[P][np.minimum(fid, len(working[P]) - 1)]])
    ball_word = "upper" if flip else "lower"
    sphere = (who == tag["walled"][0]) & (tag["walled"][1][np.minimum(fid, len(tag["walled"][1]) - 1)] == HOLLOW)
    found = _rim(v, f, sphere & (piece == middle))
    thin = JointError(f"There is not enough material behind this joint: the hollow in the {ball_word} part would come "
                      f"within {wall:g} mm of its far side, or through it. Move the cut to a thicker place, choose a "
                      "smaller ball, or put the ball on the other part.")
    if found is None or found[1] > max(wall, SPECK_MM):
        raise thin
    if np.linalg.norm(v[found[0]][:, :, :2], axis=2).min() < joint["neck_mm"] / 2 + wall / 2:
        raise thin                                       # the edge of the body comes in under the neck

    # 2. The piece the limb takes over, and the body without it.
    taken = beyond ^ tools["end"]
    v, f, who, _ = _out(taken, ids)
    piece = _pieces(v, f)
    lumps, sizes = np.unique(piece, return_inverse=True)
    if len(lumps) > 1:
        volume = np.abs(np.bincount(sizes, weights=np.einsum("ij,ij->i", v[f[:, 0]],
                                                            _cross(v[f[:, 1]], v[f[:, 2]])) / 6))
        if np.sort(volume)[:-1].sum() > SPECK_MM ** 3:
            raise JointError("The hollow for this joint would cut into another part of the model beside the limb. "
                             "Move the cut further out along the limb, or choose a smaller ball.")
        parts = taken.decompose()
        taken = max(parts, key=lambda m: m.volume())
    body = solids[P] - tools["hollow"]
    limb = solids[S] + taken
    whole, sum_of = limb.volume(), solids[S].volume() + taken.volume()
    if abs(whole - sum_of) > 1e-6 * max(sum_of, 1.0):
        raise JointError("The model's surface runs through itself next to this cut, so a posable ball cannot be made "
                         "here. Move the cut a little along the limb, or use a locking tab or pins.", "folded")
    body = _out(body + tools["peg"], ids)
    limb = _out(limb - tools["socket"], ids)

    for k, raw in ((P, body), (S, limb)):                # the solids' face numbers, back to the parts' own
        for part in (0, 1):
            mine = raw[2] == part
            raw[3][mine] = working[part][raw[3][mine]]
            if np.isin(raw[3][mine], caps[part]).any():
                raise JointError(FOLDED, "folded")
    tags = dict(tag.values())
    context = (local[0], local[1], caps)
    done = [None, None]
    done[P] = _finish(body, P, model, context, fr, tags)
    done[S] = _finish(limb, S, model, context, fr, tags)

    info = _verify(done, P, S, fr, joint)
    for k in (0, 1):
        if len(aside[k]):
            done[k] = _with_aside(done[k], model[k], aside[k], k)
    return done[0], done[1], info


def _holds_middle(t) -> bool:
    """Whether the axis passes through one of the flat triangles `t` (n, 3, 2)."""
    a, b = t, np.roll(t, -1, axis=1)
    side = a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]
    return bool(((side >= 0).all(axis=1) | (side <= 0).all(axis=1)).any())


def _piece_under(v, f, piece, top):
    """The piece whose flat top the axis passes through."""
    rows = np.flatnonzero(top)
    t = v[f[rows]][:, :, :2]
    b = np.roll(t, -1, axis=1)
    side = t[..., 0] * b[..., 1] - t[..., 1] * b[..., 0]
    hit = (side >= 0).all(axis=1) | (side <= 0).all(axis=1)
    return piece[rows[hit][0]] if hit.any() else -1


def _verify(done, P, S, fr, joint):
    """What was made, measured on the finished parts; a refusal where it is not sound."""
    from scipy.spatial import cKDTree

    from engine.hollow import _closed

    wall, ball_word, limb_word = joint["wall_mm"], ("upper" if P else "lower"), ("upper" if S else "lower")
    for k in (P, S):
        if not _closed(done[k]["faces"]):
            raise JointError("The joint could not be closed here. Move the cut a little along the limb, or use a "
                             "locking tab or pins.", "folded")
        if len(np.unique(_pieces(done[k]["vertices"], done[k]["faces"]))) != 1:
            # Most often a limb that leans: the opening comes out through its side, and leaves a
            # crescent of its edge joined to nothing.
            raise JointError("The joint would leave a loose piece at the edge of the "
                             f"{ball_word if k == P else limb_word} part. Turn the cut square to the limb, move it "
                             "to a thicker place, or choose a smaller ball.")
    body, limb = fr.to(done[P]["vertices"]), fr.to(done[S]["vertices"])
    bf, lf = done[P]["faces"], done[S]["faces"]
    # The hollow and the socket are each one patch with one edge: another edge is a hole.
    hollow = _rim(body, bf, done[P]["made"] != SKIN)
    if hollow is None or hollow[1] > SPECK_MM or hollow[2] != 1:
        raise JointError(f"The hollow for this joint would break through the side of the {ball_word} part. Move the "
                         "cut to a thicker place, choose a smaller ball, or put the ball on the other part.")
    end = _rim(limb, lf, done[S]["made"] != SKIN)
    skin = limb[lf[done[S]["made"] == SKIN]]
    round_socket = float(_origin_distance(skin).min()) - joint["socket_radius_mm"]
    if end is None or end[1] > SPECK_MM or end[2] != 1:
        raise JointError(f"The joint would break through the side of the {limb_word} part. Move the cut to a thicker "
                         "place, choose a smaller ball, or put the ball on the other part.")
    if round_socket < wall - 2 * SAG_MM:
        raise JointError(f"The socket would come within {max(round_socket, 0):.1f} mm of the surface of the "
                         f"{limb_word} part, and it needs {wall:g} mm of wall. Move the cut to a thicker place, "
                         "choose a smaller ball, or put the ball on the other part.")
    # The gap at the edge: from the body's rim to the nearest of the limb's.
    t = np.linspace(0, 1, 17)[:, None, None]
    a = (body[hollow[0][:, 0]] * (1 - t) + body[hollow[0][:, 1]] * t).reshape(-1, 3)
    b = (limb[end[0][:, 0]] * (1 - t) + limb[end[0][:, 1]] * t).reshape(-1, 3)
    gaps = cKDTree(b).query(a)[0]
    if gaps.min() > GAP_SHARE * joint["diameter_mm"]:
        raise JointError(f"The {limb_word} part curves away from this cut so fast that the joint would show a gap of "
                         f"{gaps.min():.0f} mm all the way round. Move the cut further along the limb, or put the ball "
                         "on the other part.")
    notes = [n for n in joint.get("notes") or [] if n != _gap_words(joint["edge_gap_mm"][1], joint)]
    if gaps.max() > GAP_TOLD_MM:
        notes.append(_gap_words(gaps.max(), joint))
    moved = done[S]["source_part"] == P
    return {"edge_gap_mm": [round(float(gaps.min()), 3), round(float(gaps.max()), 3)],
            "socket_wall_mm": round(round_socket, 3),
            "faces_moved": int(np.count_nonzero(moved)),
            "faces_made": [int(np.count_nonzero(done[k]["made"] != SKIN)) for k in (0, 1)],
            "notes": notes}


def _with_aside(part, model, rows, which):
    """The finished part and the separate pieces of the model that were left as they are."""
    v, f, uv, values = model
    used = np.unique(f[rows])
    number = np.zeros(len(v), dtype=np.int64)
    number[used] = np.arange(len(used)) + len(part["vertices"])
    n = len(rows)
    return {"vertices": np.vstack([part["vertices"], v[used]]),
            "faces": np.vstack([part["faces"], number[f[rows]]]),
            "corner_uv": None if uv is None else np.concatenate([part["corner_uv"], uv[rows]]),
            "face_values": {k: np.concatenate([x, values[k][rows]]) for k, x in part["face_values"].items()},
            "source_part": np.concatenate([part["source_part"], np.full(n, which, dtype=np.int8)]),
            "source": np.concatenate([part["source"], rows]),
            "made": np.concatenate([part["made"], np.zeros(n, dtype=np.int8)]),
            "whole": np.concatenate([part["whole"], np.ones(n, dtype=bool)]),
            "loose": np.concatenate([part["loose"], np.ones(n, dtype=bool)])}


def space(joint, frame, what: str, flip=None, mm: float = 1.0):
    """What the joint takes out of a part, as a closed solid in place: "hollow" (the ball part's) or "socket"."""
    flip = joint.get("flip", False) if flip is None else bool(flip)
    v, f, _ = _tools({**joint, "sections": 48})[what]
    return _Frame(frame, joint, flip, mm).back(v), f


def peg(joint, frame, flip=None, mm: float = 1.0) -> dict:
    """The ball and its neck in place, as a small closed mesh for drawing: {"vertices", "faces"} (flat lists)."""
    flip = joint.get("flip", False) if flip is None else bool(flip)
    v, f, _ = _tools({**joint, "sections": 48})["peg"]
    return {"vertices": _Frame(frame, joint, flip, mm).back(v).ravel().tolist(), "faces": f.ravel().tolist()}


# ------------------------------------------------------------------ what touches first
#
# Two surfaces that start apart first touch where a corner of one meets a face of the other,
# or an edge meets an edge. For a steady turn about an axis (or a straight slide) each of
# those is one equation in the angle (or distance) with a closed answer, so the first touch
# of two triangles is found exactly, with no stepping. The rest is only about which pairs
# to ask: each triangle gets a box in the directions the motion does not change (distance
# from C and latitude about the axis; x and y for a slide) and an interval along the motion.
# Two triangles can meet only if the boxes overlap, and not before the gap between the
# intervals is closed: pairs are asked nearest first, and asking stops when the gap alone is
# more than the best answer so far. Only a face that leads can touch first: the moving part's
# must face the way it goes and the still part's against it (an edge between a leading face
# and a trailing one is asked for with the leading one).
CELL = np.radians(8.0)          # the size of those boxes; any size gives the same answer


def _cross(a, b):
    """np.cross for rows of three: a third of its time on the short arrays used here."""
    a, b = np.broadcast_arrays(a, b)
    out = np.empty(a.shape)
    for k in range(3):
        i, j = (k + 1) % 3, (k + 2) % 3
        out[..., k] = a[..., i] * b[..., j] - a[..., j] * b[..., i]
    return out


def _smaller(t, owner, limit, size):
    """Triangles cut in two across their longest edge until `size(t)` is under `limit`."""
    out, owners = [], []
    for _ in range(40):
        big = size(t) > limit
        out.append(t[~big])
        owners.append(owner[~big])
        t, owner = t[big], owner[big]
        if not len(t):
            break
        k = np.argmax(np.linalg.norm(np.roll(t, -1, axis=1) - t, axis=2), axis=1)
        rows = np.arange(len(t))
        a, b, c = t[rows, k], t[rows, (k + 1) % 3], t[rows, (k + 2) % 3]
        m = (a + b) / 2
        t = np.concatenate([np.stack([a, m, c], 1), np.stack([m, b, c], 1)])
        owner = np.tile(owner, 2)
    else:
        out.append(t)
        owners.append(owner)
    return np.concatenate(out), np.concatenate(owners)


def _seen(t):
    """Each triangle as seen from C: (direction of its middle, the angle round it that holds it all)."""
    d = t / np.maximum(np.linalg.norm(t, axis=2, keepdims=True), 1e-300)
    c = d.sum(axis=1)
    c /= np.maximum(np.linalg.norm(c, axis=1, keepdims=True), 1e-300)
    # From the chord: arccos loses small angles to rounding.
    chord = np.linalg.norm(d - c[:, None], axis=2).max(axis=1)
    return c, 2 * np.arcsin(np.minimum(chord / 2, 1.0)) + 1e-9


class _Set:
    """Triangles of one part, gathered into clusters small enough to reject by the hundred."""

    def __init__(self, t, owner, loose, size=None):
        """`size`: the side of a cluster in mm, for a slide; None for turning about C."""
        loose = loose[owner]
        if size is None:
            c, self.s = _seen(t)
            self.r0, self.r1 = _origin_distance(t), np.linalg.norm(t, axis=2).max(axis=1)
            where, size = np.column_stack([c, np.log(np.maximum(self.r1, 1e-9))]), CELL
        else:
            self.s = self.r0 = self.r1 = np.zeros(len(t))
            where = t.min(axis=1)
        self.t, self.owner, self.loose = t, owner, loose
        self.first, self.cell = np.zeros(1, dtype=np.int64), size
        if not len(t):
            return
        for _ in range(6):
            cell = np.floor(where / self.cell).astype(np.int64)
            cell -= cell.min(axis=0)
            key = np.zeros(len(cell), dtype=np.int64)
            for k in range(cell.shape[1]):
                key = key * (int(cell[:, k].max()) + 1) + cell[:, k]
            order = np.argsort(key, kind="stable")
            key = key[order]
            # A finely made surface: smaller clusters, or each would hold hundreds.
            if len(t) <= 12 * (np.count_nonzero(key[1:] != key[:-1]) + 1):
                break
            self.cell /= 2
        for name in ("t", "owner", "loose", "s", "r0", "r1"):
            setattr(self, name, getattr(self, name)[order])
        self.first = np.flatnonzero(np.r_[True, key[1:] != key[:-1], True])


def _gathered(s: _Set, low, high, start, long, period):
    """The boxes of the clusters, from those of their triangles."""
    at = s.first[:-1]
    if period is not None:                               # measured from the first of each, the short way round
        base = np.repeat(start[at], np.diff(s.first))
        start = base + np.mod(start - base + period / 2, period) - period / 2
    first = np.minimum.reduceat(start, at)
    return np.minimum.reduceat(low, at), np.maximum.reduceat(high, at), first, \
        np.maximum.reduceat(start + long, at) - first


class _Turn:
    """Turning by a rising angle about the unit axis `e` through C."""

    period = 2 * np.pi

    def __init__(self, e):
        self.e = np.asarray(e, dtype=np.float64)
        self.x = _cross(self.e, np.array([1.0, 0, 0] if abs(self.e[0]) < 0.9 else [0, 1.0, 0]))
        self.x /= np.linalg.norm(self.x)
        self.y = _cross(self.e, self.x)

    def boxes(self, s: _Set):
        """
        Each triangle's reach: (least, greatest) of (log distance from C, latitude about the
        axis), then where it starts along the turn and how long it is there. Between the
        corners' directions, a direction is their weighted mean made longer again by at most
        1 / cos(s), so no latitude is missed; longitude never passes the corners' own, but
        for a triangle the axis goes through, which is given every longitude.
        """
        r = np.maximum(np.linalg.norm(s.t, axis=2), 1e-300)
        up = (s.t @ self.e) / r
        longer = 1 / np.cos(np.minimum(s.s, 1.5))
        top, low = up.max(axis=1), up.min(axis=1)
        top = np.arcsin(np.clip(np.where(top > 0, top * longer, top), -1, 1)) + 1e-9
        low = np.arcsin(np.clip(np.where(low < 0, low * longer, low), -1, 1)) - 1e-9
        lon = np.arctan2(s.t @ self.y, s.t @ self.x)
        lon = lon[:, :1] + np.mod(lon - lon[:, :1] + np.pi, 2 * np.pi) - np.pi
        pole = np.maximum(top, -low) + 2 * s.s >= np.pi / 2
        start = np.where(pole, -np.pi, lon.min(axis=1) - 1e-9)
        long = np.where(pole, 2 * np.pi, lon.max(axis=1) - start + 1e-9)
        return np.column_stack([np.log(np.maximum(s.r0, 1e-9)) - 1e-9, low]), \
            np.column_stack([np.log(np.maximum(s.r1, 1e-9)) + 1e-9, top]), start, long

    def _roots(self, f, g):
        """Angles (n, 2) where sum over the pairs (f, p) of f . turned(p) equals g; nan for none."""
        A = B = C = 0.0
        for a, p in f:
            along = (a @ self.e) * (p @ self.e)
            A = A + np.einsum("ij,ij->i", a, p) - along
            B = B + np.einsum("ij,ij->i", a, _cross(self.e, p))
            C = C + along
        want = g - C
        size = np.hypot(A, B)
        ok = (size > 1e-14) & (np.abs(want) <= size * (1 + 1e-12))
        half = np.arccos(np.clip(want / np.where(ok, size, 1.0), -1, 1))
        base = np.arctan2(B, A)
        out = np.stack([base - half, base + half], axis=1)
        out = np.mod(out + 1e-9, 2 * np.pi) - 1e-9
        return np.where(ok[:, None], out, np.nan)

    def leading(self, t):
        """How far each corner of each face goes out of its own solid: the same all the way round."""
        n = _cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        return np.stack([np.einsum("ij,ij->i", n, _cross(self.e, t[:, k])) for k in range(3)], axis=1)

    def moved(self, p, w):
        co, si = np.cos(w)[:, None], np.sin(w)[:, None]
        return p * co + _cross(self.e, p) * si + self.e * (p @ self.e)[:, None] * (1 - co)

    def corner_on_face(self, p, t, backwards):
        n = _cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
        g = np.einsum("ij,ij->i", n, t[:, 0])
        if not backwards:
            return self._roots([(n, p)], g)
        back = _Turn.__new__(_Turn)                      # the face moves: turn the corner back instead
        back.e = -self.e
        return back._roots([(n, p)], g)

    def edge_on_edge(self, a0, a1, b0, b1):
        # Both edges in one plane: (turned a1 x b1) . (turned a0 - b0) = 0, which is
        # b1 . turned(a0 x a1) - (b1 x b0) . turned(a1) = 0: first degree in the angle.
        return self._roots([(b1, _cross(a0, a1)), (-_cross(b1, b0), a1)], 0.0)


class _Slide:
    """Moving by a rising distance along z."""

    period = None
    e = np.array([0.0, 0.0, 1.0])

    def boxes(self, s: _Set):
        lo, hi = s.t.min(axis=1), s.t.max(axis=1)
        return lo[:, :2] - 1e-9, hi[:, :2] + 1e-9, lo[:, 2], hi[:, 2] - lo[:, 2]

    def leading(self, t):
        return np.repeat(_cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])[:, 2:3], 3, axis=1)

    def moved(self, p, w):
        return p + w[:, None] * self.e

    def corner_on_face(self, p, t, backwards):
        n = _cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
        ok = np.abs(n[:, 2]) > 1e-12
        w = np.einsum("ij,ij->i", n, t[:, 0] - p) / np.where(ok, n[:, 2], 1.0)
        return np.where(ok, -w if backwards else w, np.nan)[:, None]

    def edge_on_edge(self, a0, a1, b0, b1):
        n = _cross(a1, b1)
        ok = np.abs(n[:, 2]) > 1e-12 * np.maximum(np.linalg.norm(a1, axis=1) * np.linalg.norm(b1, axis=1), 1e-300)
        w = np.einsum("ij,ij->i", n, b0 - a0) / np.where(ok, n[:, 2], 1.0)
        return np.where(ok, w, np.nan)[:, None]


def _in_triangle(p, t, slack=1e-9):
    a, e0, e1 = t[:, 0], t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    d00, d01, d11 = (np.einsum("ij,ij->i", x, y) for x, y in ((e0, e0), (e0, e1), (e1, e1)))
    den = d00 * d11 - d01 * d01
    ok = den > 1e-12 * d00 * d11
    den = np.where(ok, den, 1.0)
    d20, d21 = np.einsum("ij,ij->i", p - a, e0), np.einsum("ij,ij->i", p - a, e1)
    u, v = (d11 * d20 - d01 * d21) / den, (d00 * d21 - d01 * d20) / den
    return ok & (u >= -slack) & (v >= -slack) & (u + v <= 1 + slack)


def _pair_touch(a, b, motion, limit):
    """
    Where each pair of triangles (a moving, b still) first touches within `limit` along
    `motion`: (how far, where), inf where it does not.
    """
    far, at = np.full(len(a), np.inf), np.full((len(a), 3), np.nan)

    def soon(w):
        """The rows whose answer could count: within the limit and sooner than what is known."""
        with np.errstate(invalid="ignore"):
            rows = np.flatnonzero((w >= -1e-9) & (w <= limit) & (w < best))
        return rows, np.maximum(w[rows], 0.0)

    def take(rows, w, point, ok):
        best[rows[ok]] = w[ok]
        where[rows[ok]] = point[ok]

    def crossing(p, t, backwards):
        """
        When each corner of `p` crosses the plane of `t`, and the pairs where one does within
        the limit, or they already lie across it. The others stay on one side of that
        plane all the way, so they cannot touch: most pairs end here.
        """
        roots = [motion.corner_on_face(p[:, k], t, backwards) for k in range(3)]
        n = _cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        side = np.einsum("ikj,ij->ik", p - t[:, :1], n)
        with np.errstate(invalid="ignore"):
            near = np.any([((w >= -1e-9) & (w <= limit)).any(axis=1) for w in roots], axis=0)
        return roots, near | (side.min(axis=1) <= 0) & (side.max(axis=1) >= 0)

    every = np.arange(len(a))
    of_a, live = crossing(a, b, False)
    a, b, every, of_a = a[live], b[live], every[live], [w[live] for w in of_a]
    of_b, live = crossing(b, a, True)
    a, b, every = a[live], b[live], every[live]
    of_a, of_b = [w[live] for w in of_a], [w[live] for w in of_b]
    best, where = far[every], at[every]
    for k in range(3):
        for w in of_a[k].T:
            rows, w = soon(w)
            p = motion.moved(a[rows, k], w)
            take(rows, w, p, _in_triangle(p, b[rows]))
        for w in of_b[k].T:
            rows, w = soon(w)
            take(rows, w, b[rows, k], _in_triangle(motion.moved(b[rows, k], -w), a[rows]))
    for i in range(3):
        a0, a1 = a[:, i], a[:, (i + 1) % 3] - a[:, i]
        for j in range(3):
            b0, b1 = b[:, j], b[:, (j + 1) % 3] - b[:, j]
            for w in motion.edge_on_edge(a0, a1, b0, b1).T:
                rows, w = soon(w)
                p = motion.moved(a0[rows], w)
                q = motion.moved(a[rows, (i + 1) % 3], w) - p
                c0, c1 = b0[rows], b1[rows]
                n = _cross(q, c1)
                size = np.einsum("ij,ij->i", n, n)
                ok = size > 1e-20 * np.einsum("ij,ij->i", q, q) * np.einsum("ij,ij->i", c1, c1)
                size = np.where(ok, size, 1.0)
                s = np.einsum("ij,ij->i", _cross(c0 - p, c1), n) / size
                t = np.einsum("ij,ij->i", _cross(c0 - p, q), n) / size
                ok &= (s >= -1e-9) & (s <= 1 + 1e-9) & (t >= -1e-9) & (t <= 1 + 1e-9)
                take(rows, w, c0 + t[:, None] * c1, ok)
    far[every], at[every] = best, where
    return far, at


def _cross_now(a, b):
    """Whether each pair of triangles already passes through one another."""
    out = np.zeros(len(a), dtype=bool)
    for p, q in ((a, b), (b, a)):
        n = _cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
        d = np.einsum("ikj,ij->ik", p - q[:, :1], n)
        for k in range(3):
            d0, d1 = d[:, k], d[:, (k + 1) % 3]
            ok = np.minimum(d0, d1) < -1e-7
            ok &= np.maximum(d0, d1) > 1e-7
            s = d0 / np.where(ok, d0 - d1, 1.0)
            out |= ok & _in_triangle(p[:, k] + s[:, None] * (p[:, (k + 1) % 3] - p[:, k]), q, -1e-6)
    return out


def _spread(first, rows):
    """Every member of the clusters `rows`: (which of `rows`, member)."""
    n = first[rows + 1] - first[rows]
    which = np.repeat(np.arange(len(rows)), n)
    return which, np.arange(len(which)) - np.repeat(np.cumsum(n) - n, n) + first[rows][which]


def _near_pairs(box_a, box_b, size, period, cap):
    """
    The pairs of clusters that could touch within `cap` of motion, and the least motion each
    would need: every cluster is entered in each box of a grid it reaches, and only
    clusters in the same box are compared.
    """
    (alo, ahi, a0, aw), (blo, bhi, b0, bw) = box_a, box_b
    base = np.minimum(alo.min(axis=0), blo.min(axis=0))
    ga0, ga1 = (np.floor((x - base) / size).astype(np.int64) for x in (alo, ahi))
    gb0, gb1 = (np.floor((x - base) / size).astype(np.int64) for x in (blo, bhi))
    across = int(max(ga1[:, 1].max(), gb1[:, 1].max())) + 1

    def entries(g0, g1):
        n = (g1 - g0 + 1).prod(axis=1)
        which = np.repeat(np.arange(len(g0)), n)
        k = np.arange(len(which)) - np.repeat(np.cumsum(n) - n, n)
        wide = (g1 - g0 + 1)[which, 1]
        return which, g0[which, 0] + k // wide, g0[which, 1] + k % wide

    wa, ra, ca = entries(ga0, ga1)
    wb, rb, cb = entries(gb0, gb1)
    cell_a, cell_b = ra * across + ca, rb * across + cb
    order = np.argsort(cell_b, kind="stable")
    wb, cell_b = wb[order], cell_b[order]
    lo, hi = np.searchsorted(cell_b, cell_a, "left"), np.searchsorted(cell_b, cell_a, "right")
    n = hi - lo
    pa, pb, need = [], [], []
    start = 0
    ends = np.cumsum(n)
    while start < len(n):                                # a few million pairs at a time
        stop = max(start + 1, int(np.searchsorted(ends, (ends[start - 1] if start else 0) + 4_000_000, "right")))
        m = n[start:stop]
        k = np.repeat(np.arange(start, stop), m)
        j = lo[k] + np.arange(len(k)) - np.repeat(np.cumsum(m) - m, m)
        x, y = wa[k], wb[j]
        # Reported from one box only: the first that both reach.
        mine = (np.maximum(ga0[x, 0], gb0[y, 0]) == ra[k]) & (np.maximum(ga0[x, 1], gb0[y, 1]) == ca[k])
        x, y = x[mine], y[mine]
        ok = (alo[x] <= bhi[y]).all(axis=1) & (blo[y] <= ahi[x]).all(axis=1)
        x, y = x[ok], y[ok]
        gap = _gap(a0[x], aw[x], b0[y], bw[y], period)
        ok = gap <= cap
        pa.append(x[ok])
        pb.append(y[ok])
        need.append(gap[ok])
        start = stop
    return np.concatenate(pa), np.concatenate(pb), np.concatenate(need)


def _gap(a0, aw, b0, bw, period):
    """How far an interval at a0, aw long, can move up before it reaches the one at b0, bw long."""
    ahead = b0 - (a0 + aw)
    if period is None:
        return np.where(b0 + bw < a0, np.inf, np.maximum(ahead, 0.0))
    behind = np.mod(a0 - b0, period)                     # where a starts, seen from b's start
    gap = np.mod(b0 - a0, period) - aw
    return np.where(behind <= bw, 0.0, np.maximum(gap, 0.0))


def _first_touch(A, B, motion, cap):
    """
    How far A moves before it first touches B, up to `cap`: (how far, where, the face of A, the
    face of B), or (cap, None, -1, -1). Exact for these triangles; see the note above.
    """
    best, at, fa, fb = cap, None, -1, -1
    if not len(A.t) or not len(B.t):
        return best, at, fa, fb
    boxes_a, boxes_b = motion.boxes(A), motion.boxes(B)
    pa, pb, need = _near_pairs(_gathered(A, *boxes_a, motion.period), _gathered(B, *boxes_b, motion.period),
                               max(A.cell, B.cell), motion.period, cap)
    # A piece left as it came may be open or inside out, so its faces always count.
    lead_a = A.loose | (motion.leading(A.t).max(axis=1) >= 0)
    lead_b = B.loose | (motion.leading(B.t).min(axis=1) <= 0)
    ok = np.logical_or.reduceat(lead_a, A.first[:-1])[pa] & np.logical_or.reduceat(lead_b, B.first[:-1])[pb]
    pa, pb, need = pa[ok], pb[ok], need[ok]
    order = np.argsort(need, kind="stable")
    pa, pb, need = pa[order], pb[order], need[order]
    work = np.cumsum(np.diff(A.first)[pa] * np.diff(B.first)[pb])
    start = 0
    while start < len(pa) and need[start] <= best:
        stop = max(start + 1, int(np.searchsorted(work, (work[start - 1] if start else 0) + 400_000, "right")))
        rows = np.arange(start, stop)[need[start:stop] <= best]
        start = stop
        ka, ia = _spread(A.first, pa[rows])
        ok = lead_a[ia]
        ka, ia = ka[ok], ia[ok]
        # Every face of the one cluster with every face of the other.
        nb = np.diff(B.first)[pb[rows]][ka]
        ia = np.repeat(ia, nb)
        ib = np.arange(len(ia)) - np.repeat(np.cumsum(nb) - nb, nb) + np.repeat(B.first[pb[rows]][ka], nb)
        ok = lead_b[ib]
        ia, ib = ia[ok], ib[ok]
        ok = (boxes_a[0][ia] <= boxes_b[1][ib]).all(axis=1) & (boxes_b[0][ib] <= boxes_a[1][ia]).all(axis=1)
        ia, ib = ia[ok], ib[ok]
        gap = _gap(boxes_a[2][ia], boxes_a[3][ia], boxes_b[2][ib], boxes_b[3][ib], motion.period)
        order = np.argsort(gap, kind="stable")
        ia, ib, gap = ia[order], ib[order], gap[order]
        k, some = 0, 500                                 # few at first: they bring `best` down for the rest
        while k < len(ia) and gap[k] <= best:
            end = min(k + some, int(np.searchsorted(gap, best, "right")))
            i, j, now = ia[k:end], ib[k:end], gap[k:end] <= 0
            k, some = end, min(some * 4, 20_000)
            if now.any():
                now[now] = _cross_now(A.t[i[now]], B.t[j[now]])
                if now.any():
                    m = int(np.argmax(now))
                    return 0.0, B.t[j[m]].mean(axis=0), int(A.owner[i[m]]), int(B.owner[j[m]])
            far, where = _pair_touch(A.t[i], B.t[j], motion, best)
            m = int(np.argmin(far))
            if far[m] < best:
                best, at, fa, fb = float(far[m]), where[m], int(A.owner[i[m]]), int(B.owner[j[m]])
    return best, at, fa, fb


# ------------------------------------------------------------------ how far it tilts
def _bounds(v, f):
    """
    For each face, without looking inside it: the least and most distance from C, and the least
    and most angle from +z. A point of a triangle is never further than its longest edge
    over the square root of 3 from the nearest corner.
    """
    r = np.linalg.norm(v, axis=1)
    angle = np.arctan2(np.hypot(v[:, 0], v[:, 1]), v[:, 2])
    longest = np.zeros(len(f))
    for i, j in ((0, 1), (1, 2), (2, 0)):
        e = v[f[:, i]] - v[f[:, j]]
        longest = np.maximum(longest, np.einsum("ij,ij->i", e, e))
    off = np.sqrt(longest / 3)
    fr, fa = r[f], angle[f]
    r0 = np.maximum(fr.min(axis=1) - off, 1e-9)
    spread = np.where(off < r0, np.arcsin(np.minimum(off / r0, 1.0)), np.pi) + 1e-9
    return r0, fr.max(axis=1) + 1e-9, fa.min(axis=1) - spread, fa.max(axis=1) + spread


def _polar(t):
    """As _bounds, closer, for triangles already cut small: from the cone each one fits in."""
    c, s = _seen(t)
    angle = np.arctan2(np.hypot(c[:, 0], c[:, 1]), c[:, 2])
    return _origin_distance(t) - 1e-9, np.linalg.norm(t, axis=2).max(axis=1) + 1e-9, angle - s, angle + s


def _envelope(i0, i1, value, bins, worst):
    """np.maximum of `value` over each bin of the ranges i0..i1, a range at a time (two halves of a power of two)."""
    levels = int(np.log2(bins)) + 1
    table = np.full((levels, bins), worst)
    k = np.log2(np.maximum(i1 - i0 + 1, 1)).astype(np.int64)
    flat = table.ravel()
    np.maximum.at(flat, k * bins + i0, value)
    np.maximum.at(flat, k * bins + i1 - (1 << k) + 1, value)
    for level in range(levels - 1, 0, -1):
        half = 1 << (level - 1)
        table[level - 1] = np.maximum(table[level - 1], table[level])
        table[level - 1, half:] = np.maximum(table[level - 1, half:], table[level, :bins - half])
    return table[0]


def _can_meet(limb, body, within):
    """
    Which faces of the limb, and which of the body, could touch within `within` (radians) of
    tilt, in any direction and after any turn about the axis. Returns two masks and the least
    tilt any face left out could need.

    Why leaving the rest out is safe: turning about C keeps every point at its own distance
    from C, and tilting by an angle moves its direction from the axis by no more than that
    angle. So a point of the limb at distance r and angle s from the axis cannot reach a
    point of the body at the same distance and angle t until it has tilted by t - s. Faces are
    sorted by distance into 2048 shells; a face is kept if, in any shell it reaches, that
    difference could be under `within`.
    """
    (a0, a1, _, atop), (b0, b1, bleast, _) = limb, body
    if not len(a0) or not len(b0):
        return np.zeros(len(a0), dtype=bool), np.zeros(len(b0), dtype=bool), float(np.pi)
    lo = np.log(max(min(a0.min(), b0.min()), 1e-3))
    hi = np.log(max(a1.max(), b1.max())) + 1e-9
    bins = 2048
    step = (hi - lo) / bins

    def at(r):
        return np.clip(((np.log(np.maximum(r, 1e-3)) - lo) / step).astype(np.int64), 0, bins - 1)

    ia0, ia1, ib0, ib1 = at(a0), at(a1), at(b0), at(b1)
    top = _envelope(ia0, ia1, atop, bins, -np.inf)       # the limb's widest angle in each shell
    least = -_envelope(ib0, ib1, -bleast, bins, -np.inf)  # the body's least
    # The best partner over a face's own shells: the same table, read the other way.
    need_a = _range_best(least, ia0, ia1) - atop
    need_b = bleast + _range_best(-top, ib0, ib1)
    ka, kb = need_a <= within, need_b <= within
    left = np.concatenate([need_a[~ka], need_b[~kb], [np.pi]])
    return ka, kb, float(left.min())


def _range_best(values, i0, i1):
    """The least of `values` over each range i0..i1."""
    levels = int(np.log2(len(values))) + 1
    table = [values]
    for level in range(1, levels):
        half = 1 << (level - 1)
        prev = table[-1]
        nxt = prev.copy()
        nxt[:len(prev) - half] = np.minimum(prev[:len(prev) - half], prev[half:])
        table.append(nxt)
    table = np.stack(table)
    k = np.log2(np.maximum(i1 - i0 + 1, 1)).astype(np.int64)
    return np.minimum(table[k, i0], table[k, i1 - (1 << k) + 1])


def _slices(t, radii, want):
    """
    Where spheres about C cut triangles `t`: for every sphere the least (`want` -1) or most
    (+1) angle from +z on its arcs, the direction round z there, or nan where it meets none.
    Exact: each arc's ends are on the triangle's edges, and between them the angle can only
    turn where the circle runs highest or lowest.
    """
    r0, r1 = _origin_distance(t), np.linalg.norm(t, axis=2).max(axis=1)
    i0, i1 = np.searchsorted(radii, r0, "left"), np.searchsorted(radii, r1, "right")
    n = np.maximum(i1 - i0, 0)
    which = np.repeat(np.arange(len(t)), n)
    k = np.arange(len(which)) - np.repeat(np.cumsum(n) - n, n) + i0[which]
    best = np.full(len(radii), -np.inf)
    round_z = np.full(len(radii), np.nan)

    def offer(points, rows, ok):
        ang = want * np.arctan2(np.hypot(points[:, 0], points[:, 1]), points[:, 2])
        ang = np.where(ok, ang, -np.inf)
        keep = np.flatnonzero(ang > best[rows])
        rows, points, ang = rows[keep], points[keep], ang[keep]
        np.maximum.at(best, rows, ang)
        most = ang == best[rows]
        round_z[rows[most]] = np.arctan2(points[most, 1], points[most, 0])

    for start in range(0, len(which), 2_000_000):
        w, j = which[start:start + 2_000_000], k[start:start + 2_000_000]
        tri, r = t[w], radii[j]
        for e in range(3):
            a, b = tri[:, e], tri[:, (e + 1) % 3]
            ab = b - a
            A = np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-300)
            B, C = np.einsum("ij,ij->i", a, ab), np.einsum("ij,ij->i", a, a) - r * r
            disc = B * B - A * C
            root = np.sqrt(np.maximum(disc, 0))
            for s in ((-B - root) / A, (-B + root) / A):
                ok = (disc >= 0) & (s >= -1e-9) & (s <= 1 + 1e-9)
                offer(a + s[:, None] * ab, j, ok)
        normal = _cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-300)
        d = np.einsum("ij,ij->i", normal, tri[:, 0])
        rho = np.sqrt(np.maximum(r * r - d * d, 0))
        up = np.array([0.0, 0, 1.0]) - normal * normal[:, 2:3]
        size = np.linalg.norm(up, axis=1)
        ok = (size > 1e-9) & (r > np.abs(d))
        p = d[:, None] * normal - want * (rho / np.where(ok, size, 1.0))[:, None] * up
        offer(p, j, ok & _in_triangle(p, tri))
    return np.where(np.isfinite(best), want * best, np.nan), round_z


def _worst_turn(limb, body, extra, fine=1500):
    """
    The least tilt that can bring `limb` onto `body` over every direction and every turn of the
    limb about the axis: at each distance from C, the body's least angle from the axis less
    the limb's greatest. (least, the limb's direction round z there, the body's), or None
    where no distance has both. A second way to the answer of _first_touch, sharing none of it.
    """
    if not len(limb) or not len(body):
        return None
    ra, rb = (np.linalg.norm(t, axis=2) for t in (limb, body))
    lo = max(_origin_distance(limb).min(), _origin_distance(body).min())
    hi = min(ra.max(), rb.max())
    if hi <= lo:
        return None
    radii = [np.geomspace(lo, hi, fine), extra]
    for r in (ra, rb):                                   # and at the corners, where the outlines turn
        r = r.ravel()
        r = r[(r >= lo) & (r <= hi)]
        radii.append(np.sort(r)[:: max(1, len(r) // fine)])
    radii = np.unique(np.concatenate(radii))
    radii = radii[(radii >= lo) & (radii <= hi)]
    a, round_a = _slices(limb, radii, 1.0)
    b, round_b = _slices(body, radii, -1.0)
    gap = b - a
    if not np.isfinite(gap).any():
        return None
    k = int(np.nanargmin(gap))
    return float(gap[k]), float(round_a[k]), float(round_b[k])


def _moving_parts(lower, upper, frame, joint, flip, mm):
    """
    The two finished parts in the working frame: (frame, flip, then corners, faces, made and
    loose for the limb, and the same for the body).
    """
    flip = joint.get("flip", False) if flip is None else bool(flip)
    fr = _Frame(frame, joint, flip, mm)
    S, P = (lower, upper) if flip else (upper, lower)
    for part in (S, P):
        if part.get("made") is None:
            raise JointError("Make the joint first (shape): how far it moves is measured on the finished parts.")
    out = []
    for part in (S, P):
        out += [fr.to(part["vertices"]), np.asarray(part["faces"], dtype=np.int64), np.asarray(part["made"]),
                np.asarray(part["loose"], dtype=bool)]
    return fr, flip, *out


def tilt(lower, upper, frame, joint, flip=None, mm: float = 1.0, directions: int = DIRECTIONS) -> dict:
    """
    How far the finished joint tilts on this model before something touches: the two parts as
    `shape` gave them, in place. Returns

        directions   [{"direction_deg": towards where, from frame.u to frame.v, the upper part
                       leans, "tilt_deg", "stops": "neck" or "model", "at": the point of the
                       lower part it touches, model units, or None}]
        smallest_deg, largest_deg   over those directions, with the limb as it was cut
        any_turn_deg  the least over every direction after any turn about its own axis
        turns_all_round   whether the limb, straight, turns a full circle; "turn_deg": how far
                       each way when it does not
        neck_deg     where the neck meets the mouth or the opening: the most this joint can do
        beyond_deg   no face left out could touch before this
        message      for the person, where the tilt is under GOOD_TILT_DEG; else None

    The ball in its socket and the limb's end in its hollow are left out: they are spheres
    about C, apart by the clearance, and stay so however the limb turns. Everything else is
    measured on the faces themselves. What is far away is left out only where _can_meet
    shows it cannot be reached. The least tilt is found twice, by _first_touch and by _worst_turn,
    and the smaller is given.
    """
    fr, flip, sv, sf, smade, sloose, pv, pf, pmade, ploose = _moving_parts(lower, upper, frame, joint, flip, mm)
    count = max(DIRECTIONS, int(directions))
    # The neck against the mouth and the opening, read off the finished mesh.
    neck = pv[pf[pmade == NECK]]
    opening = sv[sf[smade == OPENING]]
    stop = _worst_turn(opening, neck, np.linspace(joint["socket_radius_mm"], joint["end_radius_mm"], 60), 60)
    neck_at = max(stop[0], 0.0) if stop else np.radians(joint["opening_deg"])

    limb_rows = np.flatnonzero(np.isin(smade, (SKIN, OPENING)))
    body_rows = np.flatnonzero(np.isin(pmade, (SKIN, CEILING)))
    ka, kb, beyond = _can_meet(_bounds(sv, sf[limb_rows]), _bounds(pv, pf[body_rows]), neck_at)
    limb_rows, body_rows = limb_rows[ka], body_rows[kb]
    asked = [len(limb_rows), len(body_rows)]
    sets = []
    for v, f, rows in ((sv, sf, limb_rows), (pv, pf, body_rows)):
        t, rows = _smaller(v[f[rows]], rows, CELL, lambda x: _seen(x)[1])
        sets.append([t, rows])
    if asked[0] and asked[1]:
        # Once more with the pieces: a long face of a coarse model reaches a long way round, and
        # most of it is nowhere near.
        *keep, closer = _can_meet(*(_polar(t) for t, _ in sets), neck_at)
        beyond = min(beyond, closer)
        sets = [[t[k], rows[k]] for (t, rows), k in zip(sets, keep)]
    (limb_t, limb_rows), (body_t, body_rows) = sets
    A, B = _Set(limb_t, limb_rows, sloose), _Set(body_t, body_rows, ploose)

    rows = []
    sign = -1.0 if flip else 1.0                         # the limb that moves here is the socket part
    n, u, v = (np.asarray(frame[k], dtype=np.float64) for k in "nuv")
    for a in 2 * np.pi * np.arange(count) / count:
        motion = _Turn(fr.turn @ _cross(n, np.cos(a) * u + np.sin(a) * v) * sign)
        far, at, _, _ = _first_touch(A, B, motion, neck_at)
        if flip and at is not None:                      # the place on the part that stayed still, as asked
            at = motion.moved(at[None], np.array([-far]))[0]
        rows.append({"direction_deg": round(float(np.degrees(a)), 1), "tilt_deg": round(float(np.degrees(far)), 2),
                     "stops": "neck" if at is None else "model",
                     "at": None if at is None else fr.back(at[None])[0].tolist()})
    least = min(r["tilt_deg"] for r in rows)

    # After any turn: at each distance from C, the widest of the limb against the nearest of the body.
    rim = np.linalg.norm(body_t.reshape(-1, 3), axis=1)
    just = joint["hollow_radius_mm"] * np.array([1.0, 1.0005, 1.001, 1.002, 1.005])
    extra = np.concatenate([just, rim[rim < joint["hollow_radius_mm"] * 1.02][:300]])
    # At a few distances first: that answer is reached, so only faces that could beat it are
    # then looked at closely.
    worst = _worst_turn(limb_t, body_t, just, 60)
    if worst is None or worst[0] >= neck_at:
        worst = _worst_turn(limb_t, body_t, extra, 300)
    else:
        near_a, near_b, _ = _can_meet(_polar(limb_t), _polar(body_t), max(worst[0], 0.0) + 1e-6)
        closer = _worst_turn(limb_t[near_a], body_t[near_b], extra, 300)
        worst = min([w for w in (worst, closer) if w is not None])
    any_turn, all_round, turn = neck_at, True, [360.0, 360.0]
    if worst is not None and worst[0] < neck_at:
        any_turn = max(worst[0], 0.0)
        if worst[0] > 0:
            # The same pose again, the other way: turned so the two places line up, then tilted.
            spin = _Turn([0.0, 0.0, 1.0])
            turned = spin.moved(limb_t.reshape(-1, 3), np.full(len(limb_t) * 3, worst[2] - worst[1])).reshape(-1, 3, 3)
            e = np.array([-np.sin(worst[2]), np.cos(worst[2]), 0.0])
            far = _first_touch(_Set(turned, limb_rows, sloose), B, _Turn(e), neck_at)[0]
            any_turn = min(any_turn, far)
        else:
            # (Flipped, the socket part turns the other way and so does z: the same axis either way.)
            both = [_first_touch(A, B, _Turn([0.0, 0.0, s]), 2 * np.pi) for s in (1.0, -1.0)]
            if any(b[1] is not None for b in both):
                all_round, turn = False, [round(float(np.degrees(b[0])), 1) for b in both]
    any_turn = min(round(float(np.degrees(any_turn)), 2), least)
    largest = max(r["tilt_deg"] for r in rows)
    return {"directions": rows, "smallest_deg": least, "largest_deg": largest, "any_turn_deg": any_turn,
            "turns_all_round": all_round, "turn_deg": turn, "neck_deg": round(float(np.degrees(neck_at)), 2),
            "beyond_deg": round(float(np.degrees(beyond)), 2), "faces_asked": asked,
            "message": _tilt_words(rows, least, largest, any_turn, all_round)}


def _tilt_words(rows, least, largest, any_turn, all_round):
    if least < GOOD_TILT_DEG:
        if any(r["stops"] == "model" for r in rows):
            if largest - least < 5:
                return (f"This joint will tilt about {np.floor(least):.0f} degrees before the parts touch. Put the "
                        "ball on the other part, or move the cut further out along the limb.")
            return (f"This joint will tilt between about {np.floor(least):.0f} and {np.floor(largest):.0f} degrees, "
                    "depending on the direction, before the parts touch. For more, turn the cut square to the limb, or "
                    "move it further out, clear of what is beside it.")
        return (f"This joint will tilt about {np.floor(least):.0f} degrees before its neck stops it. A bigger ball or "
                "a smaller clearance gives more.")
    if not all_round:
        return "The limb will not turn all the way round: another part of the model is in its way."
    if any_turn < GOOD_TILT_DEG:
        return (f"Turned about its own length, this limb may tilt only about {np.floor(any_turn):.0f} degrees before "
                "the parts touch.")
    return None


def ball_on_upper(lower, upper, frame, mm: float = 1.0) -> bool:
    """
    Which part the ball is better on: what `flip` should be where nobody has chosen. The ball
    goes on the part that spreads wider beside the cut (a shoulder, a head), because the
    hollow goes with the ball: a wide part with the hollow in it clears the limb, while a wide
    part resting on the limb's hollowed end meets its rim after a few degrees. Level parts
    (an arm cut halfway) keep it on the lower one.
    """
    (lv, lf, _, _), (uv_, uf, _, _) = _checked(lower, "lower"), _checked(upper, "upper")
    a, _ = _cut_faces((lv, lf), (uv_, uf), frame, mm)
    t = lv[lf[a]]
    area = np.linalg.norm(_cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    middle = (t.mean(axis=1) * area[:, None]).sum(axis=0) / area.sum()
    reach = float(np.linalg.norm(t.reshape(-1, 3) - middle, axis=1).max())
    turn = np.stack([np.asarray(frame[k], dtype=np.float64) for k in "uvn"])
    radii = np.linspace(1.15, 2.0, 12) * reach           # just past the cut's own edge, and out to twice that
    spread = []
    for v, f, way in ((lv, lf, -1.0), (uv_, uf, 1.0)):
        p = (v - middle) @ turn.T * [1.0, way, way]
        r0, r1, _, _ = _bounds(p, f)
        near = (r0 <= radii[-1]) & (r1 >= radii[0])
        spread.append(_slices(p[f[near]], radii, 1.0)[0])  # the widest angle from its own side of the axis
    wider = np.nan_to_num(spread[1]) - np.nan_to_num(spread[0])
    return bool(np.degrees(wider.mean()) > 5.0)


# ------------------------------------------------------------------ taking it apart
def pull_out(lower, upper, frame, joint, flip=None, mm: float = 1.0) -> dict:
    """
    Whether the limb comes off in a straight line along the joint's axis. The ball has to be
    forced through the mouth, `squeeze_mm` narrower than it: that is the joint's own click and is
    not counted as something in the way. Returns

        clear        nothing else is in the way until the ball is out (`needed_mm` of travel),
                     after which the limb can be moved any way
        free_mm      how far it moves before it touches something, or None if it is clear
        at           where it touches, on the lower part (model units), or None
        message      for the person when it is not clear, else None
    """
    fr, flip, sv, sf, smade, sloose, pv, pf, pmade, ploose = _moving_parts(lower, upper, frame, joint, flip, mm)
    # Out when the top of the ball is level with the lowest point of the limb round it.
    round_ball = np.isin(smade, (SOCKET, OPENING, END))
    needed = joint["diameter_mm"] / 2 - float(sv[sf[round_ball]][:, :, 2].min())
    # Only what could meet within that distance: a limb face and a body face over the same
    # place, the body's above.
    limb_t, body_t = sv[sf], pv[pf]
    low, high = np.maximum(limb_t.min(axis=(0, 1)), body_t.min(axis=(0, 1)))[:2], \
        np.minimum(limb_t.max(axis=(0, 1)), body_t.max(axis=(0, 1)))[:2]

    def over(t):
        p = t[:, :, :2]
        return (p.max(axis=1) >= low - 1e-6).all(axis=1) & (p.min(axis=1) <= high + 1e-6).all(axis=1)

    cell = max(needed / 8, 0.5)
    limb_over, body_over = over(limb_t), over(body_t)
    motion = _Slide()
    best = (np.inf, None)
    # The joint's own faces against each other are the click; every other pair counts.
    own = np.isin(pmade, (SKIN, CEILING))
    for of_limb, of_body in ((np.ones(len(sf), dtype=bool), own), (smade == SKIN, ~own)):
        a, b = np.flatnonzero(limb_over & of_limb), np.flatnonzero(body_over & of_body)
        keep_a, keep_b = _above(limb_t[a], body_t[b], needed, cell)
        sets = []
        for t, rows, loose in ((limb_t, a[keep_a], sloose), (body_t, b[keep_b], ploose)):
            t, rows = _smaller(t[rows], rows, 2 * cell, lambda x: (x.max(axis=1) - x.min(axis=1))[:, :2].max(axis=1))
            sets.append(_Set(t, rows, loose, cell))
        far, at, _, _ = _first_touch(sets[0], sets[1], motion, needed)
        if at is not None and far < best[0]:
            best = (far, at)
    free, at = best
    out = {"clear": at is None, "needed_mm": round(needed, 2), "free_mm": None if at is None else round(free, 2),
           "squeeze_mm": joint["grip_mm"], "at": None, "message": None}
    if at is not None:
        # `at` is on the ball part. The upper part is the one that is pulled; flipped, the ball part moves.
        if flip:
            at = at - np.array([0.0, 0.0, free])
        out["at"] = fr.back(at[None])[0].tolist()
        out["message"] = (f"The limb cannot be pulled straight off: after {free:.1f} mm it meets another part of the "
                          f"model, and it needs {needed:.1f} mm to free the ball. Turn the cut so the limb comes away "
                          "from what is beside it, or move the cut further out.")
    return out


def _above(a, b, reach, cell):
    """Which faces of `a` have a face of `b` over them within `reach`, and which of `b` one of `a` under them:
    judged on a coarse grid, so some extra are kept and none is missed."""
    if not len(a) or not len(b):
        return np.zeros(len(a), dtype=bool), np.zeros(len(b), dtype=bool)
    lo = np.minimum(a.min(axis=(0, 1)), b.min(axis=(0, 1)))[:2]
    span = np.maximum(a.max(axis=(0, 1)), b.max(axis=(0, 1)))[:2] - lo
    size = max(cell, float(span.max()) / 400)
    dims = np.floor(span / size).astype(np.int64) + 1

    def marks(t):
        g0 = np.floor((t[:, :, :2].min(axis=1) - lo) / size).astype(np.int64)
        g1 = np.floor((t[:, :, :2].max(axis=1) - lo) / size).astype(np.int64)
        n = (g1 - g0 + 1).prod(axis=1)
        # A face that spans hundreds of cells would fill the list: it is simply kept.
        big = n > 256
        rows = np.flatnonzero(~big)
        which = np.repeat(rows, n[rows])
        k = np.arange(len(which)) - np.repeat(np.cumsum(n[rows]) - n[rows], n[rows])
        wide = (g1 - g0 + 1)[which, 1]
        return which, (g0[which, 0] + k // wide) * dims[1] + g0[which, 1] + k % wide, big

    cells = int(dims.prod())
    wa, ca, big_a = marks(a)
    wb, cb, big_b = marks(b)
    za, zb = a[:, :, 2], b[:, :, 2]
    top_b, low_a = np.full(cells, -np.inf), np.full(cells, np.inf)
    np.maximum.at(top_b, cb, zb.max(axis=1)[wb])
    np.minimum.at(low_a, ca, za.min(axis=1)[wa])
    keep_a, keep_b = big_a.copy(), big_b.copy()
    over_any = zb.max(axis=1)[big_b].max() if big_b.any() else -np.inf
    under_any = za.min(axis=1)[big_a].min() if big_a.any() else np.inf
    np.logical_or.at(keep_a, wa, np.maximum(top_b[ca], over_any) >= za.min(axis=1)[wa] - 1e-9)
    np.logical_or.at(keep_b, wb, np.minimum(low_a[cb], under_any) <= zb.max(axis=1)[wb] + 1e-9)
    low_b, top_a = np.full(cells, np.inf), np.full(cells, -np.inf)
    np.minimum.at(low_b, cb, zb.min(axis=1)[wb])
    np.maximum.at(top_a, ca, za.max(axis=1)[wa])
    if not big_b.any():
        far = np.ones(len(a), dtype=bool)
        np.logical_and.at(far, wa, low_b[ca] > za.max(axis=1)[wa] + reach)
        keep_a &= ~far | big_a
    if not big_a.any():
        far = np.ones(len(b), dtype=bool)
        np.logical_and.at(far, wb, top_a[cb] < zb.min(axis=1)[wb] - reach)
        keep_b &= ~far | big_b
    return keep_a, keep_b
