"""
The fit test strip: one small print that teaches Meshwright what clearance a printer needs
for a joint (docs/design/PART_CUTTING.md, section 4, "Clearance and the fit test strip").

Every joint needs a gap between its peg and its hole, and the right gap depends on the
printer, its settings and the plastic. The strip carries the same joint at several
clearances, rising and evenly spaced: a bar with one hole for each, and the peg to try in
them. The person tries which fits best, tells Meshwright its number, and the clearance is
kept for that printer and kind of joint (engine/my_printers.py).

**The joints are the real ones.** Nothing here draws a joint of its own. A tab, pin, dowel,
snap pin or ball joint is made by `drawn_cut.Joint`, the object a real cut asks for its
shape, standing on a flat plane of its own, so its sizes are checked and its corners come
from `joint_tab.levels`, `connectors.snap_profiles`, `connectors.ball_profiles` and
`connectors.revolved` exactly as in a cut. The full-motion ball is planned by
`joint_ball.plan` on a round limb, and its socket and ball are `joint_ball._tools`' own
solids. A strip whose joint differs from the real one would teach a wrong number.
What differs from a real cut, and only that, is the stuff round the joint: a flat bar
instead of a limb, so the strip stays small.

**Which way each piece prints** (no supports are needed anywhere on the joints):

* *The bar, its cut face up.* The holes open upwards from the top of a flat bar. A hole
  opening downwards, onto the bed, would have its roof printed over thin air, which sags by
  an amount that has nothing to do with the clearance (the real slot is given `ROOF_MM`
  for it), and its mouth would be squashed by the first layers; and a ball socket
  opening downwards could not be printed without supports at all. Opening upwards the walls of
  every hole are the plain vertical or leaning sides the clearance is about.
* *The pegs, standing on the cut face* of a plate that is their handle, as a real peg stands
  on its part lying on the bed. A tab or a snap pin printed like this has a foot on the bed
  and its ridge leaning at the same angle as in a real cut.
* *The ball, ball down*, neck and a knob above it. A ball printed neck down would have the
  underside of its sphere over thin air. Printed ball down, the small flat the bed makes at its far
  end is the only change to the real ball, and it is on the side of the ball the socket's rim
  never reaches (see `_ball_flat`).

The sizes beyond the joint (the plate, the knob, the numbers, the gaps between pieces) are
our own choices; nothing has been printed, so none of them has been tried.
"""
from __future__ import annotations

import numpy as np

from engine import connectors as CON
from engine import drawn_cut as D
from engine import joint_ball as JB
from engine import joint_tab as TAB
from engine import labels as LAB
from engine import overhang
from engine import text_mesh as TM
from engine.validation import ValidationError

KINDS = ("tab", "pin", "dowel", "snap", "ball", "posable_hold", "posable_free")
TECHNOLOGIES = ("fdm", "resin")
NAMES = {"tab": "locking tab", "pin": "pin", "dowel": "dowel", "snap": "snap pin", "ball": "ball joint",
         "posable_hold": "posable ball joint (holds a pose)", "posable_free": "free ball joint (swings)"}

# The joint's own size on a strip, mm: the tab's width, a pin's, dowel's, snap pin's or ball's
# diameter. What the cut makes on Auto for a limb about 20 mm across: the design's trial tab
# is 10 x 6 x 9 mm, a pin of about 6 mm is the middle of what Auto makes (3 to 10 mm), and the
# design's table for the ball is a 16 mm limb with an 8 mm ball. Big enough to feel in the
# fingers and to print cleanly, small enough that the whole strip stays a few cubic centimetres.
SIZE_MM = {"tab": 10.0, "pin": 6.0, "dowel": 6.0, "snap": 6.0, "ball": 8.0, "posable_hold": 8.0,
           "posable_free": 8.0}
TAB_THICK_SHARE = 0.6            # the tab's thickness by its width: the trial's 10 x 6

# Each step is a change in the clearance of each side, so twice that in the hole's width.
# Filament: 0.05 mm each side (0.1 mm across), a quarter of a 0.4 mm line. A printer rounds a
# line's position to about that, so a smaller step would often give two holes alike, and a
# larger one would jump over the fit that is wanted, because a click or a slip differs by a
# tenth of a millimetre or so. Resin: 0.025 mm each side (0.05 mm across), about one pixel
# of a common screen (35 to 50 um): the usual clearance is half as large (0.1 mm), and the
# printer places an edge to better than a pixel. Our choice from how printers work, not a
# published figure; steps() says in words what it did when a strip is asked to start elsewhere.
STEP_MM = {"fdm": 0.05, "resin": 0.025}
COUNT = 5
COUNT_RANGE = (3, 9)
CLEARANCE_TOP_MM = 1.0           # drawn_cut.CLEARANCE_MOST_MM and my_printers.CLEARANCE_MM
GAP_MM = 4.0                     # between pieces on the plate
PLATE_MM = 3.0                   # the handle a peg stands on, at least
HANDLE_MARGIN_MM = 3.0           # of plate round a peg, at least
KNOB_RADIUS_MM, KNOB_HEIGHT_MM = 6.0, 5.0     # the handle of a ball: 12 mm across, to hold
HANDLE_CLEAR_MM = 3.0            # the neck's length beyond the socket's face before the knob widens
OVER_MARGIN_DEG = 5.0            # steeper than the printer's overhang limit by this
# The most a ball turns in the design (§4: 41 to 51 degrees each way), and what is kept between that
# and the ball's flat end.
DESIGN_TILT_DEG = 51.0
TILT_SPARE_DEG = 4.0


