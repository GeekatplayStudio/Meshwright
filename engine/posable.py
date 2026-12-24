"""
The full-motion ball ("posable") among the other cuts: engine/joint_ball.py knows one joint
between two parts; here it takes its place beside the tabs and pins of engine/drawn_cut.py and
in Split a figure.

**Planned early, shaped late.** The other joints are rings of corners put into flat cut faces.
This one reshapes both faces and moves a piece of the model from one part to the other, so it
can only be made once the flat cuts and their other joints are there. The preview plans it
(where the ball goes, how big, on which part), which takes a tenth of a second; `shaped` makes
it, and may still refuse for something only the finished parts show.

**Several on one part.** They are made one after the other, in the cuts' own order, so the list
they were sent in changes nothing. Everything kept for each face of the model (which face it
came from, its colour, what an earlier joint made it) goes through `joint_ball.shape` with its
texture and colours, so a face an arm took from the body still knows where it is from.
"""
from __future__ import annotations

import numpy as np

from engine import connectors as CON
from engine import cut as CUT
from engine import i18n
from engine import joint_ball as J

KIND = J.KIND
FITS = J.FITS
WORD = "posable ball"            # its name in the engine; said in a sentence by drawn_cut.Joint.said
SPARE_MM = 2.0                   # beyond the ball when the parts are shown apart, as the other joints


class CannotShape(CUT.CutError):
    """The joint was planned, but these parts do not allow it."""


def clearance_kind(fit: str) -> str:
    """What this fit's clearance is remembered under (engine/my_printers.py)."""
    return f"{KIND}_{fit}"


CLEARANCE_KINDS = tuple(clearance_kind(fit) for fit in FITS)


def usual_clearance(kind: str, technology: str) -> float:
    return J.CLEARANCE_MM[technology, kind.rpartition("_")[2]]


def frame_of(section) -> dict:
    """The cut's own directions, as joint_ball takes them: places are measured from where it was drawn."""
    return {"origin": section.at, "u": section.u, "v": section.v, "n": section.n}


def planned(rings, rooms, *, technology, fit, clearance, wall, ball=None, flip=None, wider=None, at=None,
            sizes=True) -> dict:
    """
    joint_ball.plan with the side chosen where nobody has: the one `wider` (a function) says
    tilts further, or the other where only that has room for the joint. Raises JointError.
    """
    def one(side):
        try:
            return J.plan(rings, rooms, technology, fit, ball_mm=ball, clearance_mm=clearance, wall=wall, flip=side, at=at,
                          sizes=sizes)
        except J.JointError as why:
            why.flip = bool(side)                        # the sizes it offers are for this side
            raise

    if flip is not None:
        return one(bool(flip))
    first = bool(wider()) if wider is not None else False
    try:
        return one(first)
    except J.JointError as why:
        try:
            return one(not first)
        except J.JointError as also:
            # Neither takes the size asked for: the side that takes another one is the one to talk about.
            raise (why if why.limits or not also.limits else also) from None


