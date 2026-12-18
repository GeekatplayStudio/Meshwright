"""
Several drawn cuts planned on the model as it is, and made together
(docs/design/PART_CUTTING.md, stage 1).

Each cut is a flat plane through one limb, or through the whole model, with joints placed
by the engine or by hand. The single cut (engine/cut.py) is made of steps that do not know
about each other; the same steps are used here, in this order:

  1. **Section**: where a plane crosses the model, the outline it leaves and what lies
     behind it. Needs only the faces at the plane, so it is quick on a large model.
  2. **Joints**: where they go and whether they fit (`plan`). What lies behind a cut face
     includes the faces the *other* cuts will leave, so a pin never reaches through a
     neighbouring cut.
  3. **Separate**: all the planes through the model at once, only at the faces they cross,
     and which parts that leaves. A part is whatever is still joined by an edge, so this
     answers "does this cut free anything" for all the cuts together: an arm resting on a
     hip is freed by two cuts, neither of which frees it alone.
  4. **Assemble**: the faces closed, the joints put in, the parts moved apart.

**The order of the list does not matter.** Nothing moves until the end, so every plane
passes where it was drawn; and the cuts are taken in an order of their own (`canonical`),
so the result is the same to the last bit.

**Moving apart.** Two parts that meet at a cut are moved apart by that cut's gap along its
own direction, whatever else either of them moves by, so every pin comes straight out of its
hole. A hand cut off a moving arm therefore moves with the arm and then by its own gap.

**Cuts that cross** inside the model are refused: the faces would need to be split along
each other and a joint could lie across the crossing. One can be made first and the other
drawn on the parts.

**A cut can be curved** (engine/curved_face.py): its face is then a height over the plane instead of
the plane itself. A corner's distance from the cut is all that changes for the steps above; a joint
stands on a level pad at its own height (`Joint.lift`), and what lies behind it is measured from there.

Nothing here knows about the window, a printer or a file: it takes corners and faces and
gives corners and faces back.
"""
from __future__ import annotations

import json

import numpy as np

from engine import connectors as CON
from engine import curved_face as FACE
from engine import cut as CUT
from engine import cut_main as CM
from engine import drawn_loop as LOOP
from engine import drawn_shells as DS
from engine import joint_tab as TAB
from engine import posable as POSE

KINDS = ("tab",) + CON.KINDS
WORD = {"tab": "tab", "pin": "pin", "dowel": "dowel", "snap": "snap pin", "ball": "ball"}
DEPTH_MOST_MM = 100.0            # as a cut with pins takes today
CLEARANCE_MOST_MM = 1.0
# Two cut faces nearer than this leave a sheet no printer makes, and one that touches another
# at a corner cannot be told from one that crosses it.
APART_MM = 0.5
FAR_SPARE_MM = 10.0              # beyond the deepest joint: more than its clearance and the widest nozzle's wall (6 mm)
PEG_SPARE_MM = 2.0               # beyond a peg's end when the parts are shown apart, as cut.py
COLLIDE_MM3 = 0.01               # two parts overlapping by less than this only touch
COLLIDE_FACES = 6_000_000        # past this the check that parts stand clear is not run


def problem(code: str, message: str, joint_id=None, level: str = "stop") -> dict:
    return {"level": level, "code": code, "message": message, "joint_id": joint_id}


class HeldPart(CUT.CutError):
    """A part cut free at both ends that cannot be taken out from between them."""

    def __init__(self, message, cuts):
        super().__init__(message)
        self.cuts = cuts


def canonical(cut: dict):
    """What the cuts are sorted by: where they are, from the top down, then everything else about them."""
    joint = cut["joint"]
    items = sorted(json.dumps({k: v for k, v in item.items() if k != "id"}, sort_keys=True)
                   for item in joint.get("items") or ())
    at, n = cut["at"], cut["normal"]
    return (-float(at[2]), float(at[0]), float(at[1]), *(float(x) for x in n), cut["scope"], joint["mode"],
            str(joint.get("kind")), items, str(joint.get("fit")), json.dumps(cut.get("loop") or []))