class FitStripError(ValidationError):
    """The strip cannot be made as asked; the message says what to change."""


# ------------------------------------------------------------------ what is asked for
def _kind(kind) -> str:
    wanted = str(kind or "").strip().lower()
    if wanted not in KINDS:
        raise FitStripError("Choose the joint to test: a locking tab, pin, dowel, snap pin, ball joint, posable ball "
                            "joint or free ball joint.")
    return wanted


def _tech(technology) -> str:
    wanted = str(technology or "").strip().lower()
    if wanted not in TECHNOLOGIES:
        raise FitStripError("Say whether the printer uses filament (fdm) or resin.")
    return wanted


def top_mm(kind: str) -> float:
    """The largest clearance a joint of this kind takes: 1 mm, and 0.6 mm for a posable ball (joint_ball)."""
    return JB.CLEARANCE_MAX_MM if _kind(kind).startswith("posable") else CLEARANCE_TOP_MM


def usual_mm(kind: str, technology: str) -> float:
    """The clearance Meshwright uses today for this joint on this kind of printer, each side, mm."""
    kind, tech = _kind(kind), _tech(technology)
    if kind == "tab":
        return float(TAB.CLEARANCE_MM[tech])
    if kind.startswith("posable"):
        return float(JB.CLEARANCE_MM[tech, kind.split("_")[1]])
    return float(CON.CLEARANCE_MM[tech])


def _mm(x: float) -> str:
    return f"{x:.3f}".rstrip("0").rstrip(".") or "0"


def _window(first: float, step: float, count: int, top: float) -> list:
    """`count` values `step` apart from `first`, moved up or down so all lie in 0 to `top`."""
    first = min(max(first, 0.0), max(top - step * (count - 1), 0.0))
    return [round(first + step * i, 4) for i in range(count)]


def steps(kind, technology, centre=None, count: int = COUNT) -> list:
    """
    The clearances to try, mm each side, rising and evenly spaced round `centre` (the usual
    one for this joint and printer when None; give another for a second strip, finer or
    shifted). All lie from 0 to 1 mm (0.6 for a posable ball): a strip that would go past
    either end is moved to fit, keeping its spacing, so it has `count` steps all the same.
    """
    kind, tech = _kind(kind), _tech(technology)
    if isinstance(count, bool) or not isinstance(count, (int, np.integer)) or not COUNT_RANGE[0] <= count <= COUNT_RANGE[1]:
        raise FitStripError(f"Choose from {COUNT_RANGE[0]} to {COUNT_RANGE[1]} holes for the strip.")
    top = top_mm(kind)
    if centre is None:
        centre = usual_mm(kind, tech)
    try:
        if isinstance(centre, bool):
            raise TypeError
        centre = float(centre)
    except (TypeError, ValueError):
        raise FitStripError("The clearance to centre the strip on must be a number of millimetres.") from None
    if not np.isfinite(centre) or not 0.0 <= centre <= top:
        raise FitStripError(f"Choose a clearance from 0 to {_mm(top)} mm to centre the strip on.")
    step = STEP_MM[tech]
    return _window(centre - step * (count - 1) / 2.0, step, int(count), top)


def _checked_steps(kind: str, values) -> list:
    try:
        out = [float(v) for v in values]
    except (TypeError, ValueError):
        raise FitStripError("The steps must be a list of clearances in millimetres.") from None
    top = top_mm(kind)
    if not COUNT_RANGE[0] <= len(out) <= COUNT_RANGE[1] or any(not np.isfinite(v) or not 0.0 <= v <= top
                                                              for v in out):
        raise FitStripError(f"A strip has {COUNT_RANGE[0]} to {COUNT_RANGE[1]} holes, each with a clearance from 0 to "
                            f"{_mm(top)} mm.")
    if any(b - a <= 1e-9 for a, b in zip(out, out[1:])) or np.ptp(np.diff(out)) > 1e-6:
        raise FitStripError("The steps must rise, evenly spaced.")
    return out


# ------------------------------------------------------------------ what "fits best" means
# What to look for, written as what the person does and feels. None of it says what the joint will do.
FITS_BEST = {
    "tab": "the lowest number whose tab goes into its hole by hand, one way round only, and then does not wobble when "
           "you push it from side to side. If you feel the ridge pass on the way in, that is the click",
    "pin": "the lowest number whose pin goes into its hole by hand without a tool and then does not rattle",
    "dowel": "the lowest number whose hole takes the dowel by hand without a tool and then does not rattle",
    "snap": "the lowest number whose pin goes in with a firm push of the fingers, where you feel it click past the ridge, "
            "and then stays in without glue and does not rattle",
    "ball": "the lowest number whose ball pushes into its socket by hand, past the socket's rim, and then turns and "
            "tilts smoothly without falling out and without rattling",
    "posable_hold": "the lowest number whose ball goes into its socket by hand and then stays where you put it when you "
                    "tilt it, while your fingers can still move it",
    "posable_free": "the number whose ball goes into its socket by hand and then swings freely when you tilt and turn it, "
                    "without catching and without falling out when you shake it gently",
}


def fits_best(kind) -> str:
    """What 'fits best' means for this joint, as a phrase to finish 'Choose ...'."""
    return FITS_BEST[_kind(kind)]


