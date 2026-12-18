"""
Draw cuts (docs/design/PART_CUTTING.md, stage 1): cuts drawn on the model as lines, each
with joints placed by the engine or by hand, shown before anything changes, then made
together in one step that one Undo takes back. The geometry is engine/drawn_cut.py; here
what the window sends is checked, what was worked out is kept between two previews, and
the parts are put in the history.

**The preview is quick because it is kept.** Moving one cut's plane works out that cut's
section again and nothing else's; moving a joint works out only that cut's joints. What is
kept is for the step on screen only, and goes when the model changes.
"""
from __future__ import annotations

import copy
import json
import os
import weakref

import numpy as np
import trimesh

from engine.validation import ValidationError

MAX_DRAWN = 24                   # cuts made together; more can be drawn on the parts afterwards
MAX_KEPT = 200                   # cuts in a file: those of a whole list, ticked or not
MAX_JOINTS = 24                  # placed by hand on one cut
MODES = ("auto", "hand")
SCOPES = ("limb", "main", "all")        # one limb; everything but small bits (engine/cut_main.py); everything
SMALL_MM = 20.0                  # a model less than this across is said to be small, as a file in metres read as mm is
JOINTS = ("none", "tab", "pin", "dowel", "snap", "ball", "posable")
FITS = ("hold", "free")          # Poseable, Free
# make_cuts measures how far its posable balls tilt up to this many faces to look at (faces times
# balls): about a second a ball on a million faces. Past it, check_motion measures one when asked.
TILT_FACES = 4_000_000
NUMBERS = ("u", "v", "angle_deg", "width_mm", "thick_mm", "diameter_mm", "depth_mm")


CHOOSE = "choose no join, a locking tab, pins, dowels, snap pins, a ball joint or a posable ball"


NO_CREASE = ("Follow the crease is not available: it was not reliable enough. The cut goes through the points where you "
             "clicked them.")


class DrawCutError(ValidationError):
    """The cuts cannot be made as asked; the message says what to change."""