# ------------------------------------------------------------------ the model, once
class Model:
    """A model's corners and faces, and which faces share an edge (worked out once, kept between previews)."""

    def __init__(self, vertices, faces):
        self.V = np.asarray(vertices, dtype=np.float64)
        self.F = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
        self.size = float(np.ptp(self.V, axis=0).max()) if len(self.V) else 0.0
        self._pairs = self._shells = self._longest = None
        self._contacts = {}

    def shells(self):
        """(how many shells the model is in, the shell of each face): faces joined edge to edge."""
        if self._shells is None:
            from scipy import sparse
            from scipy.sparse.csgraph import connected_components

            a, b = self.pairs()[:2]
            n = len(self.F)
            count, shell = connected_components(sparse.coo_matrix((np.ones(len(a), dtype=np.int8), (a, b)), shape=(n, n)),
                                                directed=False)
            self._shells = count, shell.astype(np.int32)
        return self._shells

    def longest(self):
        """The longest edge of each face, in mm."""
        if self._longest is None:
            best = np.zeros(len(self.F))
            for i, j in ((0, 1), (1, 2), (2, 0)):
                d = self.V[self.F[:, i]] - self.V[self.F[:, j]]
                np.maximum(best, np.einsum("ij,ij->i", d, d), out=best)
            self._longest = np.sqrt(best).astype(np.float32)
        return self._longest

    def contacts(self, shells):
        """Where `shells` (their numbers) touch or cross: drawn_shells.contacts, its faces those of the model."""
        key = tuple(np.asarray(shells).tolist())
        if key not in self._contacts:
            count, shell = self.shells()
            number = np.full(count, -1, dtype=np.int64)
            number[list(key)] = np.arange(len(key))
            rows = np.flatnonzero(number[shell] >= 0)
            own, f = number[shell[rows]], self.F[rows]
            lows, highs = boxes_of(self.V, f, own, len(key))
            pairs, points = DS.contacts(self.V, f, own, lows, highs, self.size)
            self._contacts[key] = rows[pairs], points
        return self._contacts[key]

    def pairs(self):
        """(face, face, corner, corner) of every edge two faces share; an edge of more than two, in a chain."""
        if self._pairs is None:
            F, count = self.F, max(len(self.V), 1)
            a = np.concatenate([F[:, 0], F[:, 1], F[:, 2]])
            b = np.concatenate([F[:, 1], F[:, 2], F[:, 0]])
            key = np.minimum(a, b) * count + np.maximum(a, b)
            order = np.argsort(key, kind="stable")
            key = key[order]
            same = np.flatnonzero(key[1:] == key[:-1])
            one, two = order[same] % len(F), order[same + 1] % len(F)
            key = key[same]
            self._pairs = tuple(x.astype(np.int32) for x in (one, two, key // count, key % count))
        return self._pairs


class _Behind:
    """
    connectors.Behind, quick where a limb has half a million faces behind it. What is asked is always
    the lowest point over a small region, so a few hundred of the lowest faces there give a figure
    that only a face reaching lower still can beat: the rest need not be measured. The answer is the
    same, to the last bit, as measuring them all.

    Planning one posable ball asks some 250 times about the same centre, and looking through the box
    of every face for each was most of a preview of a million faces. So the faces near the last
    centre are kept, and the answers given there (`key`), until another centre is asked about.
    """
    FIRST = 250

    def __init__(self, flat, height, faces, eps):
        self.all = CON.Behind(flat, height, faces, eps)
        self.low = height[self.all.faces].min(axis=1)
        self._centre, self._out, self._rows, self._said = None, 0.0, None, {}

    def _some(self, rows):
        few = CON.Behind.__new__(CON.Behind)
        few.flat, few.height = self.all.flat, self.all.height
        few.faces, few.lo, few.hi = self.all.faces[rows], self.all.lo[rows], self.all.hi[rows]
        return few

    def _touching(self, x, y, reach, rows=None):
        """The faces (of `rows`, or of all) whose boxes reach the square `reach` round a point."""
        lo, hi = (self.all.lo, self.all.hi) if rows is None else (self.all.lo[rows], self.all.hi[rows])
        hit = np.flatnonzero((hi[:, 0] >= x - reach) & (lo[:, 0] <= x + reach) & (hi[:, 1] >= y - reach)
                             & (lo[:, 1] <= y + reach))
        return hit if rows is None else rows[hit]

    def least(self, centre, reach: float, measure, key=None) -> float:
        """
        The least that `measure` (of a connectors.Behind) finds among the faces within `reach` of `centre`.
        `key`: what tells this question from any other about the same centre, where it may be asked again.
        """
        x, y, reach = float(centre[0]), float(centre[1]), float(reach)
        if self._centre != (x, y):
            self._centre, self._out, self._rows, self._said = (x, y), -1.0, None, {}
        if key is not None and key in self._said:
            return self._said[key]
        if reach > self._out:
            # Twice as far as asked: the questions come in rings that grow.
            self._out = 2 * reach
            self._rows = self._touching(x, y, self._out)
        best = self._least_of(self._touching(x, y, reach, self._rows), measure)
        if key is not None:
            self._said[key] = best
        return best

    def _least_of(self, near, measure) -> float:
        best, few = np.inf, self.FIRST
        while len(near) > 2 * few:
            order = np.argpartition(self.low[near], few)
            best = min(best, measure(self._some(near[order[:few]])))
            near = near[order[few:]]
            near = near[self.low[near] < best]
            few *= 4                                     # the lowest can all lie just outside the region
        return min(best, measure(self._some(near))) if len(near) else best


class _Behinds:
    """What lies behind a cut face, when several things do: the nearest of them."""

    def __init__(self, parts):
        self.parts = parts

    def _least(self, centre, reach, measure, key=None):
        return float(min(p.least(centre, reach, measure, key) for p in self.parts))

    def within(self, centre, radius: float):
        return self._least(centre, radius, lambda b: b.within(centre, radius), key=float(radius))

    def within_box(self, centre, half_w: float, half_h: float, angle: float):
        return self._least(centre, float(np.hypot(half_w, half_h)),
                           lambda b: b.within_box(centre, half_w, half_h, angle))

    def round_slot(self, centre, half_w: float, half_t: float, angle: float, wall: float):
        """
        How far the material goes over a rectangle and `wall` round it, its corners rounded: the
        same region whose edge on the cut face is checked, so a tab that has its wall there is not
        then refused for a corner of a box that sticks out of a round limb. A hair less than the
        wall, so a side exactly that far off does not count as behind it.
        """
        wall = max(wall - 1e-4, 0.0)
        c, s = np.cos(angle), np.sin(angle)
        corners = [np.asarray(centre) + np.array([x * c - y * s, x * s + y * c])
                   for x in (-half_w, half_w) for y in (-half_t, half_t)]

        def measure(b):
            return min(b.within_box(centre, half_w + wall, half_t, angle),
                       b.within_box(centre, half_w, half_t + wall, angle), *(b.within(q, wall) for q in corners))
        return self._least(centre, float(np.hypot(half_w, half_t)) + wall, measure)


# ------------------------------------------------------------------ 1. the section
class Section:
    """
    Where one cut's plane crosses the model. Raises cut.CutError, in words, where it misses,
    where the model is open, or where separate pieces overlap.

    `rings`: the cut face's outlines in the flat view (u, v of cut._basis, mm, measured from
    the model's own zero, as cut._FaceView has them); `cap`: the closed face as triangles in
    the model's own units; `rows`: the faces at the plane; `crossed`: those it cuts;
    `corners`: corners of the model that lie on it.

    `surface` (curved_face.Surface): the face curves by it, over the plane, which is then only what
    heights are measured from. The limb cut is the one its loop goes round.
    """

    def __init__(self, model: Model, normal, at, scope: str, unit: float, surface=None):
        self.n, self.at = CUT._unit(normal), np.asarray(at, dtype=np.float64).reshape(3)
        self.unit, self.scope, self.model = float(unit), scope, model
        self.surface = surface
        if surface is not None:
            self.n = surface.n
        self.u, self.v = CUT._basis(self.n)
        self.h0 = float(np.dot(self.at, self.n))
        self.grids, self._behind = {}, {}                # (places tried for joints, what lies behind either side)
        self._folded, self._last = None, {}
        V, F, n = model.V, model.F, self.n
        d = self.distances(V)
        s = np.sign(d).astype(np.int8)
        if not (s > 0).any() or not (s < 0).any():
            if surface is not None:
                raise FACE.LoopError(FACE.NOT_ROUND)
            raise CUT.Misses("The cut plane misses the model: move it so it passes through the model, then cut "
                             "again.")
        # One byte a corner, so a million faces are sorted into above, below and at the plane at once.
        code = np.where(s > 0, 1, np.where(s < 0, 2, 4)).astype(np.uint8)
        any_of = code[F[:, 0]] | code[F[:, 1]] | code[F[:, 2]]
        self._codes = any_of
        at_plane = np.flatnonzero(((any_of & 3) == 3) | ((any_of & 4) > 0))
        sub = F[at_plane]
        self.places, raised = None, np.zeros(len(sub), dtype=bool)
        if scope != "all":
            try:
                place = CM.place(model, at_plane, s, d, n, self.at) if scope == "main" else \
                    CUT._place(V, sub, s, d, n, self.at if surface is None else surface.loop[0])
            except CUT.Misses as why:
                raise (why if surface is None else FACE.LoopError(FACE.NOT_ROUND)) from why
            if place is None:
                raise CUT.Misses("The cut plane only touches the model: move it so it passes through, then cut "
                                 "again.")
            only, corners, self.places, raised = place
            corners &= s == 0
        else:
            only = (any_of[at_plane] & 3) == 3
            corners = s == 0
        near = only | corners[sub].any(axis=1)
        self.rows, self.crossed, self.raised = at_plane[near], at_plane[only], at_plane[raised]
        self.corners = np.unique(F[self.rows][corners[F[self.rows]]])
        used, local = np.unique(F[self.rows], return_inverse=True)
        V2, F2, side, _, _, self.faces_cut = CUT._split(V[used], local.reshape(-1, 3), n, d[used], s[used], None,
                                                         only[near], raised[near])
        on = np.ones(len(V2), dtype=bool)
        on[:len(used)] = corners[used]
        loops = CUT._loops(F2[side < 0], on)
        CUT._loops(F2[side > 0], on)                     # the other part's face must close as well
        if not loops:
            raise CUT.Misses("The cut plane only touches the model: move it so it passes through, then cut again.")
        self._pieces = (V2, F2[on[F2].any(axis=1)], side[on[F2].any(axis=1)])
        self.loops = [V2[lp] for lp in loops]
        self.rings = [self.flat(V2[lp[::-1]]) for lp in loops]
        self.notes = [] if surface is None else self._goes_round()
        # A hole in the cut face has to be inside an outline of it, all of it, or it is a piece facing inwards
        # that runs through the skin there, and its edge would be closed by neither part.
        outlines = [r for r in self.rings if CON._area(r) > 0]
        for hole in self.rings if outlines else ():      # (all of it inwards: _cap says so)
            if CON._area(hole) < 0 and (not any(CON._inside(hole[:1], *CON._edges([r]))[0] for r in outlines)
                                        or any(CUT._cross(hole, np.roll(hole, -1, axis=0), r, np.roll(r, -1, axis=0))
                                               for r in outlines)):
                raise CUT.CutError(CUT.RUN_THROUGH)
        self.groups = CON.outline_groups(self.rings)
        self.cap = V2[CUT._cap(V2, loops, n)] if surface is None else self._sheet_cap()
        if surface is not None:
            # Where to try a joint is found on an outline of fewer corners; whether it fits there, on all of them.
            total = sum(area for area, _ in self.groups)
            for k, (area, own) in enumerate(self.groups):
                CON.grid_for(self.grids, k, [r[FACE.thinned(r, 600)] for r in own], area, total)
        e = np.cross(self.cap[:, 1] - self.cap[:, 0], self.cap[:, 2] - self.cap[:, 0])
        self.area = float(np.linalg.norm(e, axis=1).sum() / 2) * self.unit ** 2
        self.thickness = TAB.facing([self.groups[0][1][0]])[1] if self.groups else 0.0
        self.box = (np.min([r.min(axis=0) for r in self.rings], axis=0),
                    np.max([r.max(axis=0) for r in self.rings], axis=0))

    def distances(self, points) -> np.ndarray:
        if self.surface is None:
            return CUT._distances(points, self.at, self.n, self.model.size)
        d = self.offset(np.asarray(points, dtype=np.float64)) / self.unit
        d[np.abs(d) <= CUT.SNAP * max(self.model.size, 1.0)] = 0.0
        return d

    def offset(self, points) -> np.ndarray:
        """How far over the cut face points are, along its direction, mm."""
        return self.height(points) if self.surface is None else self.height(points) - self.surface.lift(self.flat(points))

    def flat(self, points) -> np.ndarray:
        """Points of the model in this cut's flat view, mm."""
        return np.column_stack([points @ self.u, points @ self.v]) * self.unit

    def height(self, points) -> np.ndarray:
        return (points @ self.n - self.h0) * self.unit

    def point(self, flat, lift: float = 0.0) -> np.ndarray:
        """A point of the flat view, on the plane in the model, or `lift` mm over it."""
        on = (flat[0] * self.u + flat[1] * self.v) / self.unit + self.h0 * self.n
        return on if not lift else on + lift / self.unit * self.n

    def lift(self, flat) -> float:
        """How high the cut face is over its plane at a place of the flat view (mm): nought on a flat cut."""
        return 0.0 if self.surface is None else float(self.surface.lift(np.asarray(flat, dtype=np.float64)[None])[0])

    # ------------------------------------------------------------ only where the face is curved
    def _goes_round(self) -> list:
        """
        Whether the cut is the one the loop was drawn for: its edge passes every point of the loop, and goes
        through the skin there rather than along it. Raises LoopError; else what to say about it.
        """
        surface = self.surface
        ring = max(self.loops, key=lambda r: abs(CON._area(self.flat(r))))
        nxt = np.roll(ring, -1, axis=0)
        off = np.array([CUT._from_segments(p, ring, nxt) for p in surface.loop]) * self.unit
        k = int(np.argmax(off))
        if off[k] > max(0.1, 0.004 * surface.size):
            # One point off the limb bends the face all round, so the furthest off can be another one.
            raise FACE.LoopError(f"This loop does not follow one part of the model all the way. Look at point {k + 1}, "
                                 "and at any point you have just moved: each has to be on the same limb, in order "
                                 "round it.")
        # Along the skin instead of through it: a patch on one side, with no limb inside.
        t = self.model.V[self.model.F[self.crossed]]
        skin = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        size = np.linalg.norm(skin, axis=1)
        grazes = np.abs(skin @ self.n) > 0.95 * size     # under 18 degrees between the two
        if size[grazes].sum() > 0.5 * size.sum():
            raise FACE.LoopError("This loop lies on one side of the model, so the cut would only shave the surface. Turn "
                                 "the model as you click, so the points go right round the limb.")
        far = FACE.outside(surface.ring, self.flat(ring))
        if far.max() > 0.3 * surface.size:
            return ["The cut goes on round a side where no point was clicked. Look at it there, and add a point to "
                    "move it."]
        return []

    def _sheet_cap(self) -> np.ndarray:
        points, faces = self.sheet()
        return points[faces]

    def sheet(self, pads=()) -> tuple:
        """
        The cut face to look at and to measure by: (corners in the model, faces), with the pads of its joints.
        An outline of thousands of corners is drawn with some of them; the cut itself is made with all.
        """
        whole = [self.flat(r[::-1]) for r in self.loops]
        if sum(CON._area(r) for r in whole) <= 0:
            raise CUT.OpenAtCut("The model's surface faces inwards where the cut goes, so the cut face cannot be "
                                "closed the right way round. Run Repair first, then cut again.")
        area = sum(max(CON._area(r), 0.0) for r in whole)
        spacing = FACE.spacing_for(self.surface.size, area, 2000)
        for room in (400, 200, 100):                     # corners of the outlines, and again as many round the pads
            most = [max(24, int(room * len(r) / sum(len(q) for q in self.loops))) for r in self.loops]
            rings = [r[::-1][FACE.thinned(r[::-1], m)] for r, m in zip(self.loops, most)]
            flat = [self.flat(r) for r in rings]
            places, faces, corners = FACE.graded(flat, pads, spacing, FACE.SHEET_MOST,
                                                 lambda p: FACE.padded(self.surface, pads, p), 0.05,
                                                 max(16, room // max(len(pads), 1)))
            if len(faces) + sum(corners) <= FACE.SHEET_MOST + 500:
                break
        high = FACE.padded(self.surface, pads, places)
        start = sum(len(r) for r in flat)
        extra = [faces]
        for pad, count in zip(pads, corners):            # the pads closed, level
            ids = np.arange(start, start + count)[::-1]
            high[ids] = pad.lift
            extra.append(np.column_stack([np.full(count - 2, ids[0]), ids[1:-1], ids[2:]]))
            start += count
        points = (places[:, :1] * self.u + places[:, 1:] * self.v + high[:, None] * self.n) / self.unit + self.h0 * self.n
        points[:sum(len(r) for r in rings)] = np.vstack(rings)
        return points, np.vstack(extra)

    def behind(self, which: int):
        """
        The part on one side (+1 above, -1 below) behind the cut face, from the model's own
        faces. Only those over the cut face are kept: nothing beside it can be behind a joint.
        """
        if which not in self._behind:
            V, F = self.model.V, self.model.F
            flat, lo, hi = self.flat(V), self.box[0], self.box[1]
            code = ((flat[:, 0] < lo[0]) * 1 + (flat[:, 0] > hi[0]) * 2 + (flat[:, 1] < lo[1]) * 4
                    + (flat[:, 1] > hi[1]) * 8).astype(np.uint8)
            beside = code[F[:, 0]] & code[F[:, 1]] & code[F[:, 2]]
            mine = (self._codes & 1) > 0 if which > 0 else (self._codes & 2) > 0
            over = F[(beside == 0) & mine & ((self._codes & 3) != 3)]
            used, local = np.unique(over, return_inverse=True)
            # The faces the plane crosses, as the cut will leave them.
            V2, F2, side = self._pieces
            # And those it would cross but this cut leaves whole, being another part of the model at the
            # same height: a sloping underside dips through the plane and is still what a hole comes
            # out of. The part of each on this side of the plane.
            past = ((self._codes & 3) == 3) & (beside == 0)
            past[self.crossed] = False
            extra = V[F[past]].reshape(-1, 3)
            extra = _clipped(extra.reshape(-1, 3, 3), self.offset(extra) * which)
            points = np.vstack([V[used], V2, extra])
            faces = np.vstack([local.reshape(-1, 3), F2[side == which] + len(used),
                               np.arange(len(extra)).reshape(-1, 3) + len(used) + len(V2)])
            eps = 1e-6 * float(max(np.ptp(flat[:, 0]), np.ptp(flat[:, 1])) or 1.0)
            self._behind[which] = _Behind(self.flat(points), self.depths(points, which), faces, eps)
        return self._behind[which]

    def depths(self, points, which: int) -> np.ndarray:
        """
        How far points are into the side `which` (mm): from the plane, or on a curved cut from a level that all of
        that side is past, so that nothing behind a hollow of the face is taken for being in front of it.
        """
        return self.height(points) * which if self.surface is None else self.height(points) * which + self._past(which)

    def _past(self, which: int) -> float:
        return 1.0 - self.surface.span[0] if which > 0 else 1.0 + self.surface.span[1]

    def over(self, cap) -> bool:
        """Whether another cut's face lies over this one's, near enough that it could limit its joints."""
        points = cap.reshape(-1, 3)
        flat, high = self.flat(points), self.height(points)
        if max(float(high.min()), -float(high.max())) > self._deepest():
            return False
        return bool(np.all(flat.min(axis=0) <= self.box[1]) and np.all(flat.max(axis=0) >= self.box[0]))

    def _deepest(self) -> float:
        """
        Further from the cut (mm) than any joint on it looks: the deepest pin that may be asked for, with its
        clearance and its wall; or a posable ball's hollow, whose radius goes by how far across the face is
        (joint_ball.plan: at most 1.25 times the way from the ball to the face's furthest edge).
        """
        most = max(DEPTH_MOST_MM, 1.5 * float(np.linalg.norm(self.box[1] - self.box[0]))) + FAR_SPARE_MM
        return most if self.surface is None else most + float(max(np.abs(self.surface.span)))

    def region(self, flat) -> int | None:
        return _region(self.groups, flat)

    def once(self, what: str, key, work):
        """
        `work()`, or the answer it gave last time for the same `key`. For what a joint asks of this cut alone:
        its plan is made again whenever a cut near it moves, and this part of it comes out the same.
        """
        if what not in self._last or self._last[what][0] != key:
            self._last[what] = key, work()
        return self._last[what][1]

    @property
    def folded(self) -> bool:
        """
        Whether an outline of the cut crosses itself: the skin folds over itself there, often by a hundredth
        of a millimetre. A flat joint is none the worse for it; a posable ball sometimes cannot be made.
        """
        if self._folded is None:
            from shapely import LinearRing

            self._folded = not all(LinearRing(ring).is_simple for ring in self.rings)
        return self._folded

    def refused(self, ball) -> str | None:
        """
        Why this posable ball (posable.Posable, planned) cannot be made on this cut, "" where it can: found
        by making it, with no other cut. That is a few seconds' work on a model of a million faces, so it is
        asked only where the skin is folded: how far it is folded does not tell which joints fail, as folds a
        thousand times smaller failed than others that did not. None where this cut alone cannot tell.
        """
        return self.once("refused", (ball.u, ball.v, ball.diameter, ball.clearance, ball.fit, ball.flip,
                                     *ball.settings.key()), lambda: self._try(ball))

    def _try(self, ball) -> str | None:
        alone, section = Plan(), self
        alone.joints.append(ball)
        if self.model.shells()[0] > 1:                   # only what the cut goes through: eyes and buttons stay whole
            shell = self.model.shells()[1]
            section = Section(Model(self.model.V, self.model.F[np.isin(shell, shell[self.crossed])]), self.n, self.at,
                              self.scope, self.unit)
        try:
            made = Separated(section.model, [section])
            if made.still_joined():
                return None
            assemble(made, [alone], 0.0, apart=False)
        except POSE.CannotShape as why:
            # However the fold shows itself, what to do about it is the same.
            return POSE.J.FOLDED if getattr(why.__cause__, "code", "") == "folded" else str(why)
        except CUT.CutError:                             # not about the ball: whoever cuts it says what it is
            return None
        return ""


def _clipped(triangles, height) -> np.ndarray:
    """The part of each triangle where `height` (one per corner, in a row) is over nought: corners, three by three."""
    h = height.reshape(-1, 3)
    out = []
    for lone, sign in ((1, 1.0), (2, -1.0)):             # one corner over the plane, or two and one under it
        rows = np.flatnonzero((h > 0).sum(axis=1) == lone)
        if not len(rows):
            continue
        k = np.argmax(h[rows] * sign, axis=1)            # the corner on its own side
        a, b, c = (triangles[rows, (k + i) % 3] for i in range(3))
        ha, hb, hc = (h[rows, (k + i) % 3] for i in range(3))
        ab = a + (ha / (ha - hb))[:, None] * (b - a)
        ac = a + (ha / (ha - hc))[:, None] * (c - a)
        out += [np.stack([a, ab, ac], axis=1)] if lone == 1 else [np.stack([ab, b, c], axis=1),
                                                                  np.stack([ab, c, ac], axis=1)]
    return np.concatenate(out).reshape(-1, 3) if out else np.zeros((0, 3))


def _region(groups, flat) -> int | None:
    """Which separate outline of a cut face a point is on; None outside it or in one of its holes."""
    for k, (_, own) in enumerate(groups):
        if CON._inside(np.asarray(flat, dtype=np.float64).reshape(1, 2), *CON._edges(own))[0]:
            return k
    return None


HOLES_APART_MM = 0.01    # between the walls of one hole in two pieces that overlap: nothing to a printer


def _regions(groups, flat) -> list:
    """
    Every separate outline of a cut face a point is on, the largest first: more than one where pieces of the
    model lie inside one another or overlap.
    """
    at = np.asarray(flat, dtype=np.float64).reshape(1, 2)
    return [k for k, (_, own) in enumerate(groups) if CON._inside(at, *CON._edges(own))[0]]


def middle_of(ring) -> np.ndarray:
    """The middle of an outline's area (flat view), or of its corners where that is outside it."""
    x, y = ring[:, 0], ring[:, 1]
    cross = x * np.roll(y, -1) - np.roll(x, -1) * y
    if abs(cross.sum()) > 1e-12:
        middle = np.array([((x + np.roll(x, -1)) * cross).sum(), ((y + np.roll(y, -1)) * cross).sum()]) \
            / (3.0 * cross.sum())
        if CON._inside(middle[None], *CON._edges([ring]))[0]:
            return middle
    return ring.mean(axis=0)


# ------------------------------------------------------------------ cuts that meet
def _intervals(section: Section, other: Section, along):
    """Where the line the two planes share runs through this cut's face, as pairs along `along`."""
    marks = []
    for loop in section.loops:
        h = (loop @ other.n - other.h0) * other.unit
        a, b, ha, hb = loop, np.roll(loop, -1, axis=0), h, np.roll(h, -1)
        go = (ha > 0) != (hb > 0)
        t = ha[go] / (ha[go] - hb[go])
        marks.append((a[go] + t[:, None] * (b[go] - a[go])) @ along)
    marks = np.sort(np.concatenate(marks)) * section.unit
    return marks[: len(marks) // 2 * 2].reshape(-1, 2)


def _nearer(section: Section, other: Section, limit: float) -> bool:
    """Whether any point of this cut's outline is within `limit` mm of the other cut's face."""
    points = []
    for loop in section.loops:
        nxt = np.roll(loop, -1, axis=0)
        steps = np.maximum(np.ceil(np.linalg.norm(nxt - loop, axis=1) * section.unit / 0.25), 1).astype(np.int64)
        steps = np.minimum(steps, 400)
        edge = np.repeat(np.arange(len(loop)), steps)
        t = (np.arange(len(edge)) - np.repeat(np.cumsum(steps) - steps, steps)) / steps[edge]
        points.append(loop[edge] + t[:, None] * (nxt - loop)[edge])
    points = np.vstack(points)
    high = np.abs(other.height(points))
    flat = other.flat(points)
    near = (high < limit) & np.all((flat > other.box[0] - limit) & (flat < other.box[1] + limit), axis=1)
    if not near.any():
        return False
    a, b = CON._edges(other.rings)
    flat, high = flat[near], high[near]
    beside = np.where(CON._inside(flat, a, b), 0.0, CON._segment_distance(flat, a, b))
    return bool((np.hypot(high, beside) < limit).any())


def meet(one: Section, two: Section) -> str | None:
    """"cross" where two cut faces pass through each other, "close" where they all but touch; else None."""
    if one.surface is not None or two.surface is not None:
        return _meet_curved(one, two)
    along = np.cross(one.n, two.n)
    size = float(np.linalg.norm(along))
    if size > 1e-9:
        along /= size
        a, b = _intervals(one, two, along), _intervals(two, one, along)
        if len(a) and len(b):
            if (np.minimum(a[:, None, 1], b[None, :, 1]) - np.maximum(a[:, None, 0], b[None, :, 0]) > 0).any():
                return "cross"
    return "close" if _nearer(one, two, APART_MM) or _nearer(two, one, APART_MM) else None


def _meet_curved(one: Section, two: Section) -> str | None:
    """As `meet`, where a face is curved: each one's small triangles against the other's height."""
    close = False
    for a, b in ((one, two), (two, one)):
        if a.surface is None:                            # a flat face has few triangles, and they are long
            t = DS.samples(a.cap, max(a.thickness, 1.0) / 40 / a.unit, most=200)[0]
            points = np.vstack([a.cap.reshape(-1, 3), t])
            edges = None
        else:
            points = a.cap.reshape(-1, 3)
            k = np.arange(len(points)).reshape(-1, 3)
            edges = np.vstack([k[:, [0, 1]], k[:, [1, 2]], k[:, [2, 0]]])
        flat = b.flat(points)
        off = b.offset(points)
        if edges is not None:
            p, q = edges.T
            go = (off[p] > 0) != (off[q] > 0)
            p, q = p[go], q[go]
            if len(p):
                t = (off[p] / (off[p] - off[q]))[:, None]
                if CON._inside(flat[p] + t * (flat[q] - flat[p]), *CON._edges(b.rings)).any():
                    return "cross"
        # Straight up is further than square to a face that slopes: the slope is allowed for.
        slope = 1.0 if b.surface is None else np.cos(np.radians(b.surface.steepest_deg))
        near = (np.abs(off) * slope < APART_MM) & ((flat > b.box[0] - APART_MM) & (flat < b.box[1] + APART_MM)).all(axis=1)
        if near.any():
            c, d = CON._edges(b.rings)
            beside = np.where(CON._inside(flat[near], c, d), 0.0, CON._segment_distance(flat[near], c, d))
            close = close or bool((np.hypot(off[near] * slope, beside) < APART_MM).any())
    return "close" if close else None


# ------------------------------------------------------------------ 2. the joints
def _crosses(a, b, c, d) -> bool:
    """Whether any segment a-b crosses any segment c-d (2D)."""
    def side(p, q, r):
        return ((q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1])
                - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0]))
    a, b, c, d = a[:, None], b[:, None], c[None], d[None]
    return bool((((side(a, b, c) > 0) != (side(a, b, d) > 0)) & ((side(c, d, a) > 0) != (side(c, d, b) > 0))).any())


def _between(polygon, rings) -> float:
    """How far a joint's outline is from the nearest edge of `rings`; -1 where it crosses one, or lies over it."""
    a, b = CON._edges([polygon])
    c, d = CON._edges(rings)
    if _crosses(a, b, c, d) or CON._inside(c, a, b).any():
        return -1.0
    return float(min(CON._segment_distance(polygon, c, d).min(), CON._segment_distance(c, a, b).min()))


class Settings:
    """What the joints are made for: the printer's kind, its wall, and each kind's clearance (mm)."""

    def __init__(self, technology: str, wall: float, clearance: dict):
        self.technology, self.wall, self.clearance = technology, float(wall), dict(clearance)

    def key(self):
        return self.technology, self.wall, tuple(sorted(self.clearance.items()))


class Joint:
    """
    One joint of a cut, all its sizes worked out: `x`, `y` in the flat view; `peg` the side its
    peg stands on (-1 the lower part, +1 the upper; a dowel has none); `shapes` its outlines.
    """

    def __init__(self, section: Section, given: dict, settings: Settings):
        self.section, self.settings = section, settings
        self.id, self.kind = str(given["id"]), given["kind"]
        self.u, self.v = float(given.get("u") or 0.0), float(given.get("v") or 0.0)
        start = section.flat(section.at[None])[0]
        self.x, self.y = float(start[0] + self.u), float(start[1] + self.v)
        self.angle = float(np.radians(float(given.get("angle_deg") or 0.0)))
        self.width, self.thick, self.diameter, self.depth = (float(given.get(k) or 0.0) for k in (
            "width_mm", "thick_mm", "diameter_mm", "depth_mm"))
        typed = given.get("clearance_mm")
        self.clearance = float(settings.clearance[self.kind] if typed is None else typed)
        self.ridge = bool(given.get("ridge", True)) and self.kind == "tab"
        self.flip = bool(given.get("flip")) and self.kind != "dowel"
        self.problems, self.limits = [], {}
        self.region = section.region((self.x, self.y))
        # The curve it stands on and how high its pad is over the cut's plane. A flat cut has neither, nor has the
        # flat place the fit strip settles its joints on (fit_strip._Flat), which is not a Section.
        self.surface = getattr(section, "surface", None)
        self.lift = section.lift((self.x, self.y)) if self.surface is not None else 0.0

    # what it is made of
    @property
    def word(self) -> str:
        return WORD[self.kind]

    @property
    def wide(self) -> float:
        """The clearance its hole is planned with: a snap pin's has a groove round it."""
        if self.kind == "snap":
            return 2 * self.clearance + CON.SNAP_PROUD_MM.get(self.settings.technology, 0.3)
        return self.clearance

    @property
    def ball(self) -> dict:
        return CON.ball_profiles(self.diameter, self.clearance, self.settings.technology)[2]

    def sides(self):
        """The sides that get a hole."""
        return (-1, 1) if self.kind == "dowel" else (-1,) if self.flip else (1,)

    def reach(self) -> float:
        """How far the peg stands out of its own cut face, mm."""
        return 0.0 if self.kind == "dowel" else self.ball["height"] if self.kind == "ball" else self.depth

    def outline(self) -> np.ndarray:
        """Its hole's widest outline, in the flat view: what needs the wall round it."""
        if self.kind == "tab":
            return TAB.mouth(self.width, self.thick, self.clearance, (self.x, self.y), self.angle)
        r = CON.hole_radius(self.diameter / 2 + self.wide)
        a = np.arange(CON.SEGMENTS) * (2 * np.pi / CON.SEGMENTS)
        return np.column_stack([self.x + r * np.cos(a), self.y + r * np.sin(a)])

    def stop(self, code, message):
        self.problems.append(problem(code, message, self.id))

    def note(self, code, message):
        self.problems.append(problem(code, message, self.id, "note"))

    @property
    def ok(self) -> bool:
        return not any(p["level"] == "stop" for p in self.problems)

    def _profiles(self, looser: float = 0.0):
        c, depth = self.clearance + looser, self.depth
        r = self.diameter / 2
        if self.kind == "snap":
            return CON.snap_profiles(self.diameter, depth, c, self.settings.technology)[:2]
        if self.kind == "ball":
            return CON.ball_profiles(self.diameter, c, self.settings.technology)[:2]
        return [(r, 0.0), (r, depth), (0.0, depth)], [(r + c, 0.0), (r + c, depth + c), (0.0, depth + c)]

    def built(self, which: int, start: int, looser: float = 0.0):
        """
        What this joint puts on the cut face of side `which`: (corners, faces, the ring on the
        cut face), corners numbered from `start`, in the model's units. `looser`: mm more gap round a hole.
        """
        s = self.section
        peg = self.kind != "dowel" and (which > 0) == self.flip
        # A peg and its hole both go into the part that has the hole.
        into = s.n * (which if not peg else -which)
        if self.kind == "tab":
            tab, slot, _ = TAB.levels(self.width, self.thick, self.depth, self.clearance + looser, self.ridge,
                                      self.settings.technology)
            return TAB.lofted(tab if peg else slot, (self.x, self.y), self.angle,
                              s.h0 * s.n if not self.lift else (s.h0 + self.lift / s.unit) * s.n, s.u, s.v, into, s.unit,
                              start, cavity=not peg)
        male, female = self._profiles(looser)
        profile = [(a / s.unit, b / s.unit) for a, b in (male if peg else female)]
        return CON.revolved(profile, self.middle(), into, s.u, s.v, start, cavity=not peg)

    def middle(self) -> np.ndarray:
        """Where it stands on the cut face, in the model."""
        return self.section.point((self.x, self.y)) if not self.lift else self.section.point((self.x, self.y), self.lift)

    def solid(self, hole: int = 0):
        """
        The peg as a closed solid, where it stands (a dowel: the whole dowel), for drawing; or
        with `hole` (a side) the hollow there, as a solid.
        """
        s = self.section
        if hole:
            points, faces, ring = self.built(hole, 0)
            faces = faces[:, ::-1]                       # a hollow's walls face into it
            into = s.n * hole
        elif self.kind == "dowel":
            r, depth = self.diameter / 2 / s.unit, self.depth / s.unit
            points, faces, ring = CON.revolved([(r, 0.0), (r, 2 * depth), (0.0, 2 * depth)],
                                               self.middle() - s.n * depth, s.n, s.u, s.v, 0, False)
            into = s.n
        else:
            points, faces, ring = self.built(1 if self.flip else -1, 0)
            into = s.n * (-1 if self.flip else 1)
        foot = np.column_stack([np.full(len(ring) - 2, ring[0]), ring[1:-1], ring[2:]])
        return points, np.vstack([faces, CON.orient(points, foot, np.broadcast_to(-into, (len(foot), 3)))])

    def shown(self) -> dict:
        """As the contract gives it back: every size filled in, its limits and its shape."""
        try:
            points, faces = self.solid()
            shape = {"vertices": [round(float(x), 5) for x in points.ravel()], "faces": faces.ravel().tolist()}
        except (CON.ConnectorError, ValueError):
            shape = {"vertices": [], "faces": []}        # a size it cannot have: the problem says so
        tab = self.kind == "tab"
        return {"id": self.id, "kind": self.kind, "u": round(self.u, 4), "v": round(self.v, 4),
                "angle_deg": round(float(np.degrees(self.angle)), 3) if tab else 0.0,
                "width_mm": round(self.width, 3) if tab else 0.0, "thick_mm": round(self.thick, 3) if tab else 0.0,
                "diameter_mm": 0.0 if tab else round(self.diameter, 3), "depth_mm": round(self.depth, 3),
                "clearance_mm": round(self.clearance, 4), "ridge": self.ridge, "flip": self.flip,
                "ok": self.ok, "limits": self.limits, "shape": shape}

    # room for its pad, on a curved cut
    def _level(self, outline, gap: float) -> bool:
        """Whether a level pad has room under `outline`, which is `gap` mm from the cut's edge (curved_face.Pad)."""
        return FACE.Pad(self.surface, outline, (self.x, self.y), self.settings.wall, gap).ok

    def _edge_words(self, gap: float, smaller: str) -> str:
        if self.surface is None or gap < self.settings.wall + FACE.PAD_SPARE_MM:
            return f"This {self.word} is too close to the edge. Move it in, or make it {smaller}."
        return (f"The cut curves too much round this {self.word} to give it a level place to stand. Make it smaller, or move "
                "it to where the cut is flatter.")

    # does it fit
    def settle(self, rooms):
        """
        Work out the sizes left on Auto, and check the rest. `rooms`: what lies behind each side
        ({-1, +1}: within and within_box). Every problem is kept, with what to do.
        """
        if not np.isfinite(self.clearance) or not 0.0 <= self.clearance <= CLEARANCE_MOST_MM:
            self.stop("joint_size", f"Choose a clearance from 0 to {CLEARANCE_MOST_MM:g} mm on each side, or leave it "
                                    "empty.")
            self.clearance = float(self.settings.clearance[self.kind])
        self._settle_tab(rooms) if self.kind == "tab" else self._settle_round(rooms)

    def _outside(self) -> bool:
        if self.region is None:
            self.stop("pin_edge", f"This {self.word} is not on the cut face. Move it in.")
            return True
        if self.surface is not None and len(_regions(self.section.groups, (self.x, self.y))) > 1:
            self.stop("pin_edge", f"Two pieces of the model overlap under this {self.word}, so it cannot be made on a "
                                  "curved cut. Join the pieces first (Weld pieces), or choose No join.")
            return True
        return False

    def _between_limits(self, value, limits, what) -> bool:
        if limits[0] - 1e-9 <= value <= limits[1] + 1e-9:
            return True
        self.stop("joint_size", f"Choose a {self.word} from {limits[0]:g} to {limits[1]:g} mm {what}.")
        return False

    def _too_deep(self, most, least):
        if most >= least - 1e-9:
            self.stop("pin_deep", f"There is not enough material behind this {self.word}. Make it shorter: up to "
                                  f"{np.floor(most * 10 + 1e-6) / 10:g} mm fits here.")
        else:
            self.stop("pin_deep", f"There is not enough material behind this {self.word}, even at its shortest "
                                  f"({least:g} mm). Move it, or move the cut to a thicker place.")

    def _settle_tab(self, rooms):
        s, wall, c, tech = self.section, self.settings.wall, self.clearance, self.settings.technology
        here = np.array([self.x, self.y])
        outside = self._outside()
        typed_depth = self.depth
        if not (self.width and self.thick):
            if outside:
                self.width, self.thick = self.width or TAB.WIDTH_MM[0], self.thick or TAB.THICK_MM[0]
            else:
                own = s.groups[self.region][1]
                room = float(CON.room(own, here[None])[0])
                share, sizes = TAB.size_at(own, here, [self.angle], clearance=c, wall=wall, room=room,
                                           width=self.width, thick=self.thick)
                self.width, self.thick = sizes(share[0, 0], 0, self.angle)
        good = self._between_limits(self.width, TAB.WIDTH_MM, "wide")
        good &= self._between_limits(self.thick, TAB.THICK_MM, "thick")

        def room_behind(width, thick):
            reach = TAB.footprint(thick, c)
            return min(rooms[side].round_slot(here, width / 2 + reach, thick / 2 + reach, self.angle, wall)
                       for side in self.sides()) - TAB.roof(c) - wall

        def edge(width, thick):
            outline = TAB.mouth(width, thick, c, here, self.angle)
            gap = _between(outline, s.rings)
            return gap if self.surface is None or gap < wall or self._level(outline, gap) else -1.0

        # A slot that breaks out of the side has nothing behind it there either: one thing to say, not two.
        if not outside and good and edge(self.width, self.thick) < wall - 1e-6:
            gap = _between(TAB.mouth(self.width, self.thick, c, here, self.angle), s.rings)
            self.stop("pin_edge", self._edge_words(gap, "narrower"))
        at_edge = any(p["code"] == "pin_edge" for p in self.problems)

        least = TAB.least_depth(self.thick, c, self.ridge, tech)
        most = -1.0 if at_edge else min(room_behind(self.width, self.thick), TAB.DEPTH_MM[1])
        if not typed_depth:
            self.depth = TAB.auto_depth(self.thick, most, least)
            if self.depth < least:
                self.depth = least
                if not at_edge:
                    self._too_deep(most, least)
        elif typed_depth < least - 1e-9 or typed_depth > TAB.DEPTH_MM[1]:
            self.stop("joint_size", f"Choose a tab from {least:g} to {TAB.DEPTH_MM[1]:g} mm deep"
                                    + (", or turn its click off to make it shorter." if self.ridge and least
                                       > TAB.DEPTH_MM[0] and typed_depth < least else "."))
        elif not at_edge and typed_depth > most + 1e-9:
            self._too_deep(most, least)

        def widest(test, limits, now):
            """
            The largest size that keeps the wall round the slot, to a tenth of a millimetre. Where none
            does, the size it has: a joint dragged past the edge and back must not come back smaller.
            """
            lo, hi = int(round(limits[0] * 10)), int(round(limits[1] * 10))
            if outside or test(lo / 10) < wall - 1e-6:
                return float(min(max(now, limits[0]), limits[1]))
            while lo < hi:
                mid = (lo + hi + 1) // 2
                lo, hi = (mid, hi) if test(mid / 10) >= wall - 1e-6 else (lo, mid - 1)
            return lo / 10

        self.limits = {"width_mm": [TAB.WIDTH_MM[0], widest(lambda w: edge(w, self.thick), TAB.WIDTH_MM,
                                                                  self.width)],
                       "thick_mm": [TAB.THICK_MM[0], widest(lambda t: edge(self.width, t), TAB.THICK_MM,
                                                                   self.thick)],
                       "depth_mm": [least, float(max(least, min(self.depth, TAB.DEPTH_MM[1]) if at_edge
                                                  else np.floor(most * 10 + 1e-6) / 10))]}
        if self.ok:
            if not TAB.one_way(self.width, self.thick, self.depth, c):
                self.note("joint_size", f"With {c:g} mm of clearance this tab is small enough to go in turned round "
                                        "too. Make it thicker, or the clearance smaller, so it goes in one way only.")
            if tech == "fdm" and self.thick < TAB.THIN_MM:
                self.note("other", f"A tab under {TAB.THIN_MM:g} mm thick, printed standing up in filament, can snap "
                                   "along its layers: handle it gently.")

    def _settle_round(self, rooms):
        s, wall, c, tech = self.section, self.settings.wall, self.clearance, self.settings.technology
        here = np.array([self.x, self.y])
        outside = self._outside()
        name = "ball joint" if self.kind == "ball" else self.word
        least_d, most_d = CON._limits(name)[:2]
        # To the nearest edge of any outline: where pieces overlap, the middle of the inner one is on the cut
        # face too, and CON.room's even-odd test calls it outside.
        edge = float(CON._segment_distance(here[None], *CON._edges(s.rings))[0])
        room = -1.0 if outside else edge
        fits = 2.0 * ((room - wall) * np.cos(np.pi / CON.SEGMENTS) - self.wide)
        if self.surface is not None:
            fits = self._widest_level(room, fits, least_d, most_d)
        typed_depth = self.depth if self.kind != "ball" else 0.0
        if not self.diameter:
            try:
                self.diameter = CON.sizes(room, self.wide, wall, None, name)
            except CON.ConnectorError:
                self.diameter = least_d
            if self.surface is not None:
                self.diameter = max(least_d, min(self.diameter, float(np.floor(fits * 2 + 1e-6) / 2)))
        good = self._between_limits(self.diameter, (least_d, most_d), "across")
        # Where none fits, the size it has (see _settle_tab).
        self.limits = {"diameter_mm": [least_d, float(max(least_d, min(most_d, np.floor(fits * 10 + 1e-6) / 10
                                                                       if fits >= least_d else self.diameter)))]}
        if good and not outside and self.diameter > fits + 1e-6:
            self.stop("pin_edge", self._edge_words(room - CON.hole_radius(self.diameter / 2 + self.wide),
                                                   "smaller" if self.kind == "ball" else "narrower"))
        d = self.diameter
        need = CON.hole_radius(d / 2 + self.wide) + wall - 1e-4     # a side exactly that far off is not behind it
        at_edge = any(p["code"] == "pin_edge" for p in self.problems)
        behind = -1.0 if at_edge else min(rooms[side].within(here, need) for side in self.sides())

        def room_behind(point, radius):
            return min(rooms[side].within(point, radius) for side in self.sides())
        if self.kind == "ball":
            facts = self.ball
            self.depth = facts["socket_depth"]
            self.limits["depth_mm"] = [round(self.depth, 3)] * 2
            if good and not at_edge and behind - wall < self.depth - 1e-9:
                self.stop("pin_deep", f"The socket for a {d:g} mm ball needs {self.depth:.1f} mm of material behind the "
                                      f"cut face, and there is {max(behind - wall, 0):.1f} mm. Choose a smaller ball, "
                                      "or move the cut to a thicker place.")
            if self.ok:
                # The flat faces meet at the edge nearest the ball, long before its neck stops it.
                tilt = min(facts["tilt"], float(np.degrees(np.arcsin(min(1.0, facts["gap"] / max(edge, 1e-9))))))
                self.note("other", f"This joint will tilt about {tilt:.0f} degrees before the parts touch.")
            return
        most = min(-1.0 if at_edge else CON.hole_room(room_behind, here, need + 1e-4 - wall, self.wide, wall), DEPTH_MOST_MM)
        least = max(CON.MIN_DEPTH_MM, 0.5 * d)
        if self.kind == "snap":
            bump = c + CON.SNAP_PROUD_MM.get(tech, 0.3)
            least = max(least, float(np.ceil((2 * bump + 0.6) * 10 - 1e-9) / 10))     # room for its ridge
        if typed_depth:
            if typed_depth < least - 1e-9 or typed_depth > DEPTH_MOST_MM:
                self.stop("joint_size", f"Choose a depth from {least:g} to {DEPTH_MOST_MM:g} mm for this {self.word}.")
            elif not at_edge and typed_depth > most + 1e-9:
                self._too_deep(most, least)
        else:
            self.depth = float(min(np.clip(1.5 * d, 4.0, 20.0), max(np.floor(most * 2) / 2, 0.0)))
            if self.depth < least:
                self.depth = least
                if not at_edge:
                    self._too_deep(most, least)
        self.limits["depth_mm"] = [least, float(max(least, min(self.depth, DEPTH_MOST_MM) if at_edge
                                                    else np.floor(most * 10 + 1e-6) / 10))]
        if self.ok and tech == "fdm" and d < 3.0:
            self.note("other", f"A {self.word} under 3 mm across, printed in filament, can snap along its layers: "
                               "handle it gently, or use dowels." if self.kind != "dowel" else
                               "A dowel under 3 mm across is easy to snap: handle it gently.")


    def _widest_level(self, room, fits, least, most) -> float:
        """The widest that also has room for its level pad, to a tenth of a millimetre; -1 where none does."""
        def good(d):
            r = CON.hole_radius(d / 2 + self.wide)
            a = np.arange(CON.SEGMENTS) * (2 * np.pi / CON.SEGMENTS)
            return self._level(np.column_stack([self.x + r * np.cos(a), self.y + r * np.sin(a)]), room - r)

        lo, hi = int(round(least * 10)), int(np.floor(min(fits, most) * 10 + 1e-6))
        if hi < lo or not good(lo / 10):
            return -1.0
        while lo < hi:
            mid = (lo + hi + 1) // 2
            lo, hi = (mid, hi) if good(mid / 10) else (lo, mid - 1)
        return lo / 10


class Plan:
    """
    A cut's joints: `joints`, and what to say about the cut as a whole (`problems`). `pads`: on a curved cut,
    the level place under each joint that can be made (curved_face.Pad), else None.
    """

    def __init__(self):
        self.joints, self.problems, self.pads, self.checked = [], [], None, False

    @property
    def said(self) -> list:
        return self.problems + [p for j in self.joints for p in j.problems]

    def kind(self) -> str:
        kinds = {j.kind for j in self.joints}
        return "none" if not kinds else kinds.pop() if len(kinds) == 1 else "mixed"


def gaps_for(plans, gap: float) -> np.ndarray:
    """How far apart each cut's two sides stand (mm): `gap`, or what its longest peg needs to come clear."""
    reach = [max([j.reach() for j in p.joints], default=0.0) for p in plans]
    return np.array([max(float(gap), r + PEG_SPARE_MM if r else 0.0) for r in reach])


def rooms_behind(section: Section, others) -> dict:
    """What lies behind each side of the cut face: the model, and the faces the `others` will leave."""
    caps = [o.cap for o in others if section.over(o.cap)]
    out = {}
    for which in (-1, 1):
        parts = []
        for cap in caps:
            if section.surface is not None:              # only what is on this side of the curve
                cap = cap[(section.offset(cap.reshape(-1, 3)).reshape(-1, 3) * which > 0).any(axis=1)]
            points = cap.reshape(-1, 3)
            parts.append(_Behind(section.flat(points), section.depths(points, which),
                                 np.arange(len(points)).reshape(-1, 3), 1e-9))
        out[which] = _Lazy(section, which, parts)
    return out


class _Lazy:
    """What lies behind one side, its model part sorted only if a joint asks (a pin asks one side)."""

    def __init__(self, section, which, parts):
        self.section, self.which, self.parts = section, which, parts

    def _all(self):
        return _Behinds([self.section.behind(self.which)] + self.parts)

    def _from(self, centre, depth):
        """A depth as the joint standing at `centre` has it: from its own pad."""
        s = self.section
        return depth if s.surface is None else depth - s._past(self.which) - self.which * s.lift(centre)

    def within(self, *where):
        return self._from(where[0], self._all().within(*where))

    def within_box(self, *where):
        return self._from(where[0], self._all().within_box(*where))

    def round_slot(self, *where):
        return self._from(where[0], self._all().round_slot(*where))


def plan(section: Section, joint: dict, others, settings: Settings, wider=None) -> Plan:
    """
    The joints of one cut: placed by the engine, or as given by hand and checked. `wider`: a
    function, whether a posable ball tilts further on the upper part (asked only where nobody chose).
    """
    out = Plan()
    rooms = rooms_behind(section, others)
    curved = section.surface is not None
    if curved and joint["mode"] == "auto" and joint["kind"] in ("ball", POSE.KIND):
        out.problems.append(problem("ball_curved", NEEDS_FLAT.format(_a_ball(joint["kind"]))))
        return out
    if joint["mode"] == "hand":
        items = joint["items"]
        for item in items:
            if item["kind"] == POSE.KIND and curved:
                out.joints.append(POSE.Posable(section, item, settings))      # drawn, so it can be seen and changed
            elif item["kind"] == POSE.KIND:
                out.joints.append(_posable(section, item, rooms, others, settings, wider))
            else:
                out.joints.append(Joint(section, item, settings))
                out.joints[-1].settle(rooms)
        balls = [j for j in out.joints if j.kind in ("ball", POSE.KIND)]
        if balls and curved:
            for j in balls:
                j.problems = []
                j.stop("ball_curved", NEEDS_FLAT.format(_a_ball(j.kind)))
        elif balls and section.scope != "limb":
            for j in balls:
                j.stop("ball_alone", ONE_LIMB.format(_a_ball(j.kind)))
        elif balls and len(out.joints) > 1:
            for j in balls:
                j.stop("ball_alone", f"{_a_ball(j.kind)} turns, so it must be the only joint on its cut. Remove the "
                                     "others, or use pins or a tab instead of the ball.")
        tabs = [j for j in out.joints if j.kind == "tab" and j.region is not None
                and any(p["code"] == "pin_edge" for p in j.problems)]
        if tabs and not _tab_fits(section, settings, tabs[0].clearance):
            why = _thin_wall(section, rooms, settings) or TAB_NARROW
            for j in tabs:
                j.problems = [p for p in j.problems if p["code"] != "pin_edge"]
                j.stop("tab_narrow", why)
    elif joint["kind"] == POSE.KIND:
        if section.scope != "limb":
            out.problems.append(problem("ball_alone", ONE_LIMB.format(_a_ball(POSE.KIND))))
            return out
        made = _posable(section, {"id": "auto1", "fit": joint["fit"]}, rooms, others, settings, wider)
        if made.joint is None:                           # nothing to show: what is wrong is the cut's
            out.problems += [dict(p, joint_id=None) for p in made.problems]
        else:
            out.joints.append(made)
    elif joint["kind"] != "none":
        out = _either_way(section, joint["kind"], rooms, settings)
        if any(p["code"] in ("tab_narrow", "pin_deep", "pin_edge") for p in out.problems):
            why = _thin_wall(section, rooms, settings)
            if why:
                out.problems = [dict(p, message=why) if p["level"] == "stop" else p for p in out.problems]
    _side_by_side(section, out, settings.wall)
    return out


def _side_by_side(section, out: Plan, wall: float):
    """The joints against each other, once: and on a curved cut the pads they stand on."""
    if out.checked:
        return
    out.checked = True
    _overlaps(out, wall)
    if section.surface is None:
        return
    out.pads = []
    good = [j for j in out.joints if j.ok and j.kind != POSE.KIND]
    outlines = [j.outline() for j in good]
    for i, (j, outline) in enumerate(zip(good, outlines)):
        # Half the way to the next joint is this one's.
        edge = _between(outline, section.rings)
        next_ = min((_between(outline, [other]) / 2 for k, other in enumerate(outlines) if k != i), default=np.inf)
        pad = FACE.Pad(section.surface, outline, (j.x, j.y), wall, min(edge, next_))
        if pad.ok:
            out.pads.append(pad)
        elif next_ < edge:
            j.stop("joint_overlap", f"This {j.word} is too close to another joint for a curved cut, where each needs a level "
                                    "place to stand. Move them apart, or make one smaller.")
        else:
            j.stop("pin_edge", j._edge_words(edge, "narrower"))


NEEDS_FLAT = ("{} turns, so it needs a flat cut. Draw a line across the limb here instead of a loop, or choose a locking tab "
              "or pins.")
ONE_LIMB = "{} joins one limb. Set this cut to go through one limb only, or use pins or a tab."


def _a_ball(kind) -> str:
    """The two balls are two joints: each is called by its own name, or the person looks for the other one."""
    return "A posable ball" if kind == POSE.KIND else "A ball joint"


def _posable(section, item, rooms, others, settings, wider):
    made = POSE.Posable(section, item, settings)
    made.settle(rooms, wider, [o.cap for o in others if section.over(o.cap)])
    if made.ok and section.folded:
        why = section.refused(made)
        if why:
            made.stop("other", why)
        elif why is None:                                # other cuts are needed to free this part
            made.problems.append(problem("other", MAY_BE_FOLDED, made.id, "note"))
    return made


MAY_BE_FOLDED = ("The model's surface folds over itself where this cut goes, so this ball may be refused when the cuts are "
                 "made. If it is, move the cut a little along the limb, or use a locking tab or pins.")


TAB_NARROW = ("This cut is too narrow for a locking tab. Use a pin, or move the cut to a thicker place.")


def _tab_fits(section, settings, clearance) -> bool:
    total = sum(area for area, _ in section.groups)
    return any(TAB.place(own, CON.grid_for(section.grids, k, own, area, total), clearance=clearance,
                         wall=settings.wall, depth_room=lambda *where: np.inf, technology=settings.technology) is not None
               for k, (area, own) in enumerate(section.groups))


def _either_way(section, kind, rooms, settings) -> Plan:
    """
    The joints of a cut on Auto: the holes go into the upper part, and where that is too thin for them into
    the lower one instead (`flip`). Where neither takes them, what is wrong is said of the first.
    """
    def placed(flip, spare=0.0, keyed=True):
        out = Plan()
        if kind == "tab":
            _auto_tabs(section, rooms, settings, out, flip, spare)
        else:
            _auto_round(section, kind, rooms, settings, out, flip, spare, keyed)
        return out

    def stops(plan):
        return [p["code"] for p in plan.said if p["level"] == "stop"]

    def made(flip):
        if section.surface is None:
            return placed(flip)
        # A pad needs a slope round it as well as its wall, and how wide depends on how the face curves there: the
        # least first, for the largest joint.
        first, spares = None, [FACE.PAD_SPARE_MM + 0.05]
        while spares[-1] * 1.7 < 0.45 * section.thickness:
            spares.append(spares[-1] * 1.7)
        for keyed in (True,) if kind == "tab" else (True, False):
            for spare in spares:
                if kind != "tab" and keyed and spare != spares[-1] and spare < settings.wall + 2 * FACE.PAD_SPARE_MM:
                    continue                             # two pads side by side need more than that between the holes
                out = placed(flip, spare, keyed)
                _side_by_side(section, out, settings.wall)
                if out.joints and not stops(out):
                    if kind != "tab" and not keyed:
                        out.problems.append(problem("other", ONE_PIN, level="note"))
                    return out
                first = first or out
        narrow = "tab_narrow" if kind == "tab" else "pin_edge"
        if narrow in stops(first) or "pin_edge" in stops(first):
            # Too narrow even where no pad is needed: said with the wall as it is, not with the room for the pad.
            plain = placed(flip, 0.0, False)
            if not plain.joints and narrow in stops(plain):
                first = plain
            else:                                        # nobody placed these, so how to move one is no help
                first.joints = []
                first.problems = [problem(narrow, TOO_CURVED.format(
                    "a locking tab. Use a pin, or make" if kind == "tab" else f"a {WORD[kind]}. Make"))]
        return first

    first = made(False)
    if kind == "dowel" or "pin_deep" not in stops(first):        # a dowel has a hole in both
        return first
    other = made(True)
    return first if stops(other) else other


TOO_CURVED = "This cut curves too much to give a level place to {} the loop flatter."
ONE_PIN = ("There is room for one joint only on this curved cut. The shape of the cut shows which way round the parts go; on "
           "a nearly flat one, mark them.")


def _thin_wall(section, rooms, settings) -> str | None:
    """
    What to say where the cut goes through the wall of a hollow that takes neither a tab nor a pin, so that
    neither is refused with the advice to use the other. None anywhere else.
    """
    if not section.groups or len(section.groups[0][1]) < 2:
        return None
    area, own = section.groups[0]
    thick = 2 * float(CON.grid_for(section.grids, 0, own, area, sum(a for a, _ in section.groups))[1].max(initial=0.0))
    if thick > 4 * (CON.MIN_DIAMETER_MM / 2 + settings.clearance["pin"] + settings.wall):
        return None                                      # twice what the least pin takes: something else is in the way
    if any(j.ok for kind in ("pin", "tab") for j in _either_way(section, kind, rooms, settings).joints):
        return None
    return (f"The model is hollow where this cut goes, and its wall, about {thick:.1f} mm thick here, has no room for a "
            "tab or a pin. Choose No join and glue the parts, move the cut to where the wall is thicker, or cut the "
            "model before you hollow it.")


def _given(section, spot, name) -> dict:
    """A place in the flat view as a joint of the contract: u, v from the point the cut was drawn at."""
    start = section.flat(section.at[None])[0]
    return {"id": name, "u": float(spot["x"] - start[0]), "v": float(spot["y"] - start[1])}


def _auto_tabs(section, rooms, settings, out: Plan, flip: bool = False, spare: float = 0.0):
    """
    One tab on each separate outline of the cut: the largest first, where there is most room. `spare`: room
    round it beyond the wall, for the slope of its pad on a curved cut.
    """
    slot = -1 if flip else 1                             # the side the slots go into
    clearance, total = settings.clearance["tab"], sum(area for area, _ in section.groups)
    without, shallow = 0, None
    for k, (area, own) in enumerate(section.groups):
        if len(out.joints) >= CON.MAX_PINS:
            without += 1
            continue
        if any(k in _regions(section.groups, (j.x, j.y)) for j in out.joints):
            continue                                     # a tab goes through this piece already
        spot = TAB.place(own, CON.grid_for(section.grids, k, own, area, total), clearance=clearance,
                         wall=settings.wall + spare,
                         depth_room=lambda *where: rooms[slot].round_slot(*where, settings.wall) + spare,
                         technology=settings.technology)
        if spot is None or "shallow" in spot:
            shallow = spot or shallow
            without += 1
            continue
        item = dict(_given(section, spot, f"auto{len(out.joints) + 1}"), kind="tab",
                    angle_deg=float(np.degrees(spot["angle"])), width_mm=spot["width"], thick_mm=spot["thick"],
                    depth_mm=spot["depth"], clearance_mm=clearance, ridge=True, flip=flip)
        made = Joint(section, item, settings)
        made.settle(rooms)
        out.joints.append(made)
    if not out.joints:
        if shallow is None:
            out.problems.append(problem("tab_narrow", TAB_NARROW))
        else:
            out.problems.append(problem("pin_deep", "There is not enough material behind this cut for a locking tab: "
                                                    f"it needs {TAB.DEPTH_MM[0]:g} mm or more, and "
                                                    f"{max(shallow['shallow'], 0):.1f} mm is free. Move the cut to a "
                                                    "thicker place, or choose No join."))
    else:
        served = {k for j in out.joints for k in _regions(section.groups, (j.x, j.y))}
        _without(out, min(without, len(section.groups) - len(served)), "tab")


def _without(out, count, word):
    if count:
        many = count != 1
        out.problems.append(problem("other", f"{count} part{'s' if many else ''} of the cut face had no room for a "
                                             f"{word} and {'have' if many else 'has'} none: glue "
                                             f"{'them' if many else 'it'} there.", level="note"))


def _auto_round(section, kind, rooms, settings, out: Plan, flip: bool = False, spare: float = 0.0, keyed: bool = True):
    """Pins, dowels, snap pins or a ball, placed as cut_plane places them (connectors.plan). `spare`: see _auto_tabs."""
    if kind == "ball" and section.scope != "limb":
        out.problems.append(problem("ball_alone", ONE_LIMB.format(_a_ball("ball"))))
        return
    c, wall, tech = settings.clearance[kind], settings.wall + spare, settings.technology
    wide = 2 * c + CON.SNAP_PROUD_MM.get(tech, 0.3) if kind == "snap" else c
    name = {"snap": "snap pin", "ball": "ball joint"}.get(kind, kind)
    sides = (-1, 1) if kind == "dowel" else (-1,) if flip else (1,)
    tried = []
    if _over_each_other(section):
        return _round_shared(section, kind, rooms, settings, out, c, flip, name)

    def depth_room(point, radius):
        tried.append(True)                               # the face was wide enough to ask
        return min(rooms[side].within(point, radius) for side in sides)

    try:
        pins, without, notes = CON.plan(section.rings, clearance=wide, wall=wall, depth_room=depth_room,
                                        keyed=kind != "ball" and keyed, technology=tech, word=name, grids=section.grids)
    except CON.ConnectorError as why:
        out.problems.append(problem("pin_deep" if tried else "pin_edge", str(why)))
        return
    for k, p in enumerate(pins):
        made = Joint(section, dict(_given(section, p, f"auto{k + 1}"), kind=kind, diameter_mm=p["d"],
                                   depth_mm=p["depth"], clearance_mm=c, flip=flip), settings)
        made.settle(rooms)
        out.joints.append(made)
    # What each joint says about itself (a thin pin) is not said again for the cut.
    out.problems += [problem("other", note, level="note") for note in notes if "under 3 mm" not in note]
    _without(out, without, name)


def _over_each_other(section) -> bool:
    """Whether two pieces of the model share some of this cut face: clothes over a body, an arm into a torso."""
    total = sum(area for area, _ in section.groups)
    for k, (area, own) in enumerate(section.groups):
        lo, hi = own[0].min(axis=0), own[0].max(axis=0)
        for other, (_, rings) in enumerate(section.groups):
            if other == k or np.any(rings[0].max(axis=0) < lo) or np.any(rings[0].min(axis=0) > hi):
                continue
            if CON._inside(CON.grid_for(section.grids, k, own, area, total)[0], *CON._edges(rings)).any():
                return True
    return False


def _round_shared(section, kind, rooms, settings, out: Plan, clearance: float, flip: bool,
                  name: str):
    """
    Round joints where pieces of the model overlap: the smallest outline first, as a pin in it goes through
    every piece round it, and each where it is farthest from the edges of them all.
    """
    total = sum(area for area, _ in section.groups)
    edges, served, refused = CON._edges(section.rings), set(), None
    for k in reversed(range(len(section.groups))):
        area, own = section.groups[k]
        points = CON.grid_for(section.grids, k, own, area, total)[0]
        if k in served or not len(points) or len(out.joints) >= CON.MAX_PINS:
            continue
        x, y = points[int(np.argmax(CON._segment_distance(points, *edges)))]
        made = Joint(section, dict(_given(section, {"x": x, "y": y}, f"auto{len(out.joints) + 1}"), kind=kind,
                                   clearance_mm=clearance, flip=flip), settings)
        made.settle(rooms)
        if made.ok:
            out.joints.append(made)
            served |= set(_regions(section.groups, (x, y)))
        else:
            refused = refused or made
    if not out.joints:
        if refused is None:
            out.problems.append(problem("pin_edge", CON.too_narrow(settings.wall, name)))
        else:
            out.joints.append(refused)                   # it says why
        return
    if kind != "ball" and len(out.joints) == 1:
        out.problems.append(problem("other", CON.NO_KEY, level="note"))
    _without(out, len(section.groups) - len(served), name)


def _overlaps(out: Plan, wall: float):
    """Joints nearer each other than the wall: the holes would run into one another."""
    outlines = [j.outline() for j in out.joints]
    touching = set()
    for i in range(len(outlines)):
        for k in range(i + 1, len(outlines)):
            a, b = outlines[i], outlines[k]
            if CON._inside(a[:1], *CON._edges([b]))[0] or _between(a, [b]) < wall - 1e-6:
                touching |= {i, k}
    for i in sorted(touching):
        j = out.joints[i]
        j.stop("joint_overlap", f"This {j.word} is too close to another joint. Move them apart, or make one smaller.")


def closed_solid(points, faces, **kw):
    """
    A manifold3d solid, or None where these faces are not one: manifold3d 3.5 says so in its status,
    and 4.0 raises an error of its own ("Not manifold"), which is no sentence for anybody.
    """
    import manifold3d

    try:
        m = manifold3d.Manifold(manifold3d.Mesh64(np.array(points, np.float64, order="C"),
                                                  np.array(faces, np.uint64, order="C"), **kw))
        return m if m.status() == manifold3d.Error.NoError else None
    except Exception:                                    # noqa: BLE001 - its error type only exists in 4.0
        return None


def holes_meet(one: Plan, two: Plan, wall: float) -> list:
    """The joints of two cuts whose holes come within `wall` of each other inside the model: [(joint, joint)]."""
    def solid(joint, side):
        s = joint.section
        points, faces = joint.solid(hole=side)
        return points.min(axis=0) * s.unit, points.max(axis=0) * s.unit, closed_solid(points * s.unit, faces)

    def near(one_, two_):
        # Where one is not a clean solid only the boxes are known, and they touch: too near, to be safe.
        return one_ is None or two_ is None or float(one_.min_gap(two_, wall)) < wall - 1e-6

    def every(p):
        return [(j, *solid(j, side)) for j in p.joints if j.ok for side in j.sides()]

    if not one.joints or not two.joints:
        return []
    out = []
    second = every(two)
    for a, lo, hi, m in every(one):
        for b, lo2, hi2, m2 in second:
            if np.all(lo - wall < hi2) and np.all(lo2 - wall < hi) and near(m, m2):
                out.append((a, b))
    return out


def through_pads(plan: Plan, other: dict, wall: float) -> list:
    """
    The joints of a cut whose holes come within `wall` of the pads of another, curved cut (its row: "section" and
    "plan"). What lies behind a joint was measured to that cut's face before its own joints stood on it.
    """
    section, pads = other["section"], other["plan"].pads
    if not pads:
        return []
    slope = np.cos(np.radians(max(section.surface.steepest_deg, FACE.PAD_STEEP_DEG)))
    out = []
    for j in plan.joints:
        if not j.ok or j.kind == POSE.KIND:
            continue
        for side in j.sides():
            points = j.solid(hole=side)[0]
            flat = section.flat(points)
            near = np.any([FACE.outside(pad.outline, flat) < pad.wall + pad.slope for pad in pads], axis=0)
            off = section.height(points) - FACE.padded(section.surface, pads, flat)
            smooth = section.offset(points)
            # Past a face that slopes, straight up is further than square to it.
            if (near & ((np.abs(off) * slope < wall / 2) | (np.sign(off) != np.sign(smooth)))).any():
                out.append(j)
                break
    return out


def way_out(sep, k: int, reach: float) -> bool:
    """
    Whether the part over curved cut `k` can be pulled straight off along the cut's direction until the two faces
    and the longest peg (`reach`, mm) are clear of each other: what the rest of the model has in the way. Only the
    two parts that meet there: another cut takes its own part out of the way first.
    """
    s, cut = sep.sections[k], sep.cuts[k]
    rim = np.concatenate([s.surface.lift(r) for r in s.rings])
    travel = float(np.ptp(rim)) + reach + 1.0
    far = ~sep.near
    cell_of, piece_of = sep.run_cell[sep.run], sep.piece_cell
    meshes, masks = [], []                               # both parts' corners, seen along the cut, and whose faces are whose
    for points, faces, cell, rows in ((sep.model.V, sep.model.F, cell_of, far),
                                      (sep.V, sep.F, piece_of, np.ones(len(sep.F), dtype=bool))):
        meshes.append((np.column_stack([s.flat(points), s.height(points)]), faces))
        mine = []
        for which in (1, 0):
            nodes = [int(sep.node_cell[cut["first"] + 2 * g + which]) for g in range(len(cut["groups"]))]
            mine.append(rows & np.isin(cell, nodes))
        masks.append(mine)
    boxes = []
    for i in (0, 1):
        ends = []
        for (p, faces), mine in zip(meshes, masks):
            on = np.zeros(len(p), dtype=bool)
            on[faces[mine[i]]] = True
            if on.any():
                ends += [p[on].min(axis=0), p[on].max(axis=0)]
        boxes.append((np.min(ends, axis=0), np.max(ends, axis=0)))
    # Only where one can come to be over the other: on a big model that is a band round the cut.
    lift = np.array([0.0, 0.0, travel])
    low, high = np.maximum(boxes[0][0], boxes[1][0] - lift), np.minimum(boxes[0][1], boxes[1][1])
    if (low > high).any():
        return True
    parts = []
    for i, most in ((0, high), (1, high + lift)):
        found = []
        for (p, faces), mine in zip(meshes, masks):
            side = np.zeros(len(p), dtype=np.uint8)
            for axis in range(3):
                side |= ((p[:, axis] < low[axis]) * (1 << 2 * axis)).astype(np.uint8)
                side |= ((p[:, axis] > most[axis]) * (2 << 2 * axis)).astype(np.uint8)
            found.append(p[faces[mine[i] & ((side[faces[:, 0]] & side[faces[:, 1]] & side[faces[:, 2]]) == 0)]])
        parts.append(np.concatenate(found))
    return LOOP.in_the_way(*parts, travel) <= LOOP.NARROW_MM


# ------------------------------------------------------------------ 3. all the cuts at once
class Separated:
    """
    The model cut by every plane at once, at the faces they cross only. `sections` in
    canonical order, none crossing another.

    `V`, `F`: the corners and faces there, numbered on their own (`used`: which corners of the
    model the first ones are); `source`: the face of the model each came from; `uv`. `cuts`:
    for each section its loops on either side and the nodes of its separate outlines. `cell`:
    the part each node, piece and untouched run of faces belongs to. `groups`: the part of the
    model each face is in now (0, 1, ...); None: all of it is one.

    Shells that touched or overlapped, with no cut between them, are one part, and so is what
    came loose of the same part of the model (_join_shells). `fragment` is the closed surface
    each is of, before that.
    """

    def __init__(self, model: Model, sections, uv=None, groups=None):
        from scipy import sparse
        from scipy.sparse.csgraph import connected_components

        self.model, self.sections = model, sections
        F, N = model.F, len(model.F)
        self.groups = np.zeros(N, dtype=np.int64) if groups is None else np.asarray(groups)
        crossed = np.zeros(N, dtype=bool)
        on_cut = np.full(len(model.V), -1, dtype=np.int32)
        near = np.zeros(N, dtype=bool)
        for k, s in enumerate(sections):
            crossed[s.crossed] = True
            near[s.rows] = True
            on_cut[s.corners] = k
        # What stays joined among the faces no cut crosses. The cut's own outline joins nothing.
        a, b, lo, hi = model.pairs()
        keep = ~(crossed[a] | crossed[b]) & ~((on_cut[lo] >= 0) & (on_cut[lo] == on_cut[hi]))
        graph = sparse.coo_matrix((np.ones(int(keep.sum()), dtype=np.int8), (a[keep], b[keep])), shape=(N, N))
        runs, self.run = connected_components(graph, directed=False)
        # The neighbours of the faces that are cut come along uncut: they tie the pieces to their runs.
        edge = crossed[a] != crossed[b]
        near[np.where(crossed[a[edge]], b[edge], a[edge])] = True
        self.near = near
        self.rows = np.flatnonzero(near)

        used, local = np.unique(F[self.rows], return_inverse=True)
        V, f, source = model.V[used], local.reshape(-1, 3), self.rows
        uv = None if uv is None else np.asarray(uv)[self.rows]
        mine = on_cut[used]                              # the cut each corner lies on, or -1
        node = np.full(len(V), -1, dtype=np.int64)       # the outline (and side) each corner is on
        nodes, self.cuts = 0, []
        for k, s in enumerate(sections):
            d = s.distances(V)
            only = np.zeros(N, dtype=bool)
            only[s.crossed] = True
            raised = np.zeros(N, dtype=bool)
            raised[s.raised] = True
            before = len(V)
            V, f, side, rows, uv, _ = CUT._split(V, f, s.n, d, np.sign(d).astype(np.int8), uv, only[source],
                                                   raised[source])
            source = source[rows]
            mine = np.concatenate([mine, np.full(len(V) - before, k, dtype=mine.dtype)])
            node = np.concatenate([node, np.full(len(V) - before, -1, dtype=np.int64)])
            on = mine == k
            touching = on[f].any(axis=1)
            lower = CUT._loops(f[touching & (side < 0)], on)
            # The upper part gets corners of its own along the cut, so the two share none.
            ids = np.flatnonzero(on)
            new_id = np.arange(len(V))
            new_id[ids] = len(V) + np.arange(len(ids))
            up = touching & (side > 0)
            f[up] = new_id[f[up]]
            V = np.vstack([V, V[ids]])
            mine = np.concatenate([mine, np.full(len(ids), -1, dtype=mine.dtype)])
            mine[ids] = -1
            on_up = np.zeros(len(V), dtype=bool)
            on_up[new_id[ids]] = True
            upper = CUT._loops(f[up], on_up)
            rings = [s.flat(V[np.asarray(lp[::-1])]) for lp in lower]
            groups = CON.outline_groups(rings)
            where = {id(r): i for i, r in enumerate(rings)}
            node = np.concatenate([node, np.full(len(ids), -1, dtype=np.int64)])
            for g, (_, own) in enumerate(groups):
                for ring in own:
                    loop = np.asarray(lower[where[id(ring)]])
                    node[loop] = nodes + 2 * g
                    node[new_id[loop]] = nodes + 2 * g + 1
            # `twin`: which corner above is which below, so both faces can get the same triangles.
            self.cuts.append({"lower": lower, "upper": upper, "groups": groups, "first": nodes, "rings": rings,
                              "twin": new_id})
            nodes += 2 * len(groups)
        self.V, self.F, self.source, self.uv, self.used, self.node = V, f, source, uv, used, node

        # Joined: pieces sharing an edge, pieces of a face no cut crosses with the rest of its run,
        # and everything round one outline (the face that will close it).
        P = len(f)
        e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
        key = e.min(axis=1) * len(V) + e.max(axis=1)
        order = np.argsort(key, kind="stable")
        same = np.flatnonzero(key[order][1:] == key[order][:-1])
        links = [(order[same] % P, order[same + 1] % P)]
        whole = np.flatnonzero(~crossed[source])
        links.append((whole, P + self.run[source[whole]]))
        corner = node[f]
        rows, cols = np.nonzero(corner >= 0)
        links.append((rows, P + runs + corner[rows, cols]))
        i, j = (np.concatenate(x) for x in zip(*links))
        total = P + runs + nodes
        graph = sparse.coo_matrix((np.ones(len(i), dtype=np.int8), (i, j)), shape=(total, total))
        count, cell = connected_components(graph, directed=False)
        self.piece_fragment, self.run_fragment, self.node_fragment = cell[:P], cell[P:P + runs], cell[P + runs:]
        # What each cut holds together by the model's own surface, whatever touches what.
        self.joined_by_skin = {k for k, cut in enumerate(self.cuts) for g in range(len(cut["groups"]))
                               if self.node_fragment[cut["first"] + 2 * g] == self.node_fragment[cut["first"] + 2 * g + 1]}
        self.lumps = None
        joined = self._join_shells(count)
        cell = joined[cell]
        self.piece_cell, self.run_cell, self.node_cell = cell[:P], cell[P:P + runs], cell[P + runs:]
        # Which cells a cut touches, numbered as they are met (lower before upper, cut by cut).
        seen = {}
        for c in self.node_cell.tolist():
            seen.setdefault(c, len(seen))
        self.cells = seen
        self._find_lumps(joined)

    # ---------------------------------------------------------------- shells that go together
    def _join_shells(self, count) -> np.ndarray:
        """The cell of each fragment: those that touched before, and no cut divides, are one."""
        same = np.arange(count)
        shells, shell = self.model.shells()
        # The group of each fragment, and which groups a cut goes through.
        group = np.full(count, -1, dtype=np.int64)
        _, first = np.unique(self.run, return_index=True)
        crossed = np.zeros(len(self.run), dtype=bool)
        for s in self.sections:
            crossed[s.crossed] = True
        real = ~crossed[first]                           # a face that is cut is a run of its own, and all in pieces
        group[self.run_fragment[real]] = self.groups[first[real]]
        group[self.piece_fragment] = self.groups[self.source]
        self._group = group
        hit = np.unique(group[self.node_fragment])
        if shells < 2:
            return same
        of_shell = np.full(shells, -1, dtype=np.int64)
        of_shell[shell] = self.groups
        links = []
        for g in hit.tolist():
            mine = np.flatnonzero(of_shell == g)
            if len(mine) > 1:
                links += self._touching(mine, shell)
        cell = _merged(same, links)
        more = [pair for g in hit.tolist() if (of_shell == g).sum() > 1 for pair in self._resting(g, cell)]
        return _merged(cell, more) if more else cell

    def _touching(self, shells, shell) -> list:
        """Fragments to join among these shells: pairs of arrays of fragment numbers."""
        pairs, points = self.model.contacts(shells)
        tol = DS.TOUCH * self.model.size
        cuts = []
        for s in self.sections:
            mine = np.zeros(len(self.model.F), dtype=bool)
            mine[s.crossed] = True
            cuts.append((mine[pairs].any(axis=1), s.distances(points)))
        near = np.any([mine for mine, _ in cuts], axis=0)
        more, where = DS.stretches(pairs[near], points[near], [(mine[near], d[near]) for mine, d in cuts])
        pairs, points = np.vstack([pairs, more]), np.vstack([points, where])
        one, two = self._fragment_at(pairs[:, 0], points, tol), self._fragment_at(pairs[:, 1], points, tol)
        sure = (one >= 0) & (two >= 0)
        # A shell inside a limb that crosses the cut face and not the skin round it needs no word here: the
        # section has refused it as two pieces that overlap (so has it a cut face wholly inside another
        # shell), or cut it too as the wall of a hollow.
        return [(one[sure], two[sure])]

    def _fragment_at(self, faces, points, tol) -> np.ndarray:
        """The fragment each point is on, `faces` the face of the model it is on; -1 right at a cut."""
        out = self.run_fragment[self.run[faces]].astype(np.int64)
        cut_by = np.zeros(len(self.model.F), dtype=bool)
        for s in self.sections:
            cut_by[s.crossed] = True
        ask = np.flatnonzero(cut_by[faces])
        if not len(ask):
            return out
        # Each piece of a face is on one side of every cut through it, and so is the point.
        pieces = np.flatnonzero(cut_by[self.source])
        middle = self.V[self.F[pieces]].mean(axis=1)
        side_of, side_at = np.zeros((len(self.sections), len(pieces)), np.int8), np.zeros((len(self.sections), len(ask)), np.int8)
        for k, s in enumerate(self.sections):
            mine = np.zeros(len(self.model.F), dtype=bool)
            mine[s.crossed] = True
            side_of[k] = np.where(mine[self.source[pieces]], np.sign(s.distances(middle)), 0)
            d = s.distances(points[ask])
            side_at[k] = np.where(mine[faces[ask]], np.where(np.abs(d) <= 4 * tol, 2, np.sign(d)), 0)
        known = {}
        for i, p in enumerate(pieces.tolist()):
            known[(int(self.source[p]), side_of[:, i].tobytes())] = int(self.piece_fragment[p])
        out[ask] = [known.get((int(f), side_at[:, i].tobytes()), -1) for i, f in enumerate(faces[ask].tolist())]
        return out

    def _resting(self, g, cell) -> list:
        """
        What is left loose of one part of the model though it touches nothing (an eye set in with a gap,
        the inner wall of a hollow): each goes with the nearest of what the cuts touch. The cuts' own
        sides are never joined by it: only runs that no cut links either.
        """
        from scipy.spatial import cKDTree

        total = len(cell)
        # Linked already, through contacts or across cuts.
        sides = self.node_fragment.reshape(-1, 2)
        run = _merged(cell, [(sides[:, 0], sides[:, 1])])
        mine = np.unique(run[np.flatnonzero(self._group == g)])
        if len(mine) < 2:
            return []
        keep = np.isin(self.groups[self.source], [g])
        far = np.flatnonzero(~self.near & (self.groups == g))
        of_far, of_keep = self.run_fragment[self.run[far]], self.piece_fragment[keep]
        # Every corner, once for each fragment it is on, and points over the faces that are large.
        points = [_corners(self.model.V, self.model.F[far], of_far), _corners(self.V, self.F[keep], of_keep)]
        apart = float(np.ptp(np.concatenate([p for p, _ in points]), axis=0).max()) / 150
        large = self.model.longest()[far] > apart
        tri = np.concatenate([self.model.V[self.model.F[far[large]]], self.V[self.F[keep]]])
        p, at = DS.samples(tri, apart)
        points.append((p, np.concatenate([of_far[large], of_keep])[at]))
        p, of = (np.concatenate(x) for x in zip(*points))
        runs_of = run[of]
        order = np.argsort(runs_of, kind="stable")
        starts = np.searchsorted(runs_of[order], np.arange(total + 1))
        held = np.zeros(total, dtype=bool)
        held[run[self.node_fragment]] = True
        start = mine[held[mine]][0]
        links, inside = [], runs_of == start
        waiting = [r for r in mine.tolist() if r != start]
        # The runs with cuts first, each to the nearest already in, then the loose ones to any of those.
        for several in ([r for r in waiting if held[r]], [r for r in waiting if not held[r]]):
            tree = None
            todo = {r: (np.inf, None, None) for r in several}
            while todo:
                if tree is None:
                    rows = np.flatnonzero(inside)
                    tree = cKDTree(p[rows], compact_nodes=False, balanced_tree=False)
                for r in todo:
                    q = order[starts[r]:starts[r + 1]]
                    q = q[:: max(1, len(q) // 4000)]
                    d, i = tree.query(p[q])
                    b = int(np.argmin(d))
                    if d[b] < todo[r][0]:
                        todo[r] = (float(d[b]), int(q[b]), int(rows[i[b]]))
                # A held run brings cut faces of its own, so the next may be nearer to it: one at a time.
                taken = [min(todo, key=lambda r: (todo[r][0], r))] if held[several[0]] else list(todo)
                for r in taken:
                    _, a, b = todo.pop(r)
                    links.append((np.array([of[a]]), np.array([self._beside(p[a], p[b], of[b])])))
                    if held[r]:
                        inside |= runs_of == r
                        tree = None
        return links

    def _beside(self, point, near, fragment) -> int:
        """
        The fragment a loose point belongs to, `near` the nearest place on `fragment`. Inside a limb the
        nearest skin can be past a cut face: then it is the side of that face the point is on.
        """
        best = (1.0, int(fragment))
        for s, cut in zip(self.sections, self.cuts):
            a, b = float(s.offset(point[None])[0]), float(s.offset(near[None])[0])
            if (a > 0) == (b > 0) or a == b:
                continue
            t = a / (a - b)
            g = _region(cut["groups"], s.flat((point + t * (near - point))[None])[0])
            if g is not None and t < best[0]:
                best = (t, int(self.node_fragment[cut["first"] + 2 * g + (a > 0)]))
        return best[1]

    def _find_lumps(self, joined):
        """
        `lumps`: for each cell, its fragments in lists whose boxes touch, as the parts of a model are told
        apart (MeshService._parts). One of shells that only a cut-off part linked is two once it is gone.
        """
        self.lumps = [None] * len(self.cells)
        members = {}
        for f, c in enumerate(joined.tolist()):
            if c in self.cells:
                members.setdefault(c, []).append(f)
        if all(len(m) == 1 for m in members.values()):
            self.lumps = [[members[c]] for c in self.cells]
            return
        count = len(joined)
        far = np.flatnonzero(~self.near)
        lows, highs = boxes_of(self.model.V, self.model.F[far], self.run_fragment[self.run[far]], count)
        lo2, hi2 = boxes_of(self.V, self.F, self.piece_fragment, count)
        lows, highs = np.minimum(lows, lo2), np.maximum(highs, hi2)
        for c, i in self.cells.items():
            own = np.array([f for f in members[c] if np.isfinite(lows[f, 0])])
            self.lumps[i] = [own[g].tolist() for g in DS.box_groups(lows[own], highs[own])]

    def edges(self):
        """Every separate outline as (cut, cell below, cell above, its area in mm2)."""
        out = []
        for k, cut in enumerate(self.cuts):
            for g, (area, _) in enumerate(cut["groups"]):
                low, up = self.node_cell[cut["first"] + 2 * g], self.node_cell[cut["first"] + 2 * g + 1]
                out.append((k, self.cells[int(low)], self.cells[int(up)], area))
        return out

    def still_joined(self) -> list:
        """The cuts that free nothing, even with all the others made."""
        return sorted({k for k, low, up, _ in self.edges() if low == up})

    def overlapping(self) -> list:
        """Those of `still_joined` that only a shell touching both sides holds together, not the model's own skin."""
        return [k for k in self.still_joined() if k not in self.joined_by_skin]

    def volumes(self) -> tuple:
        """
        The volume below and above a single cut, in cubic model units: each side's faces as
        tetrahedra from a point on the plane, so the flat face that closes it adds nothing.
        Raises cut.StillJoined where the cut frees nothing.
        """
        if self.still_joined():
            raise CUT.StillJoined("This part is still joined somewhere else.")
        at = self.sections[0].at
        far = np.flatnonzero(~self.near)
        out = {}
        for faces, points, cell in ((self.model.F[far], self.model.V, self.run_cell[self.run[far]]),
                                    (self.F, self.V, self.piece_cell)):
            for which in (0, 1):
                t = points[faces[cell == self.node_cell[which]]] - at
                out[which] = out.get(which, 0.0) + float(np.einsum("ij,ij->", t[:, 0],
                                                                    np.cross(t[:, 1], t[:, 2]))) / 6.0
        if self.sections[0].surface is not None:         # a curved face is not all in one plane with the point
            t = self.sections[0].cap - at
            under = float(np.einsum("ij,ij->", t[:, 0], np.cross(t[:, 1], t[:, 2]))) / 6.0
            out = {0: out[0] + under, 1: out[1] - under}
        return out[0], out[1]

    def count(self) -> int:
        """How many parts the model is in afterwards."""
        hit = np.unique(self._group[self.node_fragment])
        return int(self.groups.max()) + 1 - len(hit) + sum(len(lumps) for lumps in self.lumps)


def _corners(points, faces, label):
    """The corners of these faces, each once for every label it has a face of: (points, labels)."""
    own = np.full(len(points), -1, dtype=np.int64)
    own[faces] = label[:, None]
    used = np.flatnonzero(own >= 0)
    more, which = np.nonzero(own[faces] != label[:, None])           # a corner two labels meet at
    return points[np.concatenate([used, faces[more, which]])], np.concatenate([own[used], label[more]])


def _merged(label, links) -> np.ndarray:
    """`label` (one per thing, numbers below their count) with the labels of linked things made one."""
    from scipy import sparse
    from scipy.sparse.csgraph import connected_components

    n = len(label)
    if not links:
        return label
    i = np.concatenate([np.arange(n)] + [a for a, _ in links])
    j = np.concatenate([n + label] + [b for _, b in links])          # the labels are nodes of their own
    graph = sparse.coo_matrix((np.ones(len(i), np.int8), (i, j)), shape=(2 * n, 2 * n))
    _, out = np.unique(connected_components(graph, directed=False)[1][:n], return_inverse=True)
    return out


# ------------------------------------------------------------------ 4. moving the parts apart
def _linked(count, edges) -> list:
    """The cells in runs joined through cuts: a list of sets, by lowest cell."""
    parent = list(range(count))

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for _, low, up, *_ in edges:
        a, b = root(low), root(up)
        parent[max(a, b)] = min(a, b)
    out = {}
    for i in range(count):
        out.setdefault(root(i), set()).add(i)
    return [out[k] for k in sorted(out)]


def _walk(cells, edges, normals, gaps, start):
    """Each cell's move from `start`, taking every cut as it is met; None where two ways round disagree."""
    moves, queue, agree = {start: np.zeros(3)}, [start], True
    while queue:
        at = queue.pop(0)
        for k, low, up, *_ in edges:
            for here, there, sign in ((low, up, 1.0), (up, low, -1.0)):
                if here != at or low == up:
                    continue
                move = moves[at] + sign * gaps[k] * normals[k]
                if there not in moves:
                    moves[there] = move
                    queue.append(there)
                elif np.linalg.norm(moves[there] - move) > 1e-9 * (1.0 + np.linalg.norm(move)):
                    agree = False
    return moves, agree


def boxes_of(points, faces, label, count):
    """The box of the faces of each label: (lows, highs), (count, 3) each."""
    order = np.argsort(label, kind="stable")
    t = points[faces[order]]
    starts = np.searchsorted(label[order], np.arange(count + 1))
    lows, highs = np.full((count, 3), np.inf), np.full((count, 3), -np.inf)
    some = np.flatnonzero(np.diff(starts) > 0)
    if len(some):
        lows[some] = np.minimum.reduceat(t.min(axis=1), starts[some], axis=0)
        highs[some] = np.maximum.reduceat(t.max(axis=1), starts[some], axis=0)
    return lows, highs


def arrange(count, edges, normals, gaps, sizes=None, jointed=(), names=None):
    """
    How far each cell moves, (count, 3), so that the two sides of every cut stand `gaps` apart
    along its direction. One cell of each run stays: the largest (`sizes`) of those that are on
    no cut's upper side. `jointed`: the cuts with joints. Raises HeldPart where a part is cut at
    both ends and cannot come out.
    """
    from scipy.optimize import nnls

    sizes = np.ones(count) if sizes is None else np.asarray(sizes, dtype=np.float64)
    names = names or [f"Cut {k + 1}" for k in range(len(normals))]
    out = np.zeros((count, 3))
    for cells in _linked(count, edges):
        mine = [e for e in edges if e[1] in cells and e[1] != e[2]]
        if not mine:
            continue
        moved = {e[2] for e in mine}
        still = sorted(cells - moved) or sorted(cells)
        start = max(still, key=lambda c: (sizes[c], -c))
        moves, agree = _walk(cells, mine, normals, gaps, start)
        if not agree:
            # A part held at both ends (an arm from the shoulder to the hip it rests on): the
            # smallest moves that clear every cut, found as a least-distance problem.
            ring = [e for e in mine if _in_ring(e, mine, cells)]
            cuts = sorted({e[0] for e in ring})
            said = " and ".join(names[k] for k in cuts[:3])
            fixed = [k for k in cuts if k in jointed]
            if any(np.linalg.norm(np.cross(normals[i], normals[fixed[0]])) > 1e-6 for i in fixed[1:]):
                raise HeldPart(f"{said} hold the same part at both ends and face different ways, so it could not be "
                               "pushed onto joints at both. Choose No join for one of them.", cuts)
            order = {c: i for i, c in enumerate(sorted(cells))}
            G = np.zeros((len(mine), 3 * len(order)))
            h = np.zeros(len(mine))
            for r, (k, low, up, *_) in enumerate(mine):
                G[r, 3 * order[up]:3 * order[up] + 3] += normals[k]
                G[r, 3 * order[low]:3 * order[low] + 3] -= normals[k]
                h[r] = gaps[k]
            E = np.vstack([G.T, h[None]])
            f = np.zeros(len(E))
            f[-1] = 1.0
            weights, _ = nnls(E, f)
            rest = E @ weights - f
            found = -rest[:-1] / rest[-1] if abs(rest[-1]) > 1e-9 else None
            # Nearly parallel faces leave a way out only far beyond the model: no way a hand would find.
            if found is None or (G @ found < h * (1 - 1e-6)).any() or np.abs(found).max() > 20 * h.max():
                raise HeldPart(f"{said} leave a part held between two others, with no way to take it out. Turn one of "
                               "the cuts a little, so the part can slide free.", cuts)
            moves = {c: found[3 * i:3 * i + 3] - found[3 * order[start]:3 * order[start] + 3]
                     for c, i in order.items()}
        for c, move in moves.items():
            out[c] = move
    return out


def _in_ring(edge, edges, cells) -> bool:
    """Whether the two sides of a cut are still linked through the other cuts."""
    rest = [e for e in edges if e[0] != edge[0]]
    reach, grew = {edge[1]}, True
    while grew:
        grew = False
        for _, low, up, *_ in rest:
            if (low in reach) != (up in reach):
                reach |= {low, up}
                grew = True
    return edge[2] in reach


def _volume(points, faces, cell, count):
    """Each cell's volume (signed, from its faces), in the model's own units."""
    t = points[faces] - points.mean(axis=0)
    each = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])) / 6.0
    return np.bincount(cell, weights=each, minlength=count)


class _Clear:
    """
    Whether the parts stand clear of each other as they are moved: each is made a solid once.
    Only parts whose boxes overlap, and that move by different amounts, are looked at.
    """

    def __init__(self, points, faces, owner, unit):
        self.points, self.faces, self.owner, self.unit = points, faces, owner, unit
        self.owners = np.unique(owner).tolist()
        order = np.argsort(owner, kind="stable")
        bounds = np.searchsorted(owner[order], self.owners + [self.owners[-1] + 1])
        self.rows = {p: order[bounds[i]:bounds[i + 1]] for i, p in enumerate(self.owners)}
        self.boxes, self.solids, self.sure = {}, {}, True
        for p in self.owners:
            t = points[faces[self.rows[p]]]
            self.boxes[p] = t.min(axis=(0, 1)), t.max(axis=(0, 1))

    def _solid(self, p):
        if p not in self.solids:
            used, local = np.unique(self.faces[self.rows[p]], return_inverse=True)
            self.solids[p] = closed_solid(self.points[used] * self.unit, local.reshape(-1, 3))
        return self.solids[p]

    def clashes(self, moves):
        """Pairs of parts that overlap once moved by `moves` (one row per part)."""
        out = []
        for i, a in enumerate(self.owners):
            for b in self.owners[i + 1:]:
                if np.array_equal(moves[a], moves[b]):
                    continue
                if (self.boxes[a][0] + moves[a] >= self.boxes[b][1] + moves[b]).any() or \
                        (self.boxes[b][0] + moves[b] >= self.boxes[a][1] + moves[a]).any():
                    continue
                if len(self.faces) > COLLIDE_FACES or self._solid(a) is None or self._solid(b) is None:
                    self.sure = False
                    continue
                one, two = (self._solid(p).translate(tuple(moves[p] * self.unit)) for p in (a, b))
                if float((one ^ two).volume()) > COLLIDE_MM3:
                    out.append((a, b))
        return out


def _set_aside(clear: _Clear, moves, edges, cells, stay, normals):
    """
    Moves that clear every part, for where the gaps alone do not (a part whose own cut faces it into
    something, or a hand beside the hip): each part goes as asked, and one that then runs into another goes further
    along one straight line until its box is clear of every box already down, with everything
    joined beyond it. Boxes that do not overlap hold parts that do not, so the answer is sure, and
    a part is moved only as far as that takes. None where a part's solid cannot be looked at.

    `moves`: as asked, one row per owner; `stay`: the cells that stay where they are.
    """
    if not clear.sure:
        return None
    out = moves.copy()
    down = [p for p in clear.owners if p >= cells or p in stay]     # what does not move is there first
    order, beyond, seen = [], {}, set(stay)
    queue = list(stay)
    while queue:                                         # from what stays, outwards
        at = queue.pop(0)
        for _, low, up, *_ in edges:
            for here, there in ((low, up), (up, low)):
                if here == at and there not in seen:
                    seen.add(there)
                    beyond[there] = at
                    order.append(there)
                    queue.append(there)
    boxes = clear.boxes
    margin = 1.0 / clear.unit
    for p in order:
        others = [q for q in down if q != p]
        if any({p, q} <= set(pair) for pair in clear.clashes(out) for q in others):
            lo, hi = boxes[p][0] + out[p], boxes[p][1] + out[p]
            size = np.linalg.norm(out[p])
            ways = ([out[p] / size] if size > 0 else []) + [sign * n for n in normals for sign in (1.0, -1.0)] \
                + [sign * e for e in np.eye(3) for sign in (1.0, -1.0)]
            best = None
            for way in ways:
                far = _far_enough(lo, hi, way, [(boxes[q][0] + out[q] - margin, boxes[q][1] + out[q] + margin)
                                                for q in others])
                if far is not None and (best is None or far < best[0] * (1 - 1e-9)):
                    best = (far, way)
            push = best[0] * best[1]
            out[p] = out[p] + push
            for d in order:                              # what hangs on it keeps its place beside it
                at = d
                while at in beyond and at != p:
                    at = beyond[at]
                if at == p and d != p:
                    out[d] = out[d] + push
        down.append(p)
    return None if clear.clashes(out) else out


def _far_enough(lo, hi, way, boxes) -> float | None:
    """How far along `way` the box lo-hi goes until it overlaps none of `boxes`; None where it never does."""
    far = 0.0
    for _ in range(len(boxes) + 1):
        moved = False
        for a, b in boxes:
            if (lo + far * way < b).all() and (hi + far * way > a).all():
                with np.errstate(divide="ignore", invalid="ignore"):
                    out = np.where(way > 1e-9, (b - lo) / way, np.where(way < -1e-9, (a - hi) / way, np.inf))
                step = float(out.min())
                if not np.isfinite(step):
                    return None
                far, moved = max(step, far) * (1 + 1e-12) + 1e-9, True
        if not moved:
            return far
    return None


def _fills(sep: Separated, values, uv):
    """
    For each outline and side: the commonest of each value among the faces along it, by area,
    and one texture point from the largest of them, as a single cut takes them (cut.cut).
    """
    corner = sep.node[sep.F]
    of = np.where((corner[:, 0] == corner[:, 1]) | (corner[:, 0] == corner[:, 2]), corner[:, 0],
                  np.where(corner[:, 1] == corner[:, 2], corner[:, 1], -1))
    t = sep.V[sep.F]
    weight = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) / 2
    out = []
    for node in range(len(sep.node_cell)):
        along = np.flatnonzero(of == node)
        if not len(along):
            along = np.flatnonzero((corner == node).any(axis=1))
        fill = {name: CUT._commonest(v[sep.source[along]], weight[along]).astype(v.dtype).reshape(v.shape[1:])
                for name, v in values.items()}
        if uv is not None:
            fill["uv"] = sep.uv[along[np.argmax(weight[along])]].mean(axis=0)
        out.append(fill)
    return out