# The ridge that clicks stands as far past the hole's wall at every clearance, so a looser strip does not help
# a peg that only its ridge keeps out.
RIDGE = {
    "tab": " If a tab goes in until its ridge and no further, whatever the number, the click is too strong for this "
           "printer and material: untick Click ridge on the cut, and try the strip for a pin for the gap.",
    "snap": " If a pin goes in until its ridge and no further, whatever the number, the click is too strong for this "
            "printer and material: use plain pins, with a little glue.",
}


def advice(kind, technology, steps, answer) -> dict:
    """
    What to do with the answer the person gives after trying the strip. `steps`: the strip's
    clearances (as built); `answer`: the number (1 to N) of the one that fits best, "all
    loose" (every one is too slack) or "all tight" (none goes in).

    Returns {"clearance_mm", "next_steps", "message"}.
      - An answer by number always gives that number's clearance in "clearance_mm", to be kept at once.
      - At the tight or loose end of the strip the answer may lie further on, so "next_steps" also holds the
        clearances of one more strip (overlapping this one, to compare); the number's clearance is still kept, as
        the best so far, and the message says it may be bettered. Where the strip cannot go further (0 or the
        most) there is no further strip.
      - "all loose" and "all tight" give "clearance_mm" None and "next_steps" for another strip (None where the
        strip is already at the limit); they say nothing about what was kept before, which stays as it was.
    Nothing is kept here; the service keeps the clearance, and the message says what to do.
    """
    kind = _kind(kind)
    _tech(technology)                                    # a technology that is not one is refused here too
    values = _checked_steps(kind, steps)
    n, top = len(values), top_mm(kind)
    step = round(values[1] - values[0], 4)
    word, what = NAMES[kind], FITS_BEST[kind]

    def another(first):
        return _window(first, step, n, top)

    def again(new):
        """Which numbers of the next strip repeat a clearance of this one, so the two can be compared."""
        pairs = [(j + 1, i + 1) for j, y in enumerate(new) for i, x in enumerate(values) if abs(x - y) < 1e-6]
        if not pairs:
            return ""
        mine, here = [p[0] for p in pairs], [p[1] for p in pairs]

        def listed(numbers):
            return (f"{', '.join(map(str, numbers[:-1]))} and {numbers[-1]}" if len(numbers) > 1 else str(numbers[0]))
        return (f" Numbers {listed(mine)} on it repeat numbers {listed(here)} of this strip, to compare."
                if len(pairs) > 1 else f" Number {mine[0]} on it repeats number {here[0]} of this strip, to compare.")

    said = str(answer).strip().lower() if isinstance(answer, str) else answer
    if said in ("all loose", "loose"):
        if values[0] <= 1e-9:
            return {"clearance_mm": None, "next_steps": None, "message": (
                f"Every {word} on this strip was loose, and the tightest one already has no clearance, which is as "
                "tight as Meshwright can make it. Check the printer is making sizes true (print a small cube and measure "
                "it), then print the strip again.")}
        nxt = another(values[0] - step * (n - 1))
        return {"clearance_mm": None, "next_steps": nxt, "message": (
            f"All loose means the best clearance is lower than {_mm(values[0])} mm. Print another strip with "
            f"{_mm(nxt[0])} to {_mm(nxt[-1])} mm and choose {what}.{again(nxt)}")}
    if said in ("all tight", "tight"):
        if values[-1] >= top - 1e-9:
            return {"clearance_mm": None, "next_steps": None, "message": (
                f"No {word} on this strip went in, and the loosest one is already {_mm(top)} mm each side, the most "
                "Meshwright makes. Check the printer is making sizes true (print a small cube and measure it) and that "
                f"the strip is printed as it lies in the file, then print it again.{RIDGE.get(kind, '')}")}
        nxt = another(values[-1])
        return {"clearance_mm": None, "next_steps": nxt, "message": (
            f"All tight means the best clearance is higher than {_mm(values[-1])} mm. Print another strip with "
            f"{_mm(nxt[0])} to {_mm(nxt[-1])} mm and choose {what}.{again(nxt)}{RIDGE.get(kind, '')}")}
    try:
        k = int(said) if not isinstance(said, bool) and float(said) == int(float(said)) else 0
    except (TypeError, ValueError):
        k = 0
    if not 1 <= k <= n:
        raise FitStripError(f"Say which number fits best, from 1 to {n}, or answer 'all loose' or 'all tight'.")
    best = values[k - 1]
    if k == 1 and best > 1e-9:
        nxt = another(best + step - step * (n - 1))
        return {"clearance_mm": float(best), "next_steps": nxt, "message": (
            f"Number 1 is the tightest hole, so a lower clearance than {_mm(best)} mm may fit even better. "
            f"{_mm(best)} mm is kept for now. Print another strip with {_mm(nxt[0])} to {_mm(nxt[-1])} mm "
            f"and choose {what}.{again(nxt)}")}
    if k == n and best < top - 1e-9:
        nxt = another(best - step)
        return {"clearance_mm": float(best), "next_steps": nxt, "message": (
            f"Number {n} is the loosest hole, so a higher clearance than {_mm(best)} mm may fit even better. "
            f"{_mm(best)} mm is kept for now. Print another strip with {_mm(nxt[0])} to {_mm(nxt[-1])} mm "
            f"and choose {what}.{again(nxt)}")}
    edge = ""
    if k == 1 or k == n:
        edge = (" This is the tightest Meshwright can make, so there is nothing tighter to try." if k == 1 else
                " This is the most clearance Meshwright can make, so there is nothing looser to try.")
    return {"clearance_mm": float(best), "next_steps": None, "message": (
        f"Number {k} fits best, so use {_mm(best)} mm each side for a {word} on this printer.{edge} "
        f"Fits best means {what}.")}


