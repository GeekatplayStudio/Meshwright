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

import json

import numpy as np
import trimesh

from engine.validation import ValidationError

MAX_DRAWN = 24                   # cuts made together; more can be drawn on the parts afterwards
MAX_JOINTS = 24                  # placed by hand on one cut
MODES = ("auto", "hand")
SCOPES = ("limb", "all")
JOINTS = ("none", "tab", "pin", "dowel", "snap", "ball", "posable")
FITS = ("hold", "free")          # Poseable, Free
# make_cuts measures how far its posable balls tilt up to this many faces to look at (faces times
# balls): about a second a ball on a million faces. Past it, check_motion measures one when asked.
TILT_FACES = 4_000_000
NUMBERS = ("u", "v", "angle_deg", "width_mm", "thick_mm", "diameter_mm", "depth_mm")


CHOOSE = "choose no join, a locking tab, pins, dowels, snap pins, a ball joint or a posable ball"


class DrawCutError(ValidationError):
    """The cuts cannot be made as asked; the message says what to change."""


class DrawCutMixin:
    """MeshService: cuts drawn on the model, shown first, then made together."""

    _draw_cache = None

    # ------------------------------------------------------------------ what is asked for
    def _drawn(self, cuts) -> list:
        """The cuts as sent, checked: each with an id, a name, a unit normal, a point, a scope and its joint."""
        from engine import cut as CUT

        if not isinstance(cuts, (list, tuple)):
            raise DrawCutError("The cuts need to be a list.")
        if len(cuts) > MAX_DRAWN:
            raise DrawCutError(f"Make at most {MAX_DRAWN} cuts at once: make these first, then draw the rest on the "
                               "parts.")
        out = []
        for k, c in enumerate(cuts):
            if not isinstance(c, dict):
                raise DrawCutError("Each cut needs a normal and a point.")
            name = " ".join(str(c.get("name") or f"Cut {k + 1}").split())[:40] or f"Cut {k + 1}"
            for key in ("normal", "at"):
                if isinstance(c.get(key), (list, tuple)) and any(isinstance(x, bool) for x in c[key]):
                    raise DrawCutError(f"{name}: {key} needs to be three numbers.")
            try:
                n = CUT._unit(c.get("normal"))
            except (CUT.CutError, TypeError, ValueError):
                raise DrawCutError(f"{name}: the cut needs a direction, three numbers.")
            at = self._point(c.get("at"), f"{name}: at")
            if at is None:
                raise DrawCutError(f"{name}: the cut needs a point on the model.")
            scope = str(c.get("scope") or "limb").lower()
            if scope not in SCOPES:
                raise DrawCutError(f"{name}: choose whether it cuts this limb only, or the whole model.")
            out.append({"id": str(c.get("id") if c.get("id") is not None else f"c{k + 1}"), "name": name, "normal": n,
                        "at": at, "scope": scope, "joint": self._drawn_joint(name, c.get("joint"))})
        ids = [c["id"] for c in out]
        if len(set(ids)) != len(ids):
            raise DrawCutError("Two cuts have the same id.")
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
                except (TypeError, ValueError):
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
                    "plans": {}, "meets": {}, "separated": None, "wider": {}}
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
        model, sections, plans, meets = kept["model"], {}, {}, {}
        rows = []
        for c in cuts:
            key = (tuple(c["normal"].tolist()), tuple(c["at"].tolist()), c["scope"], unit)
            if key not in kept["sections"]:
                try:
                    kept["sections"][key] = D.Section(model, c["normal"], c["at"], c["scope"], unit)
                except CUT.CutError as why:
                    code = "misses" if isinstance(why, CUT.Misses) else "open" if isinstance(why, CUT.OpenAtCut) \
                        else "other"
                    kept["sections"][key] = D.problem(code, str(why))
            found = sections[key] = kept["sections"][key]
            ok = isinstance(found, D.Section)
            rows.append({"cut": c, "key": key, "section": found if ok else None, "plan": D.Plan(),
                         "problems": [] if ok else [found]})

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
                kept["separated"] = (key, D.Separated(model, [rows[i]["section"] for i in good], st.uv,
                                                        kept["groups"]))
                kept["wider"] = {}
            separated = kept["separated"][1]

        # The joints of each, with the faces the others will leave behind it.
        for i in usable:
            r, joint = rows[i], rows[i]["cut"]["joint"]
            others = [j for j in good if j != i and r["section"].over(rows[j]["section"].cap)]
            key = (r["key"], json.dumps(joint, sort_keys=True), settings.key(),
                   frozenset(rows[j]["key"] for j in others))
            wider = None
            if self._side_open(joint) and i in good:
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
        return {"rows": rows, "order": good, "separated": separated, "parts": parts, "settings": settings}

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
        values = {}
        if carry:
            if st.rgb is not None and len(st.rgb) == len(st.mesh.faces):
                values["rgb"] = st.rgb
            layers = self._layers(st.paint)
            if layers is not None:
                values["paint"] = layers
        known = st.part_of if st.part_of is not None and len(st.part_of) == len(st.mesh.faces) else None
        sections = [r["section"] for r in rows]
        rooms = [D.rooms_behind(s, [o for o in sections if o is not s]) for s in sections] if labels else None
        return D.assemble(planned["separated"], [r["plan"] for r in rows], gap, values=values,
                          uv=st.uv if carry else None, known=known, labels=labels,
                          names=[r["cut"]["name"] for r in rows], rooms=rooms, apart=apart)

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
                out.append({"id": c["id"], "ok": not stopped, "problems": [dict(p) for p in r["problems"]],
                            "frame": {"origin": c["at"].tolist(), "u": u.tolist(), "v": v.tolist(),
                                      "n": c["normal"].tolist()},
                            "outline": [np.round(loop, 5).tolist() for loop in s.loops] if s else [],
                            "area_mm2": round(s.area, 3) if s else 0.0,
                            "thickness_mm": round(s.thickness, 2) if s else 0.0, "joints": joints})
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
                # A posable ball's cut gets none, both its faces being rounded, so it uses up no letter.
                plain = [planned["rows"][i]["plan"].kind() != POSE.KIND for i in planned["order"]]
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
                res = self._commit(trimesh.Trimesh(made["vertices"], made["faces"], process=False), "make_cuts",
                                   detail, guard=False, uv=made["corner_uv"], rgb=values.get("rgb"), paint=paint,
                                   part_of=made["part"])
            res["made"] = {"parts": made["parts"], "gap_mm": gap, "cuts": told, "dowels": made["dowels"],
                           "notes": made["notes"]}
            return res