def _curved_faces(section, cut, pads, joints, holes, points, add) -> list:
    """
    Both faces of a curved cut, joints and all: the same triangles for either side outside the pads, and each
    pad closed round its own side's hole. `points`: every corner so far; `add(corners, node)` takes more.
    """
    first = len(points)
    ids = [np.asarray(loop[::-1], dtype=np.int64) for loop in cut["lower"]]
    rings = [section.flat(points[i]) for i in ids]
    area = sum(CON._area(r) for r in rings)
    if area <= 0:
        raise CUT.OpenAtCut("The model's surface faces inwards where the cut goes, so the cut face cannot be closed the "
                            "right way round. Run Repair first, then cut again.")
    places, faces, edges = FACE.graded(rings, pads, FACE.spacing_for(section.surface.size, area, FACE.FACE_MOST),
                                       2 * FACE.FACE_MOST + 2 * sum(len(r) for r in rings),
                                       lambda p: FACE.padded(section.surface, pads, p))
    outline = sum(len(r) for r in rings)
    inner = places[outline:]
    high = FACE.padded(section.surface, pads, inner)
    at, groups = 0, np.zeros(len(inner), dtype=np.int64)
    if len(cut["groups"]) > 1:
        groups = np.array([_region(cut["groups"], p) or 0 for p in inner])
    for pad, count in zip(pads, edges):                  # level to the last bit, so the joint is closed flat
        high[at:at + count] = pad.lift
        at += count
    corners = (inner[:, :1] * section.u + inner[:, 1:] * section.v + high[:, None] * section.n) / section.unit \
        + section.h0 * section.n
    out = []
    for which in (-1, 1):
        start = first + (len(inner) if which > 0 else 0)
        add(corners, cut["first"] + 2 * groups + (which > 0))
        mine = np.concatenate([i if which < 0 else cut["twin"][i] for i in ids] + [np.arange(len(inner)) + start])
        out.append(mine[faces] if which < 0 else mine[faces][:, ::-1])
    every = np.vstack([points, corners, corners])
    for which in (-1, 1):
        start = first + (len(inner) if which > 0 else 0)
        for pad, j, hole, count in zip(pads, joints, holes[which], edges):
            # `graded` runs a pad's edge clockwise, as a hole; _cap wants it as the faces round it run it.
            ring = np.arange(start, start + count)
            out.append(CUT._cap(every, [ring if which < 0 else ring[::-1]], section.n * -which, [hole]))
            start += count
    return out