class Posable:
    """
    A posable ball as a joint of a drawn cut: what drawn_cut.Joint is for the others. `joint` is
    what joint_ball.plan gave, or None where it cannot be made.
    """
    kind, word, region = KIND, WORD, 0

    def __init__(self, section, given: dict, settings):
        self.section, self.settings = section, settings
        self.id = str(given["id"])
        self.u, self.v = float(given.get("u") or 0.0), float(given.get("v") or 0.0)
        self.placed = bool(given.get("placed")) or self.u != 0.0 or self.v != 0.0
        self.fit = given.get("fit") or FITS[0]
        self.diameter = float(given.get("diameter_mm") or 0.0)
        typed = given.get("clearance_mm")
        self.clearance = float(settings.clearance[clearance_kind(self.fit)] if typed is None else typed)
        self.flip = given.get("flip")
        self.depth, self.joint, self.problems, self.limits = 0.0, None, [], {}

    def settle(self, rooms, wider=None, caps=()):
        """Plan it, or say why not. `caps`: the other cuts' faces, which the hollow must stay clear of."""
        from engine import drawn_cut as D

        s = self.section
        start = s.flat(s.at[None])[0]
        # The outlines from where the cut was drawn, so u and v are the contract's.
        rings = [r - start for r in s.rings]
        behind = tuple(lambda p, radius, side=side: rooms[side].within(np.asarray(p) + start, radius)
                       for side in (-1, 1))
        # Where the ball goes when nobody has placed it: the outline alone says, so it is looked for once.
        at = (self.u, self.v) if self.placed else s.once("middle", None, lambda: J.middle(rings))
        asked = dict(technology=self.settings.technology, fit=self.fit, clearance=self.clearance,
                     wall=self.settings.wall, flip=self.flip, wider=wider, at=at)
        try:
            self.joint = planned(rings, behind, ball=self.diameter or None, **asked)
        except J.JointError as why:
            self.problems.append(D.problem(why.code, str(why), self.id))
            sizes = why.limits
            if not 0.0 <= self.clearance <= J.CLEARANCE_MAX_MM:
                # Nothing fits with that clearance. The sizes offered are for the usual one, which is what
                # to go back to.
                usual = self.settings.clearance[clearance_kind(self.fit)]
                try:
                    got = planned(rings, behind, **{**asked, "clearance": usual})
                    sizes, self.flip = got["limits"]["diameter_mm"], got["flip"]
                except J.JointError as other:
                    sizes, why = other.limits, other
            self.diameter = self.diameter or (sizes[0] if sizes else J.BALL_MIN_MM)
            self.flip = bool(self.flip if self.flip is not None else why.flip)
            # Where no size fits, the one it has: a ball dragged past the edge and back is the same.
            self.limits = {"diameter_mm": sizes or [float(np.clip(self.diameter, J.BALL_MIN_MM, J.BALL_MAX_MM))] * 2}
            return
        j = self.joint
        self.u, self.v, self.flip = j["u"], j["v"], j["flip"]
        self.diameter, self.depth, self.limits = j["diameter_mm"], j["depth_mm"], j["limits"]
        if caps:
            self._limit(lambda d: self._meets(caps, planned(rings, behind, **{**asked, "ball": d, "at": (self.u, self.v),
                                                                               "flip": self.flip, "sizes": False})))
        if self._meets(caps, j):
            self.problems.append(D.problem("posable_room", i18n.t("engine.posable.room"), self.id))
        else:
            self._told_gap(j)
        test_print = J.TEST_PRINT                       # in the language the notes were just said in
        self.problems += [D.problem("other", note, self.id, "note") for note in j["notes"] if note != test_print]

    def _limit(self, meets):
        """The sizes offered, less those whose hollow would come too near another cut."""
        low, high = self.limits["diameter_mm"]
        if not meets(low) and not meets(high):           # nearly always: both fit, and so does what is between
            return
        good = [d for d in (k / 2 for k in range(int(round(2 * low)), int(round(2 * high)) + 1)) if not meets(d)]
        if good:
            self.limits = {"diameter_mm": [good[0], good[-1]]}

    def _told_gap(self, j):
        """The gap the finished joint will show at its edge, from the model's own skin, in place of the plan's."""
        s = self.section
        start = np.zeros(len(s.model.F), dtype=bool)
        start[s.rows] = True
        key = tuple(j[k] for k in ("u", "v", "flip", "height_mm", "neck_mm", "end_radius_mm", "hollow_radius_mm",
                                   "opening_deg"))
        gap = s.once("rim gap", key, lambda: J.rim_gap(s.model.V, s.model.F, frame_of(s), j, start, s.unit))
        if gap is None:
            return
        was = J._gap_words(j["edge_gap_mm"][1], j)
        j["edge_gap_mm"] = [min(j["edge_gap_mm"][0], round(gap, 3)), round(gap, 3)]
        j["notes"] = [n for n in j["notes"] if n != was] + ([J._gap_words(round(gap, 3), j)] if gap >= J.GAP_TOLD_MM else [])

    def _meets(self, caps, j) -> bool:
        """Whether another cut's face comes within a wall of the hollow."""
        s = self.section
        way = -1.0 if self.flip else 1.0
        start = s.flat(s.at[None])[0]
        for cap in caps:
            p = cap.reshape(-1, 3)
            t = np.column_stack([s.flat(p) - start - [j["u"], j["v"]], way * s.height(p) - j["height_mm"]])
            t = t.reshape(-1, 3, 3)
            t = t[t[:, :, 2].max(axis=1) <= -j["height_mm"] + 1e-6]
            if len(t) and float(J._origin_distance(t).min()) < j["hollow_radius_mm"] + j["wall_mm"]:
                return True
        return False

    # what drawn_cut asks of any joint
    @property
    def ok(self) -> bool:
        return not any(p["level"] == "stop" for p in self.problems)

    @property
    def x(self) -> float:
        return float(self.section.flat(self.section.at[None])[0][0] + self.u)

    @property
    def y(self) -> float:
        return float(self.section.flat(self.section.at[None])[0][1] + self.v)

    def stop(self, code, message):
        from engine import drawn_cut as D

        self.problems.append(D.problem(code, message, self.id))

    def sides(self):
        return (-1, 1)                                   # both parts are hollowed

    def reach(self) -> float:
        """
        How far the parts move before the ball is clear: its top has to pass the limb's rounded
        end, which hangs into the hollow.
        """
        return reach_of(self.joint) if self.joint else 0.0

    def outline(self) -> np.ndarray:
        r = CON.hole_radius(self.diameter / 2 + self.clearance)
        a = np.arange(CON.SEGMENTS) * (2 * np.pi / CON.SEGMENTS)
        return np.column_stack([self.x + r * np.cos(a), self.y + r * np.sin(a)])

    def solid(self, hole: int = 0):
        """The ball on its neck as a closed solid, where it stands; or with `hole` (a side) what is taken out there."""
        if hole:
            ball_side = 1 if self.flip else -1
            return J.space(self.joint, frame_of(self.section), "hollow" if hole == ball_side else "socket",
                           mm=self.section.unit)
        return J.peg(self.joint or self._nominal(), frame_of(self.section), flip=bool(self.flip), mm=self.section.unit)

    def _nominal(self) -> dict:
        """A ball of this size on a limb it would suit: drawn where the asked one cannot be made, so it can be seen."""
        d = float(np.clip(self.diameter, J.BALL_MIN_MM, J.BALL_MAX_MM))
        a = np.linspace(0, 2 * np.pi, 48, endpoint=False)
        ring = np.column_stack([np.cos(a), np.sin(a)]) * (d + 2)
        easy = J.plan([ring], lambda p, radius: 1e9, ball_mm=d, at=(0.0, 0.0))
        return {**easy, "u": self.u, "v": self.v}

    def shown(self) -> dict:
        got = self.solid()
        points, faces = (got["vertices"], got["faces"])
        return {"id": self.id, "kind": KIND, "u": round(self.u, 4) + 0.0, "v": round(self.v, 4) + 0.0, "placed": self.placed,
                "angle_deg": 0.0, "width_mm": 0.0, "thick_mm": 0.0, "ridge": False,
                "diameter_mm": round(self.diameter, 3), "depth_mm": round(self.depth, 3),
                "clearance_mm": round(self.clearance, 4), "fit": self.fit, "flip": bool(self.flip), "ok": self.ok,
                "limits": self.limits,
                "shape": {"vertices": [round(float(x), 5) for x in points], "faces": list(faces)}}