# ------------------------------------------------------------------ the real joint, on a plane of its own
class _Flat:
    """
    The flat plane a real cut stands its joints on (drawn_cut.Section), as far as `drawn_cut.Joint`
    asks of it: the plane z = 0 of the model, millimetres, one big face with room all round, so
    the joint is settled by the same code as in a cut and its sizes are the cut's own.
    """

    n = np.array([0.0, 0.0, 1.0])
    u = np.array([1.0, 0.0, 0.0])
    v = np.array([0.0, 1.0, 0.0])
    at = np.zeros(3)
    h0, unit = 0.0, 1.0

    def __init__(self):
        big = 500.0
        self.rings = [np.array([[-big, -big], [big, -big], [big, big], [-big, big]])]
        self.groups = CON.outline_groups(self.rings)

    def flat(self, points):
        return np.asarray(points, dtype=np.float64)[:, :2]

    def point(self, flat):
        return np.array([flat[0], flat[1], 0.0])

    def region(self, flat):
        return 0


class _Room:
    """What lies behind a cut face when there is a lot: more than any joint asks for."""

    ROOM = 1000.0

    def within(self, *_):
        return self.ROOM

    within_box = round_slot = within


def _real_joint(kind: str, tech: str, clearance: float, size: float, wall: float):
    """A drawn_cut.Joint of this kind, size and clearance, settled as a cut settles it. (joint, notes)."""
    if kind == "tab":
        width = float(size)
        thick = float(np.clip(np.round(TAB_THICK_SHARE * width * 2) / 2, *TAB.THICK_MM))
    else:
        width = thick = 0.0
    settings = D.Settings(tech, wall, {kind: clearance})
    given = {"id": "1", "kind": kind, "u": 0.0, "v": 0.0, "angle_deg": 0.0, "width_mm": width, "thick_mm": thick,
             "diameter_mm": 0.0 if kind == "tab" else float(size), "depth_mm": 0.0, "clearance_mm": float(clearance),
             "ridge": True, "flip": False}
    joint = D.Joint(_Flat(), given, settings)
    joint.settle({-1: _Room(), 1: _Room()})
    stops = [p["message"] for p in joint.problems if p["level"] == "stop"]
    if stops:
        raise FitStripError(f"A {NAMES[kind]} of {size:g} mm with {_mm(clearance)} mm of clearance cannot be made: "
                            + stops[0])
    # The real joint's remark about how far it tilts is about a cut face, which the strip does not have.
    notes = [p["message"] for p in joint.problems if p["level"] == "note"
             and not p["message"].startswith("This joint will tilt")]
    return joint, notes


# ------------------------------------------------------------------ solids
def _manifold(vertices, faces):
    import manifold3d as M

    try:
        out = M.Manifold(M.Mesh64(np.array(vertices, dtype=np.float64, order="C"),
                                  np.array(faces, dtype=np.uint64, order="C")))
        ok = out.status() == M.Error.NoError and out.num_tri() > 0      # 4.0 raises where 3.5 returns a status
    except Exception:                                                    # noqa: BLE001 - 4.0's own error type
        ok = False
    if not ok:
        raise FitStripError("A piece of the strip is not a clean closed solid, so it cannot be made. Report this, "
                            "with the joint and its size.")
    return out


def _arrays(solid):
    m = solid.to_mesh64()
    return (np.asarray(m.vert_properties, dtype=np.float64)[:, :3],
            np.asarray(m.tri_verts, dtype=np.int64).reshape(-1, 3))


def _box(x0, y0, z0, x1, y1, z1):
    import manifold3d as M

    return M.Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def _plate(width: float, height: float, thick: float):
    """A rounded rectangle plate lying on z = 0 from (0, 0)."""
    import manifold3d as M

    r = min(2.0, width / 4, height / 4)
    rect = M.CrossSection([np.array([[r, r], [width - r, r], [width - r, height - r], [r, height - r]])])
    return M.Manifold.extrude(rect.offset(r, M.JoinType.Round), thick)


def _turned(points):
    """Turned half a turn about the x axis: a rotation (not a mirror), so the faces stay as they were."""
    q = np.array(points, dtype=np.float64)
    q[:, 1] *= -1.0
    q[:, 2] *= -1.0
    return q


def text_height(technology: str, wall: float) -> float:
    """
    How tall the numbers are, mm: the least the app already engraves legibly (labels.MIN_HEIGHT_MM: 5 mm in
    filament, where a stroke is about a millimetre, 3 mm in resin), and more for a printer whose wall,
    three of its finest lines, is more than the usual 1.2 mm: a 0.6 mm nozzle draws a stroke 1.5 times as wide.
    """
    least = LAB.MIN_HEIGHT_MM[technology]
    return round(least * max(1.0, wall / 1.2), 1) if technology == "fdm" else least