LUMP = " lump"                     # carried among a face's values while the balls are made; no value has a space first


def _lumps_again(faces, owner, lump, several):
    """
    Each face's lump after the balls are made: a limb's rounded end is cut from the other part's
    material and comes with that part's number, so each closed surface takes the one most of it has.
    """
    from scipy import sparse
    from scipy.sparse.csgraph import connected_components

    out = np.zeros(len(faces), dtype=np.int64)
    for c in several:
        rows = np.flatnonzero(owner == c)
        _, f = np.unique(faces[rows], return_inverse=True)
        f = f.reshape(-1, 3)
        i, j = np.concatenate([f[:, 0], f[:, 1]]), np.concatenate([f[:, 1], f[:, 2]])
        n = int(f.max()) + 1
        of = connected_components(sparse.coo_matrix((np.ones(len(i), np.int8), (i, j)), shape=(n, n)),
                                  directed=False)[1][f[:, 0]]
        for s in np.unique(of).tolist():
            out[rows[of == s]] = np.bincount(lump[rows[of == s]]).argmax()
    return out


def assemble(sep: Separated, plans, gap: float, *, values=None, uv=None, known=None, labels=None,
             names=None, rooms=None, apart: bool = True, shape: bool = True) -> dict:
    """
    The parts, closed, with their joints. `plans`: one Plan per section of `sep`; `gap`: how far
    apart the two sides of a cut stand (mm; more where a peg needs it). `values`: {name: one row
    per face}; `uv`: (faces, 3, 2). `known`: the
    numbers earlier cuts gave their parts (MeshService's part_of). `labels`: as cut._labels takes,
    with "texts", one per cut but the posable balls', in the cuts' order; `rooms`: what lies behind each cut (rooms_behind). `apart`: move the
    parts (False: leave them where they are, for measuring). `shape`: make the posable balls (False:
    leave their cuts flat).

    Returns {"vertices", "faces", "corner_uv", "face_values", "source" (-1 for a new face), "part"
    (its number, one per face), "parts" (their numbers; the dowels' are in "dowels"), "gaps_mm" and
    "labels" (one per cut), "notes"}; and for the posable balls "posable" ({cut: see posable.shaped}),
    "in_place" (the corners before the parts were moved) and "edges" (Separated.edges).
    """
    model, unit = sep.model, sep.sections[0].unit
    values = {k: np.asarray(v) for k, v in (values or {}).items() if v is not None}
    groups = sep.groups
    known = np.zeros(len(model.F), dtype=np.int64) if known is None else np.asarray(known)
    points, nodes = [sep.V], [sep.node]
    count = len(sep.V)
    new_faces, notes, marked, pins, letters = [], [], [], [], 0

    def add(corners, node):
        nonlocal count
        points.append(corners)
        nodes.append(np.broadcast_to(np.asarray(node, dtype=np.int64), (len(corners),)))
        count += len(corners)

    balls = {k: p.joints[0] for k, p in enumerate(plans) if p.kind() == POSE.KIND}
    for k, (s, cut, joints) in enumerate(zip(sep.sections, sep.cuts, plans)):
        holes, islands = {-1: [], 1: []}, {-1: [], 1: []}
        if labels and k in balls:                        # both its faces are reshaped: no flat place is left
            marked.append({"text": "", "labels": [],
                           "notes": ["No label: both faces of a posable ball's cut are rounded."]})
        elif labels and s.surface is not None:
            marked.append({"text": "", "labels": [],
                           "notes": ["No label: the faces of this cut are curved. Write one on by hand."]})
        for j in joints.joints if k not in balls else ():
            through = _regions(cut["groups"], (j.x, j.y))
            g = through[0]
            for which in (-1, 1):
                # One peg; but a hole in every piece it goes through, or the inner one would fill it.
                peg = j.kind != "dowel" and (which > 0) == j.flip
                # Each a hair wider than the last: two walls in one place are one wall to a program that
                # welds an STL's corners, and the part is no longer closed there.
                for i, at in enumerate(through[:1] if peg else through):
                    corners, faces, ring = j.built(which, count, i * HOLES_APART_MM)
                    add(corners, cut["first"] + 2 * at + (which > 0))
                    holes[which].append(ring)
                    new_faces.append(faces)
            if j.kind == "dowel":
                pins.append((j, cut["first"] + 2 * g))
        if labels and k not in balls and s.surface is None:
            from types import SimpleNamespace

            clear = [(j.x, j.y, float(np.linalg.norm(j.outline() - (j.x, j.y), axis=1).max())) for j in joints.joints]
            view = SimpleNamespace(loops=cut["lower"], u=s.u, v=s.v, h0=s.h0, rings=cut["rings"], grids={},
                                   behind=rooms[k].__getitem__)
            spec = {key: labels[key] for key in ("height", "technology", "unit", "wall")}
            first = count
            try:
                corners, marks, islands, faces, made = CUT._labels(
                    np.empty((count, 3)), None, None, None, s.n, s.at, dict(spec, text=labels["texts"][letters]), clear, view)
            except CUT.CutError as why:
                raise type(why)(f"{names[k]}: {why}" if names else str(why)) from why
            if len(corners):
                flat = s.flat(corners)
                where = np.array([_region(cut["groups"], p) or 0 for p in flat]) * 2 + cut["first"]
                for which in (-1, 1):
                    ids = np.unique(faces[which]) - first
                    if which > 0:
                        where[ids] += 1
                    holes[which] += marks[which]
                    new_faces.append(faces[which])
                add(corners, where)
            # One with no room is used all the same: its note says to write that letter on by hand.
            letters += 1
            marked.append(made)
        if s.surface is not None:
            new_faces += _curved_faces(s, cut, joints.pads or [], joints.joints, holes, np.vstack(points), add)
            continue
        if k in balls:                                   # nothing of these faces is left once the ball is made
            every = np.vstack(points)
            new_faces += [CUT._cap(every, cut["lower"], s.n), CUT._cap(every, cut["upper"], -s.n)]
            continue
        for g in range(len(cut["groups"])):              # each outline on its own: pieces can overlap
            of = np.concatenate(nodes)

            def own(rings, which):
                home = cut["first"] + 2 * g + (which > 0)
                return [r for r in rings if 2 * np.count_nonzero(of[np.asarray(r)] == home) > len(r)]

            low, up = own(cut["lower"], -1), own(cut["upper"], 1)
            gaps_in = {which: (own(holes[which], which), own(islands[which], which)) for which in (-1, 1)}
            first = count
            faces, corners, beside = CUT._cap_meshed(np.vstack(points), low, s.n, *gaps_in[-1])
            new_faces.append(faces)
            add(corners, of[beside])
            if not any(gaps_in[-1] + gaps_in[1]) and CUT._mirrored(low, up, cut["twin"]):
                # The same triangles on both sides: less work, and two faces that match.
                ids = np.concatenate([np.arange(first), np.arange(len(corners)) + count])
                ids[:len(cut["twin"])] = cut["twin"]
                new_faces.append(ids[faces][:, ::-1])
            else:
                faces, corners, beside = CUT._cap_meshed(np.vstack(points), up, -s.n, *gaps_in[1])
                new_faces.append(faces)
            add(corners, np.full(len(corners), cut["first"] + 2 * g + 1))
    local = np.vstack(points)
    node = np.concatenate(nodes)
    new_faces = np.vstack(new_faces)
    new_node = node[new_faces[:, 0]]

    # Back among the model's own corners: those first, the new ones after them.
    to_model = np.concatenate([sep.used, len(model.V) + np.arange(len(local) - len(sep.used))])
    V = np.vstack([model.V, local[len(sep.used):]])
    far = np.flatnonzero(~sep.near)
    F = np.vstack([model.F[far], to_model[sep.F], to_model[new_faces]])
    source = np.concatenate([far, sep.source, np.full(len(new_faces), -1, dtype=np.int64)])
    cell = np.concatenate([sep.run_cell[sep.run[far]], sep.piece_cell, sep.node_cell[new_node]])
    # `owner`: the cut part each face is of, or (past those) the part of the model it was in.
    cells = len(sep.cells)
    as_cell = np.full(int(max(cell.max(), sep.node_cell.max())) + 1, -1, dtype=np.int64)
    for c, i in sep.cells.items():
        as_cell[c] = i
    owner = as_cell[cell]
    owner = np.where(owner < 0, cells + np.where(source >= 0, groups[np.maximum(source, 0)], 0), owner)
    # And which of its lumps (Separated.lumps), which are parts of their own.
    fragment = np.concatenate([sep.run_fragment[sep.run[far]], sep.piece_fragment, sep.node_fragment[new_node]])
    lump_of = np.zeros(int(fragment.max()) + 1, dtype=np.int64)
    for lumps in sep.lumps:
        for i, lump in enumerate(lumps):
            lump_of[lump] = i
    lump = lump_of[fragment]

    # What each face carries: the model's own, and for a new face that of the faces round its outline.
    fills = _fills(sep, values, uv)
    out_uv = None
    if uv is not None:
        uv = np.asarray(uv)
        out_uv = np.concatenate([uv[far], sep.uv, np.broadcast_to(
            np.array([f["uv"] for f in fills], dtype=uv.dtype)[new_node][:, None], (len(new_node), 3, 2))])
    out_values = {name: np.concatenate([v[far], v[sep.source], np.array([f[name] for f in fills],
                                                                        dtype=v.dtype)[new_node]])
                  for name, v in values.items()}

    # The posable balls, on the flat parts as they now are: closed, in place, other joints and all.
    balls_made = {}
    if balls and shape:
        pairs = {k: (low, up) for k, low, up, _ in sep.edges()}
        V, F, owner, source, out_uv, out_values, balls_made = POSE.shaped(
            [(k, sep.sections[k], balls[k].joint, *pairs[k]) for k in sorted(balls)], V, F, owner, source, out_uv,
            {**out_values, LUMP: lump}, unit, names)
        lump = _lumps_again(F, owner, out_values.pop(LUMP), [c for c in range(cells) if len(sep.lumps[c]) > 1])

    # How far each moves.
    edges, normals = sep.edges(), [s.n for s in sep.sections]
    gaps = gaps_for(plans, gap)
    total = int(owner.max()) + 1
    sizes = _volume(V, F, np.minimum(owner, cells), cells + 1)[:cells]
    jointed = {k for k, p in enumerate(plans) if p.joints}
    moves = np.zeros((max(total, cells), 3))
    asked = arrange(cells, edges, normals, gaps / unit, sizes, jointed, names)
    stay = [c for c in range(cells) if not asked[c].any()]
    if apart:
        moves[:cells] = asked
        clear = _Clear(V, F, owner, unit)
        if clear.clashes(moves):                         # no way out along the cuts alone: go round
            found = _set_aside(clear, moves, edges, cells, stay, normals)
            if found is not None:
                moves = found
                for k, low, up, *_ in edges:
                    gaps[k] = max(gaps[k], float((moves[up] - moves[low]) @ normals[k]) * unit)
            else:
                notes.append("Some parts overlap where they now stand, because something is in their way. Use Lay "
                             "out on the plate to set them apart.")
        if not clear.sure:
            notes.append("Meshwright could not check that the parts stand clear of each other where they now are: "
                         "look before you save, or use Lay out on the plate.")

    # A corner two parts share (they met at a point) is given to each.
    at = np.full(len(V), -1, dtype=np.int64)
    at[F] = owner[:, None]
    shared = at[F] != owner[:, None]
    if shared.any():
        rows, cols = np.nonzero(shared)
        keys, again = np.unique(F[rows, cols] * (total + 1) + owner[rows], return_inverse=True)
        F[rows, cols] = len(V) + again
        V = np.vstack([V, V[keys // (total + 1)]])
        at = np.concatenate([at, keys % (total + 1)])
    used = at >= 0
    in_place = V[used] if balls_made else None
    V = V[used] + moves[at[used]] if apart else V[used]
    F = (np.cumsum(used) - 1)[F]

    # The numbers: of what stays, the largest keeps its own, so two parts of one old number are never
    # taken for one again where their boxes touch. The rest get new ones, in the order the cuts are in.
    fresh = int(known.max()) + 1
    was = np.where(source >= 0, known[np.maximum(source, 0)], -1)
    part = np.where(owner >= cells, was, -1)
    lo, hi = boxes_of(V, F, owner, total)
    untouched = [(int(was[np.argmax(owner == o)]), lo[o], hi[o]) for o in np.unique(owner[owner >= cells]).tolist()]
    rows_of, keeps = {}, {}
    for c in range(cells):
        mine = np.flatnonzero(owner == c)
        for i in range(len(sep.lumps[c])):
            own = rows_of[c, i] = mine[lump[mine] == i]
            old = was[own][was[own] >= 0]
            if c not in stay or not len(old):
                continue
            box = V[F[own]].min(axis=(0, 1)), V[F[own]].max(axis=(0, 1))
            # A peg now reaching the box of a part beside it, under the same number, would join the two.
            hair = 1e-6 * max(1.0, float(np.ptp(V, axis=0).max()))
            if any(n == old[0] and (box[0] <= b + hair).all() and (box[1] >= a - hair).all() for n, a, b in untouched):
                continue
            size = (sizes[c] if len(sep.lumps[c]) == 1 else 0.0, float(np.prod(box[1] - box[0])))
            if int(old[0]) not in keeps or size > keeps[int(old[0])][0]:
                keeps[int(old[0])] = (size, (c, i))
    kept = {at: old for old, (_, at) in keeps.items()}
    for at, own in rows_of.items():
        if at in kept:
            part[own] = kept[at]
        else:
            part[own], fresh = fresh, fresh + 1
    order = np.argsort(owner, kind="stable")
    out_uv = None if out_uv is None else out_uv[order]
    out_values = {name: v[order] for name, v in out_values.items()}
    for ball in balls_made.values():
        ball["made"], ball["loose"] = ball["made"][order], ball["loose"][order]
    F, source, part = F[order], source[order], part[order]
    owners, lump = owner[order], lump[order]

    dowels = []
    if pins:
        # Beside the model, to the right of everything, standing on its lowest level.
        dv, df = CUT._dowels([{"d": j.diameter, "depth": j.depth} for j, _ in pins], unit)
        lo, hi, first = V.min(axis=0), V.max(axis=0), dv.min(axis=0)
        dv = dv + np.array([hi[0] + 2 * CUT.GAP_MM / unit - first[0], lo[1] - first[1], lo[2] - first[2]])
        each = len(df) // len(pins)
        F = np.vstack([F, df + len(V)])
        V = np.vstack([V, dv])
        source = np.concatenate([source, np.full(len(df), -1, dtype=np.int64)])
        dowels = list(range(fresh, fresh + len(pins)))
        part = np.concatenate([part, np.repeat(dowels, each)])
        owners = np.concatenate([owners, np.repeat(np.arange(len(pins)) + total + cells, each)])
        lump = np.concatenate([lump, np.zeros(len(df), dtype=lump.dtype)])
        of = np.repeat([n for _, n in pins], each)
        if out_uv is not None:
            out_uv = np.concatenate([out_uv, np.broadcast_to(
                np.array([f["uv"] for f in fills], dtype=uv.dtype)[of][:, None], (len(of), 3, 2))])
        for name, v in values.items():
            out_values[name] = np.concatenate([out_values[name],
                                               np.array([f[name] for f in fills], dtype=v.dtype)[of]])
    if balls_made and pins:                              # the dowels have no joint of their own to measure
        for ball in balls_made.values():
            for what in ("made", "loose"):
                ball[what] = np.concatenate([ball[what], np.zeros(len(F) - len(ball[what]), dtype=ball[what].dtype)])
    return {"vertices": V, "faces": F, "source": source, "part": part, "owner": owners, "lump": lump,
            "posable": balls_made, "in_place": in_place, "edges": edges,
            "corner_uv": None if out_uv is None else np.ascontiguousarray(out_uv),
            "face_values": {k: np.ascontiguousarray(v) for k, v in out_values.items()},
            "dowels": len(pins), "parts": sep.count(), "gaps_mm": [float(g) for g in gaps],
            "faces_cut": int(sum(s.faces_cut for s in sep.sections)), "labels": marked, "notes": notes}


def pieces(made: dict) -> list:
    """The parts of an assembled model, each as (corners, faces) of its own; the dowels left out."""
    out, V, F, owner = [], made["vertices"], made["faces"], made["owner"]
    marks = np.unique(owner)
    for o in marks[:len(marks) - made["dowels"]].tolist():
        for i in np.unique(made["lump"][owner == o]).tolist():
            used, local = np.unique(F[(owner == o) & (made["lump"] == i)], return_inverse=True)
            out.append((V[used], local.reshape(-1, 3)))
    return out


SLIVER = 1e-6                    # of the model's size: points nearer than this are one, as a file in single precision has them


def without_slivers(V, F):
    """
    The model with points closer than a millionth of its size made one, and the triangles that leaves with no area
    taken out: (corners, faces, which faces are kept), or None where there are none or merging them would open the
    model. Cutting where pieces pushed into each other are joined can leave a few such points, a hundred-thousandth
    of a millimetre apart: closed as they are, but in a file written in single precision they fall together, and the
    edges round them then have three or four faces.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    V, F = np.asarray(V), np.asarray(F, dtype=np.int64)
    if not len(F):
        return None
    reach = SLIVER * max(float(np.abs(V).max()), float(np.ptp(V, axis=0).max()))
    T = V[F]
    side = np.minimum(np.minimum(((T[:, 1] - T[:, 0]) ** 2).sum(axis=1), ((T[:, 2] - T[:, 1]) ** 2).sum(axis=1)),
                      ((T[:, 0] - T[:, 2]) ** 2).sum(axis=1))
    if not (side < reach ** 2).any():                   # nearly always: nothing to do
        return None
    edges = np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    short = edges[np.linalg.norm(V[edges[:, 0]] - V[edges[:, 1]], axis=1) < reach]
    _, group = connected_components(coo_matrix((np.ones(len(short)), (short[:, 0], short[:, 1])), shape=(len(V), len(V))),
                                    directed=False)
    first = np.zeros(group.max() + 1, dtype=np.int64)
    first[group[::-1]] = np.arange(len(V))[::-1]         # each group as its first point
    to = first[group]
    G = to[F]
    keep = (G[:, 0] != G[:, 1]) & (G[:, 1] != G[:, 2]) & (G[:, 2] != G[:, 0])
    G = G[keep]
    # Every edge at a point merged has two faces after, one each way round: the model is as closed there as it was.
    merged = np.zeros(len(V), dtype=bool)
    merged[to[short[:, 0]]] = True
    near = G[merged[G].any(axis=1)]
    way = np.vstack([near[:, [0, 1]], near[:, [1, 2]], near[:, [2, 0]]])
    way = way[merged[way].any(axis=1)]
    one, count = np.unique(way, axis=0, return_counts=True)
    if (count != 1).any() or len(np.unique(np.sort(one, axis=1), axis=0)) * 2 != len(one):
        return None
    used, local = np.unique(G, return_inverse=True)
    return V[used], local.reshape(-1, 3), keep