def reach_of(joint: dict) -> float:
    """
    From the ball's top to the lowest the limb can hang beside the neck, which is how far apart the
    cut faces go before the two pass. The limb's rounded end has lost its middle to the opening,
    so its lowest point is at the opening's edge, not at the bottom of the sphere.
    """
    end = joint["end_radius_mm"]
    edge = np.radians(joint["opening_deg"]) + np.arcsin(joint["neck_mm"] / 2 / end)
    return float(end * np.cos(edge) + joint["diameter_mm"] / 2)


def wider_above(sep, k: int) -> bool:
    """joint_ball.ball_on_upper for cut `k` of a drawn_cut.Separated, from the faces near that cut only."""
    s, cut = sep.sections[k], sep.cuts[k]
    model = sep.model
    low, up = sep.node_cell[cut["first"]], sep.node_cell[cut["first"] + 1]
    if low == up:
        return False
    cap = s.cap.reshape(-1, 3)
    lo, hi = cap.min(axis=0), cap.max(axis=0)
    out = float(np.linalg.norm(hi - lo)) * 2             # it looks out to twice the cut's own reach
    lo, hi = lo - out, hi + out
    far = np.flatnonzero(~sep.near)
    # The model's size goes with them: how level a cut face has to be is judged by it.
    box = np.array([model.V.min(axis=0), model.V.max(axis=0)])
    parts = []
    for cell in (low, up):
        found = []
        for points, faces in ((model.V, model.F[far[sep.run_cell[sep.run[far]] == cell]]),
                              (sep.V, sep.F[sep.piece_cell == cell])):
            # A bit for each side of the box a corner is beyond: a face clear of the box has one in all its corners.
            side = np.zeros(len(points), dtype=np.uint8)
            for axis in range(3):
                side |= ((points[:, axis] < lo[axis]) * (1 << 2 * axis)).astype(np.uint8)
                side |= ((points[:, axis] > hi[axis]) * (2 << 2 * axis)).astype(np.uint8)
            found.append(points[faces[(side[faces[:, 0]] & side[faces[:, 1]] & side[faces[:, 2]]) == 0]])
        faces_up = s.cap if cell == low else s.cap[:, ::-1]
        t = np.concatenate([*found, faces_up])
        parts.append({"vertices": np.vstack([t.reshape(-1, 3), box]), "faces": np.arange(3 * len(t)).reshape(-1, 3)})
    try:
        return J.ball_on_upper(parts[0], parts[1], frame_of(s), s.unit)
    except J.JointError:
        return False                                     # the plan says what is wrong with it