def _number_shape(number: int, height: float):
    """(a manifold CrossSection of the number centred on (0, 0), its width)."""
    rings, width, _ = TM.outlines(str(number), height)
    return TM.filled(rings, "even_odd"), width


def _engraved(solid, number: int, x: float, y: float, top: float, height: float, depth: float):
    """`solid` with `number` cut into its top face (at z = top), centred on (x, y)."""
    import manifold3d as M

    shape, _ = _number_shape(number, height)
    cut = M.Manifold.extrude(shape.translate((x, y)), depth + 0.2).translate((0, 0, top - depth))
    return solid - cut


# ------------------------------------------------------------------ the pieces
class Strip(list):
    """
    The pieces of a strip, as `build` returns them: each {"name", "vertices", "faces"}, mm, flat
    on z = 0. `.notes`: what to say about printing it. `.facts`: what was built (holes, pegs, numbers,
    sizes), for the panel and for tests.
    """

    notes: list
    facts: dict


def _flat_deg(technology: str) -> float:
    """How far from its far end the ball is flattened: where its surface is steeper than the overhang limit."""
    return overhang.THRESHOLD_DEG[technology] + OVER_MARGIN_DEG


def _cone_rise(technology: str, across: float) -> float:
    """The height of a cone `across` wider each side whose underside is steeper than the overhang limit."""
    return across * float(np.tan(np.radians(overhang.THRESHOLD_DEG[technology] + 2 * OVER_MARGIN_DEG)))


# A hole, as the bar takes it: {"vertices", "faces"} in the print frame with the bar's top face at z = 0 and the hole
# below it, its (x, y) the joint's own axis; "span": its size across x and y; "drop": how far below the top
# face the point the peg's seat meets is; "depth": how far the hole goes; "clearance".
def _plain_holes(kind, tech, values, size, wall):
    """The holes, the pegs and the notes of a tab, pin, dowel, snap pin or (today's) ball joint, from the real joint."""
    holes, pegs, joints, notes = [], [], [], []
    for c in values:
        joint, said = _real_joint(kind, tech, c, size, wall)
        joints.append(joint)
        notes += [n for n in said if n not in notes]
    for joint in joints:
        points, faces = joint.solid(hole=1)
        turned = _turned(points)
        lo, hi = turned[:, :2].min(axis=0), turned[:, :2].max(axis=0)
        drop = 0.0
        if kind == "ball":
            # The ball's middle is `below` under the socket's mouth, on its axis.
            drop = joint.ball["socket_depth"] - (joint.diameter / 2 + joint.clearance)
        holes.append({"vertices": turned, "faces": faces, "span": hi - lo, "centre": (hi + lo) / 2, "drop": drop,
                      "depth": float(points[:, 2].max()), "clearance": joint.clearance})
        pegs.append(joint.solid())
    return holes, pegs, joints, notes


def _foot(points) -> np.ndarray:
    """The points of a peg's foot (on the cut face, z = 0 of its own frame)."""
    return points[np.abs(points[:, 2]) < 1e-9]


def _peg_on_plate(points, faces, number, wall: float, th: float, te: float):
    """
    A peg standing on a plate that is its handle: the real peg as it stands on its cut face, on a flat plate
    of its own with room round it to hold and, where pegs differ, its number cut into the plate beside it,
    clear of the foot by a wall. Returns (the solid with its lowest point at z = 0, the seat: where the real
    peg's cut face is on the plate (x, y, z)).
    """
    import manifold3d as M
    from scipy.spatial import ConvexHull

    foot = _foot(points)
    lo, hi = foot[:, :2].min(axis=0), foot[:, :2].max(axis=0)
    fx, fy = hi - lo
    m = max(HANDLE_MARGIN_MM, wall)
    plate = max(PLATE_MM, round(te + wall + 0.5, 1))
    tw = _number_shape(number, th)[1] if number else 0.0
    width = max(m + fx + m + ((tw + m) if number else 0.0), 14.0)
    height = max(fy + 2 * m, (th + 2 * m) if number else 0.0, 12.0)
    at = np.array([m + fx / 2, height / 2])
    peg = _manifold(points - np.array([*((lo + hi) / 2), 0.0]) + np.array([*at, plate]), faces)
    # The peg's foot lies in the plate's top face. A short stub of the foot's own outline goes down into the
    # plate, so the two are joined by volume and not only by a face they share.
    ring = foot[:, :2] - (lo + hi) / 2 + at
    stub = M.Manifold.extrude(M.CrossSection([ring[ConvexHull(ring).vertices]]), 0.5).translate((0, 0, plate - 0.5))
    made = _plate(width, height, plate) + peg + stub
    if number:
        made = _engraved(made, number, width - m - tw / 2, height / 2, plate, th, te)
    return made, np.array([*at, plate])


def _ball_flat(radius: float, technology: str) -> float:
    """How much of its far end the ball loses to the bed: R (1 - cos a), a being `_flat_deg`."""
    return radius * (1.0 - float(np.cos(np.radians(_flat_deg(technology)))))


def _flat_note(ball: float, grip: float, clearance: float, technology: str):
    """
    None if the ball's flat end is further round the ball than the socket's rim reaches, with the ball turned as
    far as the design turns it; otherwise a sentence about it. The rim touches the ball `mouth` degrees from its
    neck axis, and that moves round the ball by the tilt.
    """
    R = ball / 2
    mouth = float(np.degrees(np.arcsin((R - grip / 2) / (R + clearance))))
    if mouth + DESIGN_TILT_DEG + TILT_SPARE_DEG <= 180.0 - _flat_deg(technology):
        return None
    return ("The flat on the ball's far end, which lets it print without supports, comes near the socket's rim when "
            "the ball is tilted a long way: judge the fit by how it moves, not with the ball tilted right over.")