class DrawCutMixin:
    """MeshService: cuts drawn on the model, shown first, then made together."""

    _draw_cache = None
    _made_recipe = None          # (a weak reference to the step make_cuts left, its cuts as a recipe)

    # ------------------------------------------------------------------ what is asked for
    def _drawn(self, cuts, most: int = MAX_DRAWN) -> list:
        """The cuts as sent, checked: each with an id, a name, a unit normal, a point, a scope and its joint."""
        from engine import cut as CUT

        if not isinstance(cuts, (list, tuple)):
            raise DrawCutError("The cuts need to be a list.")
        if len(cuts) > most > MAX_DRAWN:
            raise DrawCutError(f"A file holds at most {most} cuts, and this is {len(cuts)}.")
        if len(cuts) > most:
            raise DrawCutError(f"Make at most {MAX_DRAWN} cuts at once: make these first, then draw the rest on the "
                               "parts.")
        out = []
        for k, c in enumerate(cuts):
            if not isinstance(c, dict):
                raise DrawCutError("Each cut needs a normal and a point.")
            name = " ".join(str(c.get("name") or f"Cut {k + 1}").split())[:40] or f"Cut {k + 1}"
            loop = self._loop_points(c["loop"], f"{name}: ") if c.get("loop") is not None else None
            for key in ("normal", "at"):
                if isinstance(c.get(key), (list, tuple)) and any(isinstance(x, bool) for x in c[key]):
                    raise DrawCutError(f"{name}: {key} needs to be three numbers.")
            # A loop says both itself, so an assistant can leave them out (_curved works them out).
            try:
                n = None if loop and c.get("normal") is None else CUT._unit(c.get("normal"))
            except (CUT.CutError, TypeError, ValueError):
                raise DrawCutError(f"{name}: the cut needs a direction, three numbers.")
            at = self._point(c.get("at"), f"{name}: at")
            if at is None and not loop:
                raise DrawCutError(f"{name}: the cut needs a point on the model.")
            scope = str(c.get("scope") or "limb").lower()
            if scope not in SCOPES:
                raise DrawCutError(f"{name}: choose whether it cuts this limb only (limb), the whole model but not small bits "
                                   "(main), or the whole model (all).")
            if loop and scope != "limb":
                raise DrawCutError(f"{name}: a loop cuts the one limb it goes round. Draw a line to cut the whole model.")
            out.append({"id": str(c.get("id") if c.get("id") is not None else f"c{k + 1}"), "name": name, "normal": n,
                        "at": at, "scope": scope, "joint": self._drawn_joint(name, c.get("joint")),
                        **({"loop": loop} if loop else {})})
        ids = [c["id"] for c in out]
        if len(set(ids)) != len(ids):
            raise DrawCutError("Two cuts have the same id.")
        return out

    def _loop_points(self, points, where: str = "") -> list:
        """A loop's points as sent, checked: lists of three numbers."""
        from engine.curved_face import POINTS

        if not isinstance(points, (list, tuple)):
            raise DrawCutError(f"{where}The loop needs to be a list of points.")
        if len(points) < POINTS[0]:
            raise DrawCutError(f"{where}A loop needs at least {POINTS[0]} points round the limb. Click a few more.")
        if len(points) > POINTS[1]:
            raise DrawCutError(f"{where}A loop takes at most {POINTS[1]} points. Remove some.")
        out = []
        for k, p in enumerate(points):
            if p is None or (isinstance(p, (list, tuple)) and (not len(p) or any(isinstance(x, bool) for x in p))):
                raise DrawCutError(f"{where}Point {k + 1} of the loop needs to be three numbers.")
            out.append(self._point(p, f"{where}Point {k + 1} of the loop").tolist())
        return out

    @staticmethod
    def _drawn_joint(name, joint) -> dict:
        joint = {} if joint is None else joint
        if not isinstance(joint, dict):
            raise DrawCutError(f"{name}: {CHOOSE}.")
        mode, kind = str(joint.get("mode") or "auto").lower(), str(joint.get("kind") or "none").lower()
        if mode not in MODES:
            raise DrawCutError(f"{name}: its joints are placed either by Meshwright or by hand.")
        if mode == "auto":
            if kind not in JOINTS:
                raise DrawCutError(f"{name}: {CHOOSE}.")
            if kind == "posable":
                return {"mode": mode, "kind": kind, "fit": DrawCutMixin._drawn_fit(name, joint)}
            return {"mode": mode, "kind": kind}
        given = joint.get("items")
        given = [] if given is None else given
        if not isinstance(given, (list, tuple)):
            raise DrawCutError(f"{name}: joints placed by hand need to be a list.")
        if len(given) > MAX_JOINTS:
            raise DrawCutError(f"{name}: place at most {MAX_JOINTS} joints on one cut.")
        items = []
        for i, raw in enumerate(given):
            if not isinstance(raw, dict) or str(raw.get("kind") or "").lower() not in JOINTS[1:]:
                raise DrawCutError(f"{name}: each joint is a locking tab, a pin, a dowel, a snap pin, a ball joint or a "
                                   "posable ball.")
            item = {"id": str(raw.get("id") if raw.get("id") is not None else f"j{i + 1}"),
                    "kind": str(raw["kind"]).lower()}
            for key in NUMBERS + ("clearance_mm",):
                value = raw.get(key)
                if value is None or value == "":
                    item[key] = None if key == "clearance_mm" else 0.0
                    continue
                try:
                    value = float(value)
                except (TypeError, ValueError, OverflowError):
                    value = float("nan")
                if not np.isfinite(value) or abs(value) > 1e6 or isinstance(raw.get(key), bool):
                    raise DrawCutError(f"{name}: a joint's place and sizes need to be numbers, in millimetres.")
                item[key] = value
            item["ridge"] = True if raw.get("ridge") is None else bool(raw["ridge"])
            item["flip"] = bool(raw.get("flip"))
            if item["kind"] == "posable":
                # Only what applies to it, so nothing else it was sent with makes it a different joint.
                item = {"id": item["id"], "kind": "posable", "fit": DrawCutMixin._drawn_fit(name, raw),
                        "flip": None if raw.get("flip") is None else bool(raw["flip"]),
                        "placed": bool(raw.get("placed")),
                        **{key: item[key] for key in ("u", "v", "diameter_mm", "clearance_mm")}}
            items.append(item)
        if len({i["id"] for i in items}) != len(items):
            raise DrawCutError(f"{name}: two joints have the same id.")
        return {"mode": mode, "kind": "none", "items": items}

    @staticmethod
    def _drawn_fit(name, joint) -> str:
        fit = str(joint.get("fit") or FITS[0]).lower()
        if fit not in FITS:
            raise DrawCutError(f"{name}: a posable ball is either Poseable, to hold a pose, or Free.")
        return fit

    def _joint_settings(self, printer_id: str = ""):
        """
        What joints are made for: the printer's kind and the wall it can make, as today's joins
        (`_connector_spec`), and each kind's clearance: the one remembered for that printer, or the
        usual one for its kind. `printer_id`: the one chosen in the window. Empty: the one last used
        with this model, which a printer only just picked from the list is not yet.
        """
        from engine import connectors as CON
        from engine import drawn_cut as D
        from engine import joint_tab as TAB
        from engine import my_printers
        from engine import posable as POSE
        from engine import printers as P

        asked = str(printer_id or "")[:120]
        printer = asked or getattr(self, "_panel_printer", "") or ""
        profile = P.profile(printer_id=printer)
        if asked and not profile.get("id"):              # joints for some other printer would not fit, unseen
            raise DrawCutError("That printer is not in Meshwright's list. Choose it in Print check (list_printers "
                               "for AI assistants), or leave the printer empty to use the one chosen there.")
        tech = profile["technology"]
        kept = getattr(my_printers, "joint_clearance", None)
        clearance = {}
        for kind in D.KINDS + POSE.CLEARANCE_KINDS:
            usual = POSE.usual_clearance(kind, tech) if kind in POSE.CLEARANCE_KINDS else \
                (TAB.CLEARANCE_MM if kind == "tab" else CON.CLEARANCE_MM).get(tech, 0.2)
            mine = kept(printer, kind) if kept is not None else None
            clearance[kind] = float(usual if mine is None else mine)
        # Three of the printer's finest lines round a hole, and never under 1 mm.
        return D.Settings(tech, round(max(1.0, float(profile["min_feature_mm"]) * 3), 3), clearance)

    # ------------------------------------------------------------------ what is worked out, and kept
    def _draw_kept(self, st) -> dict:
        """What is kept for the step on screen; anything kept for another goes."""
        from engine import drawn_cut as D

        kept = self._draw_cache
        if kept is None or kept["state"] is not st:
            rows = self._parts(st)[0]
            groups = np.zeros(len(st.mesh.faces), dtype=np.int64)
            for i, mine in enumerate(rows):
                groups[mine] = i
            kept = {"state": st, "model": D.Model(st.mesh.vertices, st.mesh.faces), "groups": groups, "sections": {},
                    "plans": {}, "meets": {}, "separated": None, "wider": {}, "curves": {}, "fine": None, "smooth": set(),
                    "ways": {}}
            self._draw_cache = kept
        return kept

    def _planned(self, st, cuts, unit: float, printer_id: str = "") -> dict:
        """
        Every cut worked out on the model as it is: {"rows": for each cut, as listed, its section, its
        plan and its problems; "order": the cuts that can be made, in the order they are taken;
        "separated", "plans", "parts"}. Nothing is changed. Each step is read back from the last
        call where nothing it depends on has changed.
        """
        from engine import cut as CUT
        from engine import drawn_cut as D
        from engine import posable as POSE

        kept, settings = self._draw_kept(st), self._joint_settings(printer_id)
        sections, plans, meets = {}, {}, {}
        curves = [self._curved(kept, c, unit) if c.get("loop") else None for c in cuts]
        model, uv, groups, which = self._fine_model(st, kept, curves)
        rows = []
        for c, curve in zip(cuts, curves):
            if isinstance(curve, dict):                  # no cut can be made of this loop: its problem says why
                rows.append({"cut": dict(c, normal=self._up(c["normal"]), at=self._middle(c)), "key": ("loop", c["id"]),
                             "section": None, "plan": D.Plan(), "problems": [curve]})
                continue
            if curve is not None:
                c = dict(c, normal=curve.n, at=curve.at)
            # (rounded: the window gives a direction back a hair off)
            key = (tuple(np.round(c["normal"], 12).tolist()), tuple(c["at"].tolist()), c["scope"], unit, *which)
            if curve is not None:
                key = (*key, tuple(map(tuple, curve.loop.tolist())))
            if key not in kept["sections"]:
                try:
                    kept["sections"][key] = D.Section(model, c["normal"], c["at"], c["scope"], unit, curve)
                except CUT.CutError as why:
                    code = "misses" if isinstance(why, CUT.Misses) else "open" if isinstance(why, CUT.OpenAtCut) \
                        else getattr(why, "code", "other")
                    kept["sections"][key] = D.problem(code, str(why))
            found = sections[key] = kept["sections"][key]
            ok = isinstance(found, D.Section)
            rows.append({"cut": c, "key": key, "section": found if ok else None, "plan": D.Plan(),
                         "problems": [] if ok else [found]})
            if curve is not None and ok:
                rows[-1]["problems"] += [D.problem("loop", note, level="note") for note in found.notes]

        # Cuts that meet inside the model: said on both, and neither is counted on.
        usable = [i for i, r in enumerate(rows) if r["section"] is not None]
        crossing = set()
        for a, i in enumerate(usable):
            for j in usable[a + 1:]:
                pair = frozenset((rows[i]["key"], rows[j]["key"]))
                if len(pair) == 1:
                    how = "close"
                else:
                    how = kept["meets"].get(pair, "?")
                    if how == "?":
                        how = D.meet(rows[i]["section"], rows[j]["section"])
                    meets[pair] = how
                if how is None:
                    continue
                crossing |= {i, j}
                for one, two in ((i, j), (j, i)):
                    name = rows[two]["cut"]["name"]
                    rows[one]["problems"].append(D.problem("cuts_cross", (
                        f"This cut crosses {name} inside the model. Move one of them, or make one first and then draw "
                        "the other on the parts." if how == "cross" else
                        f"This cut is too close to {name}: nothing would be left between them. Move them apart, or "
                        "remove one.")))
        good = sorted((i for i in usable if i not in crossing), key=lambda i: D.canonical(rows[i]["cut"]))

        # All the cuts at once: what they leave.
        parts, separated = int(kept["groups"].max()) + 1, None
        if good:
            key = tuple(rows[i]["key"] for i in good)
            if kept["separated"] is None or kept["separated"][0] != key:
                kept["separated"] = (key, D.Separated(model, [rows[i]["section"] for i in good], uv,
                                                        groups))
                kept["wider"], kept["ways"] = {}, {}
            separated = kept["separated"][1]

        # The joints of each, with the faces the others will leave behind it.
        for i in usable:
            r, joint = rows[i], rows[i]["cut"]["joint"]
            others = [j for j in good if j != i and r["section"].over(rows[j]["section"].cap)]
            key = (r["key"], json.dumps(joint, sort_keys=True), settings.key(),
                   frozenset(rows[j]["key"] for j in others))
            wider = None
            if self._side_open(joint) and i in good and r["section"].surface is None:
                # Which part is the wider beside the cut depends on what the other cuts take away.
                side = kept["wider"].get(r["key"])
                if side is None:
                    side = kept["wider"][r["key"]] = POSE.wider_above(separated, good.index(i))
                key, wider = (*key, side), (lambda side=side: side)
            if key not in kept["plans"]:
                kept["plans"][key] = D.plan(r["section"], joint, [rows[j]["section"] for j in others], settings, wider)
            r["plan"] = plans[key] = kept["plans"][key]
            r["problems"] = r["problems"] + r["plan"].said
        for a, i in enumerate(good):
            for j in good[a + 1:]:
                for one, two in D.holes_meet(rows[i]["plan"], rows[j]["plan"], settings.wall):
                    for mine, joint, other in ((i, one, j), (j, two, i)):
                        name = rows[other]["cut"]["name"]
                        rows[mine]["problems"].append(D.problem("posable_room", (
                            f"This posable ball runs into the joint of {name} inside the model. Move the cuts apart, or "
                            "choose a smaller ball."), joint.id) if joint.kind == POSE.KIND else D.problem(
                            "joint_overlap", f"The hole for this {joint.word} runs into a hole of {name} inside the "
                            "model. Make one of them shorter, or move it.", joint.id))
                for mine, other in ((i, j), (j, i)):
                    for joint in D.through_pads(rows[mine]["plan"], rows[other], settings.wall):
                        rows[mine]["problems"].append(D.problem("pin_deep", (
                            f"There is not enough material between this {joint.word} and {rows[other]['cut']['name']}. Make "
                            "it shorter, or move one of the cuts."), joint.id))

        if good:
            parts = separated.count()
            overlapping = separated.overlapping()
            for k in overlapping:
                rows[good[k]]["problems"].append(D.problem("still_joined", (
                    "This model is in pieces that overlap, and one of them reaches into both sides of this cut, so "
                    "the part would not come off. Move the cut clear of where the pieces overlap, or add another cut "
                    "there. Or join the pieces first with Make printable.")))
            for k in set(separated.still_joined()) - set(overlapping):
                rows[good[k]]["problems"].append(D.problem("still_joined", "This part is still joined somewhere else. "
                                                                           "Add another cut there."))
            edges = separated.edges()
            loose = [k for k in range(len(good)) if k not in separated.still_joined()]
            for k in loose:
                r = rows[good[k]]
                if r["section"].surface is not None:
                    reach = max((j.reach() for j in r["plan"].joints if j.ok), default=0.0)
                    if (k, reach) not in kept["ways"]:
                        kept["ways"][k, reach] = D.way_out(separated, k, reach)
                    if not kept["ways"][k, reach]:
                        r["problems"].append(D.problem("no_way_out", (
                            "Something on the model is in the way of pulling this part straight out of its cut. Move the "
                            "points of the loop clear of it, or try two cuts.")))
            try:
                D.arrange(len(separated.cells), edges, [rows[i]["section"].n for i in good],
                          D.gaps_for([rows[i]["plan"] for i in good], CUT.GAP_MM) / unit,
                          jointed={k for k, i in enumerate(good) if rows[i]["plan"].joints},
                          names=[rows[i]["cut"]["name"] for i in good])
            except D.HeldPart as why:
                for k in why.cuts:
                    rows[good[k]]["problems"].append(D.problem("other", str(why)))
        # Only what this call used is kept: a plane being dragged would fill the memory.
        kept.update(sections=sections, plans=plans, meets=meets)
        kept["curves"] = {k: kept["curves"][k] for k in {(id_, unit) for id_ in self._loop_keys(cuts)} if k in kept["curves"]}
        return {"rows": rows, "order": good, "separated": separated, "parts": parts, "settings": settings, "model": model,
                "uv": uv, "groups": groups}

    # ------------------------------------------------------------------ curved cuts
    @staticmethod
    def _loop_key(loop, normal, at):
        return (tuple(map(tuple, loop)), None if normal is None else tuple(np.asarray(normal).tolist()),
                None if at is None else tuple(np.asarray(at).tolist()))

    def _loop_keys(self, cuts):
        return [self._loop_key(c["loop"], c["normal"], c["at"]) for c in cuts if c.get("loop")]

    @staticmethod
    def _up(normal):
        return np.array([0.0, 0.0, 1.0]) if normal is None else normal

    @staticmethod
    def _middle(c):
        return np.mean(c["loop"], axis=0) if c["at"] is None else c["at"]

    def _curved(self, kept, c, unit):
        """The curve of a cut with a loop (curved_face.Surface), or its problem where the loop gives none."""
        from engine import cut as CUT
        from engine import drawn_cut as D

        key = (self._loop_key(c["loop"], c["normal"], c["at"]), unit)
        if key not in kept["curves"]:
            try:
                points = self._settled(kept["model"], c["loop"])
                curve = D.FACE.Surface(points, unit, c["normal"], c["at"])
                if c["normal"] is None:                  # an assistant's loop: facing the smaller part, as a drawn one
                    curve = self._facing_smaller(kept, curve, c["at"])[0]
                kept["curves"][key] = curve
            except CUT.CutError as why:
                kept["curves"][key] = D.problem(getattr(why, "code", "other"), str(why))
        return kept["curves"][key]

    @staticmethod
    def _settled(model, points):
        from engine import drawn_loop as LOOP

        return LOOP.settled(model.V, model.F, points, model.size)

    def _fine_model(self, st, kept, curves):
        """
        The model the cuts are worked out on: as it is, or where a curve crosses faces too large to follow it, with
        those divided (curved_face.refined). Returns (model, texture, part of each face, what to know it by).
        """
        from engine import drawn_cut as D

        curves = sorted((c for c in curves if c is not None and not isinstance(c, dict)), key=lambda c: c.loop.tolist())
        base = (kept["model"], st.uv, kept["groups"], ())
        key = tuple((c.loop.tobytes(), c.unit) for c in curves)
        if kept["smooth"].issuperset(key):               # each known to need nothing divided, as on most sculpts
            return base
        if kept["fine"] is None or kept["fine"][0] != key:
            model, uv, groups, origin = kept["model"], st.uv, kept["groups"], None
            for c in curves:
                got = D.FACE.refined(model.V, model.F, c)
                if got is None:
                    if origin is None:
                        kept["smooth"].add((c.loop.tobytes(), c.unit))
                    continue
                V, F, of, share = got
                model, groups, origin = D.Model(V, F), groups[of], of if origin is None else origin[of]
                uv = None if uv is None else D.FACE.carried(uv, of, share)
            kept["fine"] = key, None if origin is None else (model, uv, groups, (key,)), origin
        return kept["fine"][1] or base

    def _facing_smaller(self, kept, curve, at=None):
        """The curve turned to face the smaller part, its section, and what to say; LoopError where it is no cut."""
        from engine import cut as CUT
        from engine import drawn_cut as D

        st = kept["state"]
        for _ in range(2):
            model, _, groups, which = self._fine_model(st, kept, [curve])
            try:
                section = D.Section(model, curve.n, curve.at, "limb", curve.unit, curve)
                key = (tuple(np.round(curve.n, 12).tolist()), tuple(curve.at.tolist()), "limb", curve.unit, *which,
                       tuple(map(tuple, curve.loop.tolist())))
                kept["sections"][key] = section          # the preview that follows asks for this very one
                below, above = D.Separated(model, [section], groups=groups).volumes()
            except D.FACE.LoopError:
                raise
            except CUT.CutError:
                # The preview says what is wrong with it; the loop itself is sound.
                off = (model.V - curve.at) @ curve.n
                return curve if (off > 0).sum() <= (off < 0).sum() else D.FACE.Surface(
                    curve.loop, curve.unit, -curve.n, at), []
            if above <= below:
                return curve, section.notes
            curve = D.FACE.Surface(curve.loop, curve.unit, -curve.n, at)
        return curve, section.notes

    @staticmethod
    def _side_open(joint) -> bool:
        """Whether a posable ball's side is the engine's to choose."""
        if joint["mode"] == "auto":
            return joint["kind"] == "posable"
        return any(item["kind"] == "posable" and item["flip"] is None for item in joint["items"])

    def _ready(self, st, cuts, unit, doing: str, printer_id: str = "") -> dict:
        """The cuts planned, with every stop problem refused in words, the cut named."""
        if not cuts:
            raise DrawCutError("Draw at least one cut first: click two points across the place to cut.")
        planned = self._planned(st, cuts, unit, printer_id)
        for r in planned["rows"]:
            for p in r["problems"]:
                if p["level"] == "stop":
                    raise DrawCutError(f"{r['cut']['name']}: {p['message']} {doing}")
        return planned

    def _assembled(self, st, planned, gap, labels=None, apart=True, carry=True) -> dict:
        from engine import drawn_cut as D

        rows = [planned["rows"][i] for i in planned["order"]]
        kept = self._draw_kept(st)
        origin = kept["fine"][2] if planned["model"] is not kept["model"] else None     # faces divided for a curve
        values = {}
        if carry:
            if st.rgb is not None and len(st.rgb) == len(st.mesh.faces):
                values["rgb"] = st.rgb
            layers = self._layers(st.paint)
            if layers is not None:
                values["paint"] = layers
        known = st.part_of if st.part_of is not None and len(st.part_of) == len(st.mesh.faces) else None
        if origin is not None:
            values, known = {name: np.asarray(v)[origin] for name, v in values.items()}, None if known is None else known[origin]
        sections = [r["section"] for r in rows]
        rooms = [D.rooms_behind(s, [o for o in sections if o is not s]) for s in sections] if labels else None
        made = D.assemble(planned["separated"], [r["plan"] for r in rows], gap, values=values,
                          uv=planned["uv"] if carry else None, known=known, labels=labels,
                          names=[r["cut"]["name"] for r in rows], rooms=rooms, apart=apart)
        if origin is not None:                           # the face of the model as it is, not as it was divided
            made["source"] = np.where(made["source"] >= 0, origin[np.maximum(made["source"], 0)], -1)
        return made

    def _draw_arrays(self) -> list:
        """The arrays the preview keeps, for the memory figure (engine/resources.held_bytes)."""
        kept = self._draw_cache
        if kept is None:
            return []
        things = [kept["model"]] + [s for s in list(kept["sections"].values()) if not isinstance(s, dict)]
        things += [b for s in things[1:] for kept_behind in list(s._behind.values())
                   for b in (kept_behind, kept_behind.all)]
        if kept["separated"] is not None:
            things.append(kept["separated"][1])
        if kept["fine"] is not None and kept["fine"][1] is not None:
            things.append(kept["fine"][1][0])
        return [kept["groups"]] + [list(vars(thing).values()) for thing in things]

    # ------------------------------------------------------------------ the calls
    def cut_from_line(self, a, b, view, scale_unit: str = "mm") -> dict:
        """
        The plane of a cut drawn as a line: `a` and `b` are the two points clicked on the model (model
        space, Z up) and `view` the direction the person looks along, so the cut goes straight
        through the model as they see it. Returns its `normal`, facing the smaller part, and `at`, a
        point on the plane in the middle of the limb it crosses. Changes nothing.
        """
        from engine import cut as CUT
        from engine import drawn_cut as D

        with self.lock:
            st = self._require()
            unit = self._unit_mm(scale_unit)
            a, b, view = self._point(a, "a"), self._point(b, "b"), self._point(view, "view")
            if a is None or b is None:
                raise DrawCutError("Click two points on the model, one on each side of the place to cut.")
            if view is None or np.linalg.norm(view) < 1e-12:
                raise DrawCutError("The cut needs to know which way you are looking: turn the view a little, then draw "
                                   "the line again.")
            line, view = b - a, view / np.linalg.norm(view)
            length = float(np.linalg.norm(line))
            size = float(np.max(np.ptp(np.asarray(st.mesh.vertices), axis=0)))
            if length <= 1e-6 * max(size, 1e-12):
                raise DrawCutError("Both points are in the same place. Click two points, one on each side of the place "
                                   "to cut.")
            normal = np.cross(line / length, view)
            if np.linalg.norm(normal) < 0.02:            # about one degree: the plane would swing with every pixel
                raise DrawCutError("This line runs straight away from you, so it does not say which way to cut. Turn "
                                   "the model and draw the line across the limb.")
            normal /= np.linalg.norm(normal)
            at = (a + b) / 2
            model = self._draw_kept(st)["model"]
            try:
                section = D.Section(model, normal, at, "limb", unit)
                # The middle of the limb, where that is still the same limb: joints are measured from it.
                own = section.groups[0][1][0]
                middle = section.point(D.middle_of(own))
                again = D.Section(model, normal, middle, "limb", unit)
                if len(again.crossed) == len(section.crossed) and np.array_equal(again.crossed, section.crossed):
                    at, section = middle, again
                below, above = D.Separated(model, [section], groups=self._draw_kept(st)["groups"]).volumes()
            except CUT.CutError:
                # The preview says what is wrong with it; the plane itself is sound.
                along = (np.asarray(st.mesh.vertices) - at) @ normal
                below, above = float((along < 0).sum()), float((along > 0).sum())
            if above > below:
                normal = -normal
            return {"success": True, "normal": [float(x) for x in normal], "at": [float(x) for x in at]}

    def cut_from_loop(self, points, follow_crease: bool = False, scale_unit: str = "mm") -> dict:
        """
        The curved cut through a loop of points clicked round a limb (4 to 60, in order, the last joining the
        first). Returns the `loop` settled onto the full model (as many points, in the same order), `normal`, the way
        the parts pull apart, facing the smaller part, `at`, the middle of the face, and `notes` in plain words.
        Refused, saying what to change, where no smooth cut goes through it. Changes nothing.
        """
        from engine import cut as CUT
        from engine import drawn_cut as D

        with self.lock:
            st = self._require()
            unit = self._unit_mm(scale_unit)
            points, kept, notes = self._loop_points(points), self._draw_kept(st), []
            try:
                loop = self._settled(kept["model"], points)
                if follow_crease:
                    notes.append(NO_CREASE)
                curve, said = self._facing_smaller(kept, D.FACE.Surface(loop, unit))
            except CUT.CutError as why:
                raise DrawCutError(str(why)) from why
            return {"success": True, "normal": curve.n.tolist(), "at": curve.at.tolist(), "loop": curve.loop.tolist(),
                    "notes": notes + said}

    def suggest_cuts(self, posable: bool = False, scale_unit: str = "mm", printer_id: str = "") -> dict:
        """
        Cuts that take this model apart where it is narrow (engine/cut_places.py): its base, head, arms, legs, or
        whatever stands out from a scene or a machine. `cuts` are as preview_cuts and make_cuts take them, best first,
        every one worked out on the model itself together with the others, so they can all be made as they are: none
        crosses another, and each has the joint that fits (a locking tab, else a pin, else none; with `posable`,
        posable balls where they fit). `notes` say in plain words what was left out and why. Changes nothing: the
        person accepts, changes or removes each.
        """
        from engine import split_auto as S
        from engine import suggested as G

        with self.lock:
            st = self._require()
            unit = self._unit_mm(scale_unit)
            kept = self._draw_kept(st)
            try:
                if kept.get("places") is None:
                    kept["places"] = G.places(np.asarray(st.mesh.vertices, dtype=np.float64), st.mesh.faces)
            except S.SplitError as why:
                raise DrawCutError(str(why)) from why
            # Asked for again with nothing changed, the answer is the same.
            key = (unit, bool(posable), self._joint_settings(printer_id).key())
            given = kept.setdefault("suggested", {})
            if key not in given:
                given[key] = G.fitted(
                    kept["places"], lambda asked: self._planned(st, self._drawn(asked), unit, printer_id), unit, bool(posable),
                    lambda told: any(told["section"].refused(j) for j in told["plan"].joints))
            cuts, parts, notes = copy.deepcopy(given[key])
            if not st.mesh.is_watertight:
                holes = "This model has holes or loose surfaces, which can hide places to cut. "
                notes = [*notes, holes + "Repair it first for the best suggestions."] if cuts else [
                    "No natural place to cut was found. " + holes + "Repair it, then press Suggest cuts again."]
            # Cuts and joints keep millimetres apart: on a model a few millimetres across, most places are too close.
            across = float(np.ptp(np.asarray(st.mesh.vertices), axis=0).max()) * unit
            if across < SMALL_MM:
                notes = [*notes, f"This model is only {across:.1f} mm across, so most places are too close together to cut. If "
                                 "it should be larger, put that right with Fix scale, then press Suggest cuts again."]
            self.log(f"Suggested {len(cuts)} cut{'' if len(cuts) == 1 else 's'}" + (": " + ", ".join(c["name"] for c in cuts)
                                                                                    if cuts else ""), "ok" if cuts else "warn")
            return {"success": True, "cuts": cuts, "parts": parts, "notes": notes}

    @staticmethod
    def loop_features() -> dict:
        """What this engine can do with a loop, for the window to show only that."""
        return {"success": True, "follow_crease": False}

    def preview_cuts(self, cuts, scale_unit: str = "mm", printer_id: str = "") -> dict:
        """
        What `cuts` would do, without doing it: for each, the outline it leaves, its area and how thick
        the model is there, its joints with every size filled in and how large each could be, and every
        problem in plain words ("stop": it cannot be made so; "note": good to know). `parts`: how many
        parts there would be, separate dowels not counted. `printer_id`: whose joints (its kind, finest
        feature and remembered clearances, never its size); empty: the printer last used with this
        model. Changes nothing and writes nothing to the log.
        """
        with self.lock:
            st = self._require()
            unit = self._unit_mm(scale_unit)
            planned = self._planned(st, self._drawn(cuts), unit, printer_id)
            from engine import cut as CUT

            out = []
            for r in planned["rows"]:
                c, s = r["cut"], r["section"]
                u, v = CUT._basis(c["normal"])
                stopped = {p["joint_id"] for p in r["problems"] if p["level"] == "stop"}
                joints = [dict(j.shown(), ok=j.id not in stopped) for j in r["plan"].joints]
                curved = {}
                if c.get("loop"):
                    for j, said in zip(r["plan"].joints, joints):
                        said["at"] = s.point((j.x, j.y), s.lift((j.x, j.y))).tolist()
                    points, faces = s.sheet(r["plan"].pads or ()) if s else (np.zeros((0, 3)), np.zeros((0, 3), int))
                    curved["face"] = {"vertices": np.round(points, 5).tolist(), "faces": faces.tolist()}
                out.append({"id": c["id"], "ok": not stopped, "problems": [dict(p) for p in r["problems"]],
                            "frame": {"origin": c["at"].tolist(), "u": u.tolist(), "v": v.tolist(),
                                      "n": c["normal"].tolist()},
                            "outline": [np.round(loop, 5).tolist() for loop in s.loops] if s else [],
                            "area_mm2": round(s.area, 3) if s else 0.0,
                            "thickness_mm": round(s.thickness, 2) if s else 0.0, "joints": joints, **curved})
            return {"success": True, "state_id": st.id, "parts": planned["parts"], "cuts": out}

    def cuts_savings(self, cuts, scale_unit: str = "mm", printer_id: str = "") -> dict:
        """
        What making `cuts` would save: the space under overhangs and the height, for the model whole and
        for its parts each laid its best way up (engine/cut_savings.py). Not a slicer's figure, and
        the note says so. `printer_id` as for preview_cuts. Changes nothing; may take several seconds.
        """
        from engine import cut as CUT
        from engine import cut_savings
        from engine import drawn_cut as D
        from engine import drawn_shells as DS

        with self.lock:
            st = self._require()
            unit = self._unit_mm(scale_unit)
            planned = self._ready(st, self._drawn(cuts), unit, "Put that right first, then see what the cuts save.",
                                  printer_id)
            try:
                made = self._assembled(st, planned, CUT.GAP_MM, apart=False, carry=False)
            except CUT.CutError as why:
                raise DrawCutError(f"{why} Put that right first, then see what the cuts save.") from why
            state_id = st.id
            whole = (np.array(st.mesh.vertices, dtype=np.float64), np.array(st.mesh.faces, dtype=np.int64))
            technology = planned["settings"].technology
        # Measured without the lock: it can take seconds, and the model may be looked at meanwhile.
        # Shells pushed into each other are one thing to a printer: measured welded, whole and parts alike.
        each = [DS.welded(*solid) for solid in [whole, *D.pieces(made)]]
        found = dict(cut_savings.measure(each[0][:2], [e[:2] for e in each[1:]], unit, technology))
        if not all(e[2] for e in each):
            found["note"] += (" Some pieces of this model overlap and could not be joined to measure them, so the "
                              "figures count surfaces inside it too.")
        return {"success": True, "state_id": state_id, **found, "parts": made["parts"]}

    def check_motion(self, cuts, cut_id, scale_unit: str = "mm", printer_id: str = "") -> dict:
        """
        How far the posable ball of one of `cuts` (`cut_id`) lets its limb move, measured on the parts
        as they would be made with all of `cuts`: the tilt each way before something touches,
        whether it turns all the way round, and whether the parts pull straight apart. A hand cut
        off an arm counts as on the arm. `printer_id` as for preview_cuts. Geometry, not a print. Changes nothing, writes nothing to
        the log; takes a few seconds on a big model.
        """
        from engine import cut as CUT
        from engine import posable as POSE

        with self.lock:
            st = self._require()
            unit = self._unit_mm(scale_unit)
            asked = self._drawn(cuts)
            at = next((i for i, c in enumerate(asked) if c["id"] == str(cut_id)), None)
            if at is None:
                raise DrawCutError("That cut is not in the list any more. Choose one of the cuts, then check it again.")
            name = asked[at]["name"]
            again = "Put that right first, then check the motion."
            planned = self._ready(st, asked, unit, again, printer_id)
            if planned["rows"][at]["plan"].kind() != POSE.KIND:
                raise DrawCutError(f"{name}: this cut has no posable ball, so there is no motion to check. Choose "
                                   "Posable ball for it first.")
            try:
                made = self._assembled(st, planned, CUT.GAP_MM, apart=False, carry=False)
            except CUT.CutError as why:
                raise DrawCutError(f"{why} {again}") from why
            state_id, k = st.id, planned["order"].index(at)
        # Measured without the lock: the model may be looked at meanwhile.
        return {"success": True, "state_id": state_id, "cut_id": asked[at]["id"], **POSE.motion(made, k, unit)}

    def make_cuts(self, cuts, gap_mm=None, labels=None, scale_unit: str = "mm", printer_id: str = "") -> dict:
        """
        Make every cut in `cuts` at once, each part closed, with its joints, and moved `gap_mm` (default
        5, more where a peg needs it to come clear) apart. They are planned on the model as it is, so
        their order does not matter, and a part cut from a part that moves goes with it. Anything
        preview_cuts calls a stop refuses them all, and nothing is changed. `labels` (True, or as for
        cut_to_fit): the same letter cut into both faces of each cut, from the top down. `printer_id` as
        for preview_cuts: give both the same one, so what is made is what was shown. One Undo
        takes everything back.
        """
        from engine import cut as CUT
        from engine import drawn_cut as D
        from engine import posable as POSE
        from engine import validation as V

        with self.lock:
            st = self._require()
            unit = self._unit_mm(scale_unit)
            gap = float(V.number(gap_mm, "gap_mm", -np.inf, np.inf, CUT.GAP_MM))
            if isinstance(gap_mm, bool) or not 1.0 <= gap <= 200.0:
                raise DrawCutError("The parts can be moved from 1 to 200 mm apart. Nothing was changed.")
            asked = self._drawn(cuts)
            planned = self._ready(st, asked, unit, "Nothing was changed.", printer_id)
            spec = None
            if labels:
                labels = dict(labels, text="", scale_unit=scale_unit) if isinstance(labels, dict) \
                    else {"scale_unit": scale_unit}
                # A posable ball's cut gets none, both its faces being rounded, so it uses up no letter. Nor does a
                # curved one.
                plain = [planned["rows"][i]["plan"].kind() != POSE.KIND and not planned["rows"][i]["cut"].get("loop")
                         for i in planned["order"]]
                spec = self._label_spec(labels, count=max(sum(plain), 1), printer_id=str(printer_id or "")[:120])
            with self._job("make_cuts", f"Making {len(asked)} cut{'' if len(asked) == 1 else 's'}",
                           faces=len(st.mesh.faces)):
                try:
                    made = self._assembled(st, planned, gap, labels=spec)
                except CUT.CutError as why:
                    raise DrawCutError(f"{why} Nothing was changed.") from why
                values = made["face_values"]
                paint = None
                if "paint" in values:
                    paint = dict(st.paint)
                    for column, key in enumerate([k for k in self.PAINT_LAYERS if k in st.paint]):
                        paint[key] = np.ascontiguousarray(values["paint"][:, column])
                told = [None] * len(asked)
                for k, i in enumerate(planned["order"]):
                    r = planned["rows"][i]
                    plan = r["plan"]
                    notes = [p["message"] for p in r["problems"]]
                    if made["labels"]:
                        notes += made["labels"][k]["notes"]
                    told[i] = {"id": r["cut"]["id"], "name": r["cut"]["name"], "joint": plan.kind(),
                               "joints": len(plan.joints), "gap_mm": round(made["gaps_mm"][k], 3), "notes": notes}
                    ball = made["posable"].get(k)
                    if ball is not None:
                        told[i]["gap_edge_mm"] = ball["info"]["edge_gap_mm"][1]
                        if len(made["faces"]) * len(made["posable"]) <= TILT_FACES:
                            lower, upper, _ = POSE.moving(made, k)
                            tilt = POSE.tilted(lower, upper, ball, unit)
                            told[i]["tilt"] = {key: tilt[key] for key in ("smallest_deg", "largest_deg")}
                    if made["labels"]:
                        told[i]["labels"] = [label["text"] for label in made["labels"][k]["labels"]]
                detail = {"cuts": [c["name"] for c in asked]}
                if made["labels"]:
                    detail["labels"] = self._log_labels(made["labels"])
                for row in told:
                    word = {"none": "no join", "mixed": f"{row['joints']} joints", "tab": "a locking tab",
                            "ball": "a ball joint",
                            "posable": "a posable ball"}.get(row["joint"]) or f"{row['joints']} " \
                        + {"pin": "pin", "dowel": "dowel", "snap": "snap pin"}[row["joint"]] \
                        + ("" if row["joints"] == 1 else "s")
                    self.log(f"{row['name']}: cut, with {word}", "ok")
                for note in made["notes"]:
                    self.log(note, "warn")
                self._draw_cache = None                  # the model is about to change
                recipe = self._recipe_of(st, asked, unit)
                points, faces, uv, rgb, part = made["vertices"], made["faces"], made["corner_uv"], values.get("rgb"), made["part"]
                tidy = D.without_slivers(points, faces)
                if tidy is not None:
                    points, faces, keep = tidy
                    uv, rgb, part = (None if a is None else a[keep] for a in (uv, rgb, part))
                    paint = None if paint is None else {k: v[keep] if k in self.PAINT_LAYERS else v for k, v in paint.items()}
                res = self._commit(trimesh.Trimesh(points, faces, process=False), "make_cuts", detail, guard=False,
                                   uv=uv, rgb=rgb, paint=paint, part_of=part)
            self._made_recipe = weakref.ref(self.current), recipe
            res["made"] = {"parts": made["parts"], "gap_mm": gap, "cuts": told, "dowels": made["dowels"],
                           "notes": made["notes"]}
            return res

    # ------------------------------------------------------------------ saved, and used again
    def _recipe_of(self, st, cuts, unit) -> dict:
        from engine import cut_recipe as R
        from engine.version import __version__

        name = os.path.basename(self.file_path) if self.file_path else ""
        return R.written(cuts, R.box_of(st.mesh.vertices, unit), unit, name=name, app=__version__)

    def save_cut_recipe(self, path: str, cuts=None, scale_unit: str = "mm") -> dict:
        """
        Save `cuts` (as preview_cuts takes them; "use": False on one that is only in the list) to a small JSON
        file, joints and all, without the model: open_cut_recipe puts them on this model again, or on another like
        it. `cuts` left out: the ones make_cuts has just made on this model. Changes nothing in the model.
        """
        from engine import validation as V
        from engine.atomic_file import replacing
        from engine.service import _cannot_write

        with self.lock:
            st = self._require()
            p = V.output_path(path, ".json")
            if cuts is None:
                if self._made_recipe is None or self._made_recipe[0]() is not st:
                    raise DrawCutError("There are no cuts to save: draw one first. Cuts that were made can be saved until "
                                       "something else is done to the model; after that, Undo back to them.")
                doc = self._made_recipe[1]
            else:
                asked = self._drawn(cuts, MAX_KEPT)
                if not asked:
                    raise DrawCutError("There are no cuts to save: draw one first.")
                for c, given in zip(asked, cuts):
                    c["use"] = given.get("use") is not False
                doc = self._recipe_of(st, asked, self._unit_mm(scale_unit))
            # Half of a character (a name cut short by a program) cannot be written: a question mark in its place.
            text = json.dumps(doc, indent=1, ensure_ascii=False).encode("utf-8", "replace")
            try:
                with replacing(p) as part, open(part, "wb") as fh:
                    fh.write(text)
            except OSError as why:
                raise DrawCutError(_cannot_write(p, why)) from why
            count = len(doc["cuts"])
            self.log(f"Saved {count} cut{'' if count == 1 else 's'} to {p}", "ok")
            return {"success": True, "path": p, "filename": os.path.basename(p), "cuts": count}

    def open_cut_recipe(self, path: str, scale_unit: str = "mm") -> dict:
        """
        Cuts saved by save_cut_recipe, placed on the model open now and ready for preview_cuts: `cuts` (each also
        with "use", whether it was ticked), `fit` ("same", "scaled" for the same shape at another size, or "other"
        for a different one), `scale`, `saved_on` (the name of the model they were drawn on) and `notes` in plain
        words. Cuts nothing and changes nothing.
        """
        from engine import cut_recipe as R
        from engine import validation as V

        with self.lock:
            st = self._require()
            unit = self._unit_mm(scale_unit)
            p = V.input_path(path, {".json"})
            try:
                if os.path.getsize(p) > R.MAX_BYTES:
                    raise R.RecipeError("This file is too large to be saved cuts. Choose a file that Draw cuts saved.")
                with open(p, encoding="utf-8-sig") as fh:
                    recipe = R.read(fh.read())
                found = R.fitted(recipe, R.box_of(st.mesh.vertices, unit), unit)
                try:
                    cuts = self._drawn(found["cuts"], MAX_KEPT)
                except ValidationError as why:
                    raise DrawCutError("A cut in this file is damaged. Save the cuts again from the model they were drawn "
                                       f"on. What is wrong: {why}") from why
            except UnicodeDecodeError:
                raise DrawCutError("This file does not hold saved cuts. Choose a file that Draw cuts saved.") from None
            except OSError as why:
                raise DrawCutError(f"The file could not be read: {why.strerror or why}. Check that it is still there, then "
                                   "try again.") from why
            except R.RecipeError as why:
                raise DrawCutError(str(why)) from why
            for c, given in zip(cuts, found["cuts"]):
                c["use"] = given["use"]
                if c.get("loop") and (found["fit"] != "same" or c["normal"] is None or c["at"] is None):
                    # Onto this model's own surface, and the way its parts pull apart worked out there.
                    was = c["normal"]
                    try:
                        c.update({key: value for key, value in self.cut_from_loop(c["loop"], False, scale_unit).items()
                                  if key in ("loop", "normal", "at")})
                        if was is not None and np.dot(was, c["normal"]) < 0:      # the same part stays as before
                            c["normal"] = -np.asarray(c["normal"])
                    except DrawCutError:
                        c["normal"], c["at"] = self._up(c["normal"]), self._middle(c)      # preview_cuts says what is wrong
                c["normal"], c["at"] = np.asarray(c["normal"]).tolist(), np.asarray(c["at"]).tolist()
            notes = R.said(found, any(c["joint"].get("items") for c in cuts))
            self.log(f"Opened {len(cuts)} cut{'' if len(cuts) == 1 else 's'} from {p}", "warn" if found["fit"] == "other" else "ok")
            return {"success": True, "path": p, "filename": os.path.basename(p), "cuts": cuts, "fit": found["fit"],
                    "scale": round(found["scale"], 4), "saved_on": recipe["name"], "notes": notes}