# ------------------------------------------------------------------ making them
def _taken(V, faces, uv, values):
    used, local = np.unique(faces, return_inverse=True)
    return {"vertices": V[used], "faces": local.reshape(-1, 3), "corner_uv": uv, "face_values": values}


def shaped(jobs, V, F, owner, source, uv, values, unit: float, names=None):
    """
    The flat cuts' parts with their posable joints made. `jobs`: [(cut number, section, joint
    (joint_ball.plan's), part below, part above)] in the cuts' own order. `owner`, `source`, `uv` and
    `values`: one row per face of `F`, as drawn_cut.assemble has them.

    Returns (V, F, owner, source, uv, values, {cut: {"info", "joint", "frame", "low", "up", "made",
    "loose"}}): `made` and `loose` (one per face) are what joint_ball measures a joint by. Raises
    CannotShape, with the cut's name; nothing given is changed.
    """
    cells = sorted({c for job in jobs for c in job[3:5]})
    own = {"source": source, **{f"{what} {k}": np.zeros(len(F), dtype=kind) for k, *_ in jobs
                                for what, kind in (("made", np.int8), ("loose", bool))}}
    carried = {**{("value", name): v for name, v in values.items()}, **{("own", name): v for name, v in own.items()}}
    parts = {}
    for c in cells:
        rows = np.flatnonzero(owner == c)
        parts[c] = _taken(V, F[rows], None if uv is None else uv[rows], {name: v[rows] for name, v in carried.items()})
    told = {}
    for k, section, joint, low, up in jobs:
        frame = frame_of(section)
        try:
            a, b, info = J.shape(parts[low], parts[up], frame, joint, mm=unit)
        except J.JointError as why:
            raise CannotShape(f"{names[k]}: {why}" if names else str(why)) from why
        for c, part in ((low, a), (up, b)):
            kept = dict(part["face_values"])
            kept[("own", f"made {k}")], kept[("own", f"loose {k}")] = part["made"], part["loose"]
            parts[c] = {"vertices": part["vertices"], "faces": part["faces"], "corner_uv": part["corner_uv"],
                        "face_values": kept}
        told[k] = {"info": info, "joint": joint, "frame": frame, "low": low, "up": up}

    rest = np.flatnonzero(~np.isin(owner, cells))
    starts = np.cumsum([len(V)] + [len(parts[c]["vertices"]) for c in cells])
    V = np.vstack([V] + [parts[c]["vertices"] for c in cells])
    F = np.vstack([F[rest]] + [parts[c]["faces"] + start for c, start in zip(cells, starts)])
    carried = {name: np.concatenate([v[rest]] + [parts[c]["face_values"][name].astype(v.dtype) for c in cells])
               for name, v in carried.items()}
    owner = np.concatenate([owner[rest]] + [np.full(len(parts[c]["faces"]), c, dtype=owner.dtype) for c in cells])
    uv = None if uv is None else np.concatenate([uv[rest]] + [parts[c]["corner_uv"].astype(uv.dtype) for c in cells])
    for k in told:
        told[k]["made"], told[k]["loose"] = carried[("own", f"made {k}")], carried[("own", f"loose {k}")]
    return (V, F, owner, carried[("own", "source")], uv, {name: carried[("value", name)] for name in values}, told)