def _ball_peg(kind, tech, values, size, plans):
    """
    The one ball peg of a ball joint, the same at every clearance, as a closed solid standing ball down on z = 0
    with a knob above. Returns (solid, the seat: the ball's middle, a note or None). The ball and its neck are
    the real ones: today's ball from `connectors.ball_profiles` turned by `connectors.revolved`; the full-motion
    ball from `joint_ball._arc` and `_lathe`, the functions its own peg is made with.
    """
    if kind == "ball":
        profiles = [CON.ball_profiles(size, c, tech) for c in values]
        R = size / 2
        rel = [np.array([(r, h - (f["height"] - R)) for r, h in male[1:]]) for male, _, f in profiles]
        if any(not np.allclose(rel[0], other, atol=1e-9) for other in rel[1:]):
            raise FitStripError("The ball is not the same at every clearance, so one peg cannot stand for them all. "
                                "Report this, with the joint and its size.")
        below = max(f["socket_depth"] - (R + c) for (_, _, f), c in zip(profiles, values))
        neck = float(rel[0][0][0])
        rise = _cone_rise(tech, KNOB_RADIUS_MM - neck)
        centre = KNOB_HEIGHT_MM + rise + below + HANDLE_CLEAR_MM          # the ball's middle, from the knob's end
        profile = [(KNOB_RADIUS_MM, 0.0), (KNOB_RADIUS_MM, KNOB_HEIGHT_MM), (neck, KNOB_HEIGHT_MM + rise)]
        profile += [(float(r), float(centre + h)) for r, h in rel[0]]
        n = np.array([0.0, 0.0, -1.0])
        top = centre + R + 10.0
        points, faces, ring = CON.revolved(profile, np.array([0.0, 0.0, top]), n, np.array([1.0, 0.0, 0.0]),
                                           np.array([0.0, 1.0, 0.0]), 0, False)
        fan = np.column_stack([np.full(len(ring) - 2, ring[0]), ring[1:-1], ring[2:]])
        faces = np.vstack([faces, CON.orient(points, fan, np.broadcast_to(-n, (len(fan), 3)))])
        seat, grip = np.array([0.0, 0.0, top - centre]), CON.BALL_GRIP_MM[tech]
    else:
        first = plans[0]
        R, w, sections = first["diameter_mm"] / 2, first["neck_mm"] / 2, first["sections"]
        if any(abs(p["diameter_mm"] - first["diameter_mm"]) > 1e-9 or abs(p["neck_mm"] - first["neck_mm"]) > 1e-9
               for p in plans[1:]):
            raise FitStripError("The ball is not the same at every clearance, so one peg cannot stand for them all. "
                                "Report this, with the joint and its size.")
        arc = JB._arc(R, float(np.arcsin(w / R)), np.pi, sections, False)
        z_neck = min(-(max(p["height_mm"] for p in plans) + HANDLE_CLEAR_MM), float(arc[0][1]) - 1.0)
        z_cone = z_neck - _cone_rise(tech, KNOB_RADIUS_MM - w)
        z_end = z_cone - KNOB_HEIGHT_MM
        profile = np.vstack([[[0.0, z_end], [KNOB_RADIUS_MM, z_end], [KNOB_RADIUS_MM, z_cone], [w, z_neck]], arc])
        points, faces, _ = JB._lathe(profile, [JB.NECK] * (len(profile) - 1), sections, False)
        # In the frame the joint is planned in, the ball is above the neck. Turned half a turn it is below it:
        # as it prints, and as it goes into a socket from above.
        points, seat, grip = _turned(points), np.zeros(3), JB.GRIP_MM[tech]
    low = float(points[:, 2].min())
    flat = _ball_flat(R, tech)
    solid = _manifold(points, faces) ^ _box(-100, -100, low + flat, 100, 100, low + 1000.0)
    shift = np.array([0.0, 0.0, -(low + flat)])
    return solid.translate(tuple(shift)), seat + shift, _flat_note(size, grip, min(values), tech)


def _posable_holes(kind, tech, values, size, wall):
    """
    The sockets of a full-motion ball joint: the real joint planned (`joint_ball.plan`) on a round limb twice
    the ball's width with plenty of material behind it, and its socket solid (`joint_ball._tools`) as the bar
    is cut with it, the bar's top at the plane the limb is cut on. Returns (holes, plans).
    """
    import trimesh

    fit = kind.split("_")[1]
    angle = np.linspace(0, 2 * np.pi, 96, endpoint=False)
    ring = np.column_stack([size * np.cos(angle), size * np.sin(angle)])
    roomy = lambda point, radius: 1000.0                                      # noqa: E731 - a lot of material behind
    plans, holes = [], []
    for c in values:
        try:
            plans.append(JB.plan([ring], (roomy, roomy), tech, fit, ball_mm=size, clearance_mm=c, wall=wall))
        except JB.JointError as why:
            raise FitStripError(str(why)) from why
    for joint in plans:
        v, f, _ = JB._tools(joint)["socket"]
        h, Rs = joint["height_mm"], joint["socket_radius_mm"]
        # Where the opening meets the top face: the bar needs a wall round that as well as round the socket.
        cut = trimesh.Trimesh(v, f, process=False).section(plane_origin=[0, 0, -h], plane_normal=[0, 0, 1])
        reach = max(Rs, float(np.linalg.norm(cut.vertices[:, :2], axis=1).max()) if cut is not None else 0.0)
        # Turned half a turn (the socket opens upwards), and measured from the top face: the ball's middle is h below it.
        points = _turned(v) - np.array([0.0, 0.0, h])
        holes.append({"vertices": points, "faces": f, "span": np.array([2 * reach, 2 * reach]), "centre": np.zeros(2),
                      "drop": h, "depth": h + Rs, "clearance": joint["clearance_mm"]})
    return holes, plans


def _bar(holes, wall: float, th: float, te: float):
    """
    The bar: a box with a hole for each of `holes` in a row, and under them each one's number cut into the top
    face, a wall clear of the hole. Returns (solid, rows, (x, y, z size)).
    """
    sx, sy = (max(float(h["span"][i]) for h in holes) for i in (0, 1))
    top = max(h["depth"] for h in holes) + wall                  # a wall of bar under the deepest hole
    length, width = wall + len(holes) * (sx + wall), 3 * wall + th + sy
    bar = _box(0, 0, 0, length, width, top)
    rows = []
    for i, h in enumerate(holes):
        cx, cy = wall + sx / 2 + i * (sx + wall), 2 * wall + th + sy / 2
        shift = np.array([cx - h["centre"][0], cy - h["centre"][1], top])
        bar = bar - _manifold(h["vertices"] + shift, h["faces"])
        rows.append({"number": i + 1, "clearance_mm": h["clearance"], "seat": [float(shift[0]), float(shift[1]),
                                                                              float(top - h["drop"])],
                     "span_mm": [float(x) for x in h["span"]], "depth_mm": float(h["depth"]),
                     "number_at": [float(cx), float(wall + th / 2)]})
    for row in rows:
        bar = _engraved(bar, row["number"], row["number_at"][0], row["number_at"][1], top, th, te)
    return bar, rows, (length, width, top)


def _same(a, b, tol: float = 1e-9) -> bool:
    return a.shape == b.shape and bool(np.allclose(a, b, atol=tol))


# ------------------------------------------------------------------ laying out
def _shelves(sizes, first_width: float):
    """
    Where pieces of the given (x, y) sizes go: the first (the bar) at the corner, the rest in rows under it no
    wider than it, GAP_MM apart. Returns each piece's corner (x, y).
    """
    where = [(0.0, 0.0)]
    y = sizes[0][1] + GAP_MM
    x, row = 0.0, 0.0
    for sx, sy in sizes[1:]:
        if x > 0 and x + sx > max(first_width, sx):
            x, y, row = 0.0, y + row + GAP_MM, 0.0
        where.append((x, y))
        x, row = x + sx + GAP_MM, max(row, sy)
    return where


def _clean(vertices, faces, name: str):
    """A piece, checked: closed, wound one way, outward, one solid; else FitStripError."""
    import trimesh

    mesh = trimesh.Trimesh(vertices, faces, process=False)
    if (not mesh.is_watertight or not mesh.is_winding_consistent or mesh.volume <= 0
            or len(mesh.split(only_watertight=False)) != 1):
        raise FitStripError(f"The {name} could not be made as one closed solid. Report this, with the joint, "
                            "its size and the clearances.")
    return mesh


def _ball_note() -> str:
    return ("The ball is printed ball down, with a small flat at its far end where it meets the bed, so that it needs "
            "no supports. The socket's rim does not reach that end of the ball.")