# ------------------------------------------------------------------ how it moves
def moving(made: dict, k: int) -> tuple:
    """
    The two parts of cut `k` as they are when the model is put together, for joint_ball to measure:
    whatever the other cuts took off goes with the part it is joined to, because a hand that is in
    the way of an arm is in the way wherever it was cut. Returns (lower, upper, whether another cut
    joins the two as well).
    """
    joint, edges = made["posable"][k], [e for e in made["edges"] if e[0] != k]
    low, up = joint["low"], joint["up"]

    def joined(start):
        got, grew = {start}, True
        while grew:
            grew = False
            for _, a, b, *_ in edges:
                if (a in got) != (b in got):
                    got |= {a, b}
                    grew = True
        return got

    below, above = joined(low), joined(up)
    ring = bool(below & above)
    if ring:
        below, above = {low}, {up}
    V, F, owner = made["in_place"], made["faces"], made["owner"]
    out = []
    for main, cells in ((low, below), (up, above)):
        rows = np.flatnonzero(np.isin(owner, sorted(cells)))
        part = _taken(V, F[rows], None, {})
        out.append({"vertices": part["vertices"], "faces": part["faces"], "made": joint["made"][rows],
                    "loose": joint["loose"][rows] | (owner[rows] != main)})
    return out[0], out[1], ring


def tilted(lower, upper, joint: dict, unit: float) -> dict:
    """joint_ball.tilt as the contract gives it: whole degrees, rounded down, never up."""
    got = J.tilt(lower, upper, joint["frame"], joint["joint"], mm=unit)
    u, v = joint["frame"]["u"], joint["frame"]["v"]
    rows = []
    for row in got["directions"]:
        a = np.radians(row["direction_deg"])
        rows.append({"toward": [round(float(x), 6) for x in np.cos(a) * u + np.sin(a) * v],
                     "deg": int(np.floor(row["tilt_deg"]))})
    turn = 360.0 if got["turns_all_round"] else min(360.0, float(sum(got["turn_deg"])))
    return {"smallest_deg": int(np.floor(got["smallest_deg"])), "largest_deg": int(np.floor(got["largest_deg"])),
            "turns_all_round": bool(got["turns_all_round"]), "turn_deg": int(np.floor(turn)), "rows": rows,
            "_said": got["message"], "_about": got.get("message_about", ""), "_any_turn": int(np.floor(got["any_turn_deg"])), "_ways": got["turn_deg"]}