def build(kind, technology, steps, *, wall, size=None) -> "Strip":
    """
    The strip: the loose pieces to print, each {"name", "vertices", "faces"} in mm, flat on z = 0 and apart.
    A bar with one hole for each of `steps` (the clearances, mm each side, from `steps()`), each hole's number
    cut into the bar beside it; and the peg to try in them: one peg with a handle where it is the same at
    every clearance, or one for each, numbered, where it differs (a ridge or a taper depends on the
    clearance). `wall`: the printer's wall, mm (three of its finest lines, 1 mm at least). `size`: the joint's
    size in mm, SIZE_MM[kind] by default: a tab's width, otherwise a diameter.

    The joint is the real one (see the notes at the top of this module). Returns a `Strip`, a list of pieces
    with `.notes` (sentences about printing it) and `.facts`.
    """
    kind, tech = _kind(kind), _tech(technology)
    values = _checked_steps(kind, steps)
    try:
        wall = float(wall)
        size = SIZE_MM[kind] if size in (None, "") else float(size)
    except (TypeError, ValueError):
        raise FitStripError("The wall and the joint's size must be numbers of millimetres.") from None
    if not np.isfinite(wall) or not 0.4 <= wall <= 5.0:
        raise FitStripError("Choose a wall from 0.4 to 5 mm: the least the printer makes, three of its lines.")
    if not np.isfinite(size):
        raise FitStripError("The joint's size must be a number of millimetres.")
    th, te = text_height(tech, wall), LAB.DEPTH_MM[tech]
    notes = ["Print every piece as it lies in the file. Nothing needs supports.",
             "The bar prints with its holes opening upwards. The pegs stand on their handles, the way a real peg stands "
             "on the cut face of a part lying on the bed."]

    pegs = []                                   # (solid, name, number or None, seat, turned to go in)
    if kind.startswith("posable"):
        holes, plans = _posable_holes(kind, tech, values, size, wall)
        solid, seat, said = _ball_peg(kind, tech, values, size, plans)
        pegs.append((solid, "Peg", None, seat, False))
        notes += [_ball_note()] + ([said] if said else [])
    else:
        holes, drawn, joints, said = _plain_holes(kind, tech, values, size, wall)
        notes += said
        if kind == "ball":
            solid, seat, ball_said = _ball_peg(kind, tech, values, size, None)
            pegs.append((solid, "Peg", None, seat, False))
            notes += [_ball_note()] + ([ball_said] if ball_said else [])
        elif kind == "dowel":
            points, faces = drawn[0]
            pegs.append((_manifold(points - np.array([0.0, 0.0, points[:, 2].min()]), faces), "Dowel", None,
                         np.array([0.0, 0.0, float(joints[0].depth)]), True))
            notes.append("The dowel's other half is its handle: push it in as far as it goes.")
        elif all(_same(drawn[0][0], p[0]) and _same(drawn[0][1], p[1]) for p in drawn[1:]):
            solid, seat = _peg_on_plate(*drawn[0], None, wall, th, te)
            pegs.append((solid, "Peg", None, seat, True))
        else:
            for i, (points, faces) in enumerate(drawn):
                solid, seat = _peg_on_plate(points, faces, i + 1, wall, th, te)
                pegs.append((solid, f"Peg {i + 1}", i + 1, seat, True))
            notes.append("Each peg has its own number, because its ridge or its taper depends on the clearance: try peg 1 "
                         "in hole 1, peg 2 in hole 2, and so on. Turn a peg over and push it in with its handle up.")
    if len(pegs) == 1:
        notes.append("There is one peg for all the holes: try it in each hole, starting with number 1.")

    bar, rows, (length, width, top) = _bar(holes, wall, th, te)
    # Laid out: the bar first, the pegs in rows under it, each flat on z = 0.
    solids = [(f"Holes 1 to {len(values)}", bar)] + [(name, s) for s, name, *_ in pegs]
    lows = [np.reshape(s.bounding_box(), (2, 3))[0] for _, s in solids]
    highs = [np.reshape(s.bounding_box(), (2, 3))[1] for _, s in solids]
    places = _shelves([(hi[0] - lo[0], hi[1] - lo[1]) for lo, hi in zip(lows, highs)], highs[0][0] - lows[0][0])
    out, moves = Strip(), []
    for (name, s), lo, (x, y) in zip(solids, lows, places):
        move = np.array([x - lo[0], y - lo[1], -lo[2]])
        moves.append(move)
        v, f = _arrays(s.translate(tuple(move)))
        _clean(v, f, name.lower())
        out.append({"name": name, "vertices": v, "faces": f})
    for row in rows:
        row["seat"] = (np.array(row["seat"]) + moves[0]).tolist()
        row["number_at"] = (np.array(row["number_at"]) + moves[0][:2]).tolist()
    peg_rows = [{"piece": k + 1, "name": name, "number": number, "seat": (seat + moves[k + 1]).tolist(), "turn": turn}
                for k, (_, name, number, seat, turn) in enumerate(pegs)]
    out.notes = notes
    out.facts = {"kind": kind, "technology": tech, "steps": values, "size_mm": size, "wall_mm": wall, "holes": rows,
                 "pegs": peg_rows, "number_height_mm": th, "number_depth_mm": te,
                 "bar_mm": [float(length), float(width), float(top)],
                 "extent_mm": [float(x) for x in np.ptp(np.vstack([p["vertices"] for p in out]), axis=0)]}
    return out


def seated(strip, number: int):
    """
    The peg that goes with hole `number` (1 to N) as it sits in it: (vertices, faces), for drawing and for
    measuring the fit. A peg standing on its handle is turned over to go in, as it is by hand; a ball goes in as it
    prints.
    """
    facts = strip.facts
    row = next(h for h in facts["holes"] if h["number"] == number)
    peg = next((p for p in facts["pegs"] if p["number"] == number), facts["pegs"][0])
    piece = strip[peg["piece"]]
    rel = piece["vertices"] - np.array(peg["seat"])
    return (_turned(rel) if peg["turn"] else rel) + np.array(row["seat"]), piece["faces"]


def summary(strip, technology: str, nozzle_mm: float = 0.4, layer_mm: float = 0.2) -> dict:
    """The strip's size (mm), volume (cm3) and the app's own estimate (engine/cost.py) of printing it."""
    import trimesh

    from engine import cost as COST

    tech = _tech(technology)
    mesh = trimesh.util.concatenate([trimesh.Trimesh(p["vertices"], p["faces"], process=False) for p in strip])
    out = {"size_mm": [round(float(x), 1) for x in np.ptp(mesh.vertices, axis=0)],
           "volume_cm3": round(float(mesh.volume) / 1000.0, 3), "pieces": len(strip)}
    try:
        found = COST.estimate(mesh, technology=tech, nozzle_mm=nozzle_mm, layer_mm=layer_mm)
        out["estimate"] = {k: found[k] for k in ("grams", "duration", "seconds", "layers") if k in found}
    except COST.NotEstimable:
        out["estimate"] = None
    return out