def motion(made: dict, k: int, unit: float) -> dict:
    """What check_motion answers for cut `k` of an assembled model (drawn_cut.assemble)."""
    lower, upper, ring = moving(made, k)
    joint = made["posable"][k]
    tilt = tilted(lower, upper, joint, unit)
    pull = J.pull_out(lower, upper, joint["frame"], joint["joint"], mm=unit)
    said, about = tilt.pop("_said"), tilt.pop("_about")
    any_turn, ways = tilt.pop("_any_turn"), tilt.pop("_ways")
    low, high = tilt["smallest_deg"], tilt["largest_deg"]
    # The degrees are a plural in Russian, so `count` is the number the word "degrees" follows.
    tilts = (i18n.t("engine.posable.tilts_range", low=low, high=high, count=high) if high > low
             else i18n.t("engine.posable.tilts_every_way", low=low, count=low))
    if tilt["turns_all_round"]:
        words = i18n.t("engine.posable.and_turns_round", tilts=tilts)
    else:
        words = i18n.t("engine.posable.not_round", tilts=tilts, one=f"{np.floor(ways[0]):.0f}",
                       other=f"{np.floor(ways[1]):.0f}")
    notes = [said] if said else []
    if any_turn < low and about != "own_length":         # the joint's own note says it already
        notes.append(i18n.t("engine.posable.own_length", any_turn=any_turn, count=any_turn))
    if ring:
        notes.append(i18n.t("engine.posable.ring"))
    test_print = J.TEST_PRINT
    notes += [n for n in joint["info"]["notes"] if n != test_print]
    return {"tilt": tilt,
            "pull": {"clear": bool(pull["clear"]), "needed_mm": pull["needed_mm"], "squeeze_mm": pull["squeeze_mm"],
                     "message": pull["message"] or i18n.t("engine.posable.pulls_clear",
                                                          squeeze=CUT.num(pull["squeeze_mm"]))},
            "gap_mm": joint["info"]["edge_gap_mm"][1], "message": words, "notes": notes}


# ------------------------------------------------------------------ Split a figure
def split_off(out: dict, at, n, spec: dict, gap: float, held=None, later: bool = False) -> dict:
    """
    One limb's flat cut (cut.cut, both parts, no gap) given a posable ball and moved apart: the same
    answer as cut.cut's, with "connectors" in its info. `held` (per face of the model cut): limbs
    already cut off and moved aside, which stay out of it. `spec`: "fit", "clearance", "wall",
    "technology", "unit". `later`: how far it tilts is not measured here, where limbs still to be cut
    off are in its way: the answer has what `tilts_of` needs, under "posable". Raises CannotShape.
    """
    unit = float(spec["unit"])
    n = CUT._unit(n)
    u, v = CUT._basis(n)
    frame = {"origin": np.asarray(at, dtype=np.float64).reshape(3), "u": u, "v": v, "n": n}
    V, F, source, side, uv = out["vertices"], out["faces"], out["source"], out["part"], out["corner_uv"]
    aside = np.zeros(len(F), dtype=bool)
    if held is not None:
        aside = (source >= 0) & np.asarray(held, dtype=bool)[np.maximum(source, 0)]
    values = {**{("value", k): x for k, x in out["face_values"].items()}, "source": source}

    def part(rows):
        return _taken(V, F[rows], None if uv is None else uv[rows], {k: x[rows] for k, x in values.items()})

    rest, lower, upper = (part(np.flatnonzero(mask)) for mask in (aside, ~aside & (side == 0), ~aside & (side == 1)))
    try:
        rings, rooms = J.view(lower, upper, frame, unit)
        joint = planned(rings, rooms, technology=spec["technology"], fit=spec["fit"], clearance=spec["clearance"],
                        wall=spec["wall"], wider=lambda: J.ball_on_upper(lower, upper, frame, unit))
        a, b, info = J.shape(lower, upper, frame, joint, mm=unit)
        tilt = None if later else J.tilt(a, b, frame, joint, mm=unit)
    except J.JointError as why:
        raise CannotShape(str(why)) from why
    gap = max(float(gap), (reach_of(joint) + SPARE_MM) / unit)
    b = dict(b, vertices=b["vertices"] + n * gap)
    pieces = [rest, a, b] if len(rest["faces"]) else [a, b]
    starts = np.cumsum([0] + [len(p["vertices"]) for p in pieces])
    part_no = np.concatenate([np.full(len(p["faces"]), int(p is b), dtype=np.int8) for p in pieces])
    joined = {name: np.concatenate([p["face_values"][name] for p in pieces]) for name in values}
    made = {"kind": KIND, "count": 1, "ball_diameter_mm": round(joint["diameter_mm"], 3),
            "diameter_mm": round(joint["diameter_mm"], 3), "depth_mm": round(joint["depth_mm"], 3),
            "clearance_mm": round(joint["clearance_mm"], 3), "fit": joint["fit"], "flip": joint["flip"],
            "gap_edge_mm": info["edge_gap_mm"][1],
            "gap_mm": round(gap, 3), "notes": info["notes"]}
    if tilt is not None:
        _say_tilt(made, int(np.floor(tilt["smallest_deg"])), int(np.floor(tilt["largest_deg"])))
    marks = {what: np.concatenate([np.zeros(len(p["faces"]), dtype=a[what].dtype) if p is rest else p[what] for p in pieces])
             for what in ("made", "loose")}
    return {"vertices": np.vstack([p["vertices"] for p in pieces]),
            "faces": np.vstack([p["faces"] + s for p, s in zip(pieces, starts)]),
            "corner_uv": None if uv is None else np.ascontiguousarray(np.concatenate(
                [p["corner_uv"] for p in pieces]).astype(uv.dtype)),
            "face_values": {k[1]: np.ascontiguousarray(x) for k, x in joined.items() if isinstance(k, tuple)},
            "source": joined["source"], "part": part_no,
            "posable": {"joint": joint, "frame": frame, "shift": n * gap, "unit": unit, **marks},
            "info": {**out["info"], "parts": [int((part_no == p).sum()) for p in (0, 1)], "connectors": made}}


def _say_tilt(made: dict, least: int, most: int):
    made["tilt_deg"], made["tilt"] = least, {"smallest_deg": least, "largest_deg": most}


def tilts_of(V, F, label, cuts):
    """
    How far each posable ball of a split tilts, with every limb off and all of them where they belong:
    a twin limb that had not been cut yet would hold one back, and one set aside would not be there.
    `label`: the part of each face; `cuts`: one per cut, {"up": the part it took off, "under": which
    faces it left on the other side, "dowels": which are its loose dowels, "shift": how far that part was moved, and for a posable ball
    "joint", "frame", "made", "loose", "unit" and "said", the row that gets the answer}.
    """
    place, label = np.array(V, dtype=np.float64), np.array(label)
    for c in cuts:
        label[c["dowels"]] = -1                          # beside the model, and no part of it
    edges = []
    for k, c in enumerate(cuts):
        place[np.unique(F[label == c["up"]])] -= c["shift"]
        if c["under"].any():                             # the part the limb's other side is on now
            edges.append((k, int(np.bincount(label[c["under"]]).argmax()), c["up"]))
    made = {"in_place": place, "faces": F, "owner": label, "edges": edges,
            "posable": {k: dict(cuts[k], low=low, up=up) for k, low, up in edges if "joint" in cuts[k]}}
    for k, ball in made["posable"].items():
        lower, upper, _ = moving(made, k)
        got = tilted(lower, upper, ball, ball["unit"])
        _say_tilt(ball["said"], got["smallest_deg"], got["largest_deg"])
