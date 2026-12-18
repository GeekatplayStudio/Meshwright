"""
Make printable: the steps that turn a model from a generator into one a printer
can make, run in order, each one shown with what it changed.

Every step is an operation Meshwright already has, run the way the person would run
it from its own card: repair, put a wrong size right, thicken walls too thin for the
printer, check it against the printer, and say what it costs. So each change is its
own numbered state and Undo takes back one step at a time; nothing here edits the
model any other way.

It decides only what a person would decide the same way every time — repair a
model that is not a closed solid, thicken walls thinner than the nozzle can print,
paint a coloured model with as many filaments as the printer holds. What needs a
judgement is asked for up front instead: putting the size right changes what the
file means, so it happens only when `fix_scale` is on (and the report names the
unit it chose); a size of its own is given as `longest_mm`. Cutting a model too big
for the printer into parts, and starting a slicer, run only when ticked.

A step that would make the model worse is refused by the same guard as everywhere
else, and the flow carries on with the model as it was, saying so.
"""
import time

import numpy as np

# Walls are thickened a gentle step at a time (engine/wall_thickness.py); this many
# steps at most, stopping early once no wall is too thin or a step changes nothing.
WALL_PASSES = 3
# Thinner than this share of the surface, the walls are left alone: a few thousand faces of a
# 5M-face figure took two passes and eight minutes, and moved nothing (measured 2026-12-18).
# The Walls card still shows where they are.
WALL_TRACE = 0.001
# A pass that takes off less than this share of the thin surface, and thickens the thinnest wall
# by less than WALL_GAIN_MM, is the last: the next one costs as long and would do as little.
WALL_GAIN_SHARE = 0.1
WALL_GAIN_MM = 0.02

STEPS = ("repair", "scale", "walls", "orient", "base", "fit", "hollow", "colours", "check", "cost", "slicer")
# Standing the model another way up is a judgement (which side shows, where supports
# leave marks), and so is hollowing it (resin only: drain holes go through the model),
# and cutting it into parts (a smaller size may be wanted instead), so they run only
# when asked for; so does starting a slicer, another program. Cutting to fit comes
# after the turn, which changes the size to fit; hollowing after both, because the
# drain holes go at the bottom of each part as it stands, and before the cost, which
# it lowers. The colours come after every change of shape, so each new face has one.
OPT_IN = ("orient", "fit", "hollow", "slicer")
# Cut to fit stops short of more parts than this, and says to give the model a smaller size.
MAX_FIT_PARTS = 8
# Print check's title for a model too big for the printer (printability.py).
BIGGER = "Larger than the build volume"
DEFAULT_STEPS = tuple(s for s in STEPS if s not in OPT_IN)
TITLES = {
    "repair": "Repair", "scale": "Size", "walls": "Walls", "orient": "Stand for printing", "base": "Flat base",
    "fit": "Cut to fit",
    "hollow": "Hollow", "colours": "Colours", "check": "Print check", "cost": "Cost and time",
    "slicer": "Open in slicer",
}


class Cancelled(Exception):
    pass


def _share(x: float) -> str:
    """A share as a percentage that never reads 0.0% when it is not nothing: 0.000222 → "0.02%"."""
    pct = 100.0 * float(x)
    if pct >= 0.1:
        return f"{pct:.1f}%"
    return f"{pct:.1g}%" if pct >= 0.01 else "under 0.01%"


def _the(profile, start=False) -> str:
    """"the Bambu Lab A1 mini", but one of My printers by its own name ("Mini", not "the Mini")."""
    from engine import printers as P
    if str(profile.get("id") or "").lower().startswith(P.MINE_PREFIX):
        return profile["name"]
    return ("The " if start else "the ") + profile["name"]


def _summary(st) -> dict:
    """What a step is judged by: the model's state before and after it."""
    analysis = st.analysis
    stats = analysis.get("stats", {})
    return {
        "state_id": st.id,
        "score": analysis.get("score"),
        "verdict": analysis.get("verdict"),
        "watertight": bool(stats.get("is_watertight")),
        "issues": len(analysis.get("issues", [])),
        "critical": sum(1 for i in analysis.get("issues", []) if i.get("severity") == "critical"),
        "faces": int(stats.get("face_count") or len(st.mesh.faces)),
        "size_mm": [round(float(v), 2) for v in np.asarray(st.mesh.extents, float)],
    }


class FlowMixin:
    """MeshService.make_printable and its stop button."""

    _flow_cancel = False
    _flow_step = None

    def cancel_make_printable(self) -> dict:
        """Stop Make printable after the step it is on. Steps already done stay done."""
        self._flow_cancel = True
        return {"success": True, "running": self._flow_step}

    def _flow_stop_point(self):
        if self._flow_cancel:
            raise Cancelled()

    def make_printable(self, printer_id: str = "", steps=None, fix_scale: bool = False, longest_mm: float = 0.0,
                       nozzle_mm: float = 0.0, layer_mm: float = 0.0, scale_unit: str = "mm",
                       material: str = "PLA", infill_percent: float = 15.0, price_per_kg: float = 0.0,
                       price_per_litre: float = 0.0, holds: int = 0, slicer_id: str = "",
                       align_origin: bool = True) -> dict:
        """
        Run the steps that make the model printable on one printer, in order, and
        report each one's before and after. `steps` picks which of repair, scale,
        walls, orient, base, fit, hollow, colours, check, cost, slicer to run (all but
        orient, fit, hollow and slicer by default), always in that order. `slicer_id`
        (from `list_slicers`) is the slicer the last step opens, when it is of the
        printer's kind; otherwise the first found of that kind. `align_origin` as for
        Export. `holds`: how many filaments the printer holds, as its owner set it (0:
        as sold), for Colours and Cost and time. Colours paints only a model not painted
        yet, so a paint chosen on the Colours card stays.
        """
        from engine import printers as P
        from engine import validation as V
        from engine.service import ServiceError

        wanted = [s for s in STEPS if s in (steps or DEFAULT_STEPS)]
        if not wanted:
            raise ServiceError("Choose at least one step to run.")
        with self.lock:
            st = self._require()
            profile = P.profile(printer_id=str(printer_id or "")[:120],
                                nozzle_mm=V.number(nozzle_mm, "nozzle_mm", 0.0, 5.0, 0.0),
                                layer_mm=V.number(layer_mm, "layer_mm", 0.0, 2.0, 0.0))
            longest = float(V.number(longest_mm, "longest_mm", 0.0, 100000.0, 0.0))
            began = time.perf_counter()
            first = _summary(st)
            report = []
            self._flow_cancel = False
            stopped = None
            self.log(f"Make printable for {profile['name']}: {', '.join(TITLES[s] for s in wanted)}", "info")
            try:
                for step in wanted:
                    self._flow_stop_point()
                    self._flow_step = step
                    before = _summary(self.current)
                    entry = {"id": step, "title": TITLES[step], "before": before}
                    try:
                        entry.update(getattr(self, f"_flow_{step}")(profile, fix_scale=V.boolean(fix_scale, False),
                                                                    longest=longest, scale_unit=scale_unit,
                                                                    material=material, infill=infill_percent,
                                                                    price_kg=price_per_kg, price_l=price_per_litre,
                                                                    holds=holds, slicer_id=slicer_id,
                                                                    align_origin=V.boolean(align_origin, True),
                                                                    report=list(report)))
                    except ServiceError as why:
                        entry.update(status="failed", detail=str(why))
                    entry["after"] = _summary(self.current)
                    # Undo presses it takes back: the states it made (cut to fit lays the parts
                    # out too; colours may split large triangles first).
                    entry["changes"] = sum(1 for s in self._states if s.id > before["state_id"])
                    report.append(entry)
            except Cancelled:
                # The step that did not run (or did not finish: what it had done is kept).
                stopped = wanted[len(report)] if len(report) < len(wanted) else None
                self.log("Make printable stopped. The steps already done are kept; Undo takes them back.", "warn")
            finally:
                self._flow_step = None
                self._flow_cancel = False
            last = _summary(self.current)
            changed = [e["title"] for e in report if e.get("status") == "done" and e["before"]["state_id"] != e["after"]["state_id"]]
            # Stopped between two passes of a step (walls): what it had done is kept.
            partway = bool(stopped) and last["state_id"] != (report[-1]["after"] if report else first)["state_id"]
            said = changed + ([f"{TITLES[stopped]} (part of it)"] if partway else [])
            self.log("Make printable finished: " + (", ".join(said) + " changed" if said else "nothing needed changing"),
                     "ok")
            out = self._result(self.current, {
                "flow": {"printer": profile["name"], "steps": report, "before": first, "after": last,
                         "stopped": stopped, "partway": partway, "changed": changed,
                         "seconds": round(time.perf_counter() - began, 1)}})
            return out

    # ------------------------------------------------------------------ the steps
    def _flow_repair(self, profile, **_):
        st = self.current
        a = st.analysis
        if a.get("stats", {}).get("is_watertight") and not any(i.get("severity") == "critical"
                                                               for i in a.get("issues", [])):
            return {"status": "skipped", "detail": "Already a closed solid with nothing serious to fix."}
        res = self.repair()
        if res.get("rejected"):
            return {"status": "kept", "detail": f"Repair would have made it worse ({res['reason']}), "
                                                "so the model was kept as it was."}
        fixes = (res.get("report") or {}).get("fixes") or []
        return {"status": "done", "detail": "; ".join(f["description"] for f in fixes[:6]) or "Nothing needed changing."}

    def _flow_scale(self, profile, fix_scale=False, longest=0.0, **_):
        if longest > 0:
            res = self.set_size(longest)
            if not res.get("success"):
                return {"status": "kept", "detail": res.get("reason") or "The size was not changed."}
            return {"status": "done", "detail": f"Scaled to {longest:g} mm on its longest side."}
        info = self.scale_info()
        if not info["looks_wrong"]:
            return {"status": "skipped", "detail": f"{info['largest_mm']:g} mm on its longest side looks right."}
        suggestion = (info.get("suggestions") or [None])[0]
        if not fix_scale or not suggestion:
            return {"status": "advice",
                    "detail": f"{info['largest_mm']:.3g} mm on its longest side is probably the wrong units."
                              + (f" If {suggestion['label'][0].lower()}{suggestion['label'][1:]}, it is "
                                 f"{suggestion['largest_mm']:g} mm." if suggestion else "")
                              + " Tick 'Put the size right' or use the Scale card."}
        res = self.fix_scale(fix=suggestion["key"])
        if not res.get("success"):
            return {"status": "kept", "detail": res.get("reason") or "The size was not changed."}
        return {"status": "done", "detail": f"{suggestion['label']}: now {suggestion['largest_mm']:g} mm on its longest side."}

    def _wall_args(self, profile):
        if profile["technology"] == "resin":
            return {"min_wall_mm": profile["fragile_below_mm"], "nozzle_mm": 0.0}
        return {"min_wall_mm": 0.0, "nozzle_mm": profile["unit_mm"]}

    def _flow_walls(self, profile, **_):
        args = self._wall_args(profile)
        check = self.wall_check(**args)["walls"]
        if not check.get("available"):
            return {"status": "skipped", "detail": check.get("reason") or "The walls could not be measured."}
        if not check.get("thin_share"):
            return {"status": "skipped",
                    "detail": f"Every wall is at least {check['min_wall_mm']:g} mm (thinnest {check['thinnest_mm']:.2f} mm)."}
        start = check["thin_share"]
        if start < WALL_TRACE:
            # Your call, not "nothing needed": a few spots can be a tip or a prong that snaps.
            return {"status": "advice",
                    "detail": f"Only {_share(start)} of the surface is thinner than {check['min_wall_mm']:g} mm "
                              f"(thinnest {check['thinnest_mm']:.2f} mm), so the whole model was not thickened for "
                              "it. Open Wall thickness to see where: a thin tip or prong there may snap, and you "
                              "can thicken it from that card."}
        passes = 0
        last = check
        for _ in range(WALL_PASSES):
            self._flow_stop_point()
            res = self.thicken_walls(**args)
            if res.get("unchanged") or not res.get("success"):
                break
            passes += 1
            before, last = last, res["walls"]["after"]
            if not last.get("thin_share"):
                break
            # A pass that did little for either the thinnest wall or the thin surface: the
            # next would do as little.
            thicker = float(last.get("thinnest_mm") or 0.0) - float(before.get("thinnest_mm") or 0.0)
            was = float(before.get("thin_share") or 0.0)
            if thicker < WALL_GAIN_MM and float(last["thin_share"]) > was * (1 - WALL_GAIN_SHARE):
                break
        if not passes:
            return {"status": "kept", "detail": f"{start:.1%} of the surface is thinner than {check['min_wall_mm']:g} mm, "
                                                "and thickening could not improve it safely. See the Walls card."}
        end = last.get("thin_share") or 0.0
        return {"status": "done",
                "detail": f"Thin surface {start:.1%} → {end:.1%} in {passes} step{'s' if passes > 1 else ''} "
                          f"(walls of at least {check['min_wall_mm']:g} mm)."}

    def _flow_orient(self, profile, scale_unit="mm", **_):
        parts = len(self._parts(self.current)[0])
        if parts > 1:
            return {"status": "advice",
                    "detail": f"Not turned: the model is in {parts} parts, and standing them together would leave "
                              "the shorter ones in the air. To stand one part its own way, keep only that part "
                              "(Pieces), then use Stand for printing."}
        # The flow's own printer, so the angle and the layer are the ones the rest of it uses.
        args = {"printer_id": profile.get("id", ""), "scale_unit": scale_unit, "technology": profile["technology"]}
        offered = self.orient_options(**args)["orient"]
        now, best = offered["current"], offered["options"][0]
        if best.get("current"):
            return {"status": "skipped",
                    "detail": f"It already stands the way that needs the fewest supports "
                              f"({now['support_area_cm2']:g} cm² to support)."}
        if best["support_area_mm2"] >= now["support_area_mm2"] * (1 - 1e-6):
            return {"status": "skipped",
                    "detail": f"No other way up needs fewer supports than now ({now['support_area_cm2']:g} cm² to "
                              "support). The Stand for printing card offers other ways."}
        self.orient_for_print(1, **args)
        return {"status": "done",
                "detail": f"Turned to need the fewest supports: {now['support_area_cm2']:g} → "
                          f"{best['support_area_cm2']:g} cm² to support, {best['height_mm']:g} mm tall. "
                          "The Stand for printing card offers other ways."}

    def _flow_base(self, profile, scale_unit="mm", **_):
        """A model that only touches the plate gets a flat bottom, a sliver cut off (engine/base.py)."""
        from engine import base as BASE

        if profile["technology"] == "resin":
            return {"status": "skipped", "detail": "Resin prints stand on supports, so the base was left as it is."}
        doubt = self._size_doubt(scale_unit)
        if doubt:
            return doubt
        # Each part on the plate by its own base (parts laid out side by side); a piece floating
        # above is not on the plate. One cut serves them all.
        mm = self._unit_mm(scale_unit)
        base = BASE.measure(self.current.mesh, mm, groups=self._parts(self.current)[0])
        if not base["uneven"]:
            return {"status": "skipped", "detail": BASE.words(base)}
        if base["loose"]:
            return {"status": "advice", "detail": BASE.words(base)}
        if base["flatten_mm"] is None and base.get("level_matrix") is not None:
            # A flat base a few degrees off: turned, it stands on all of it and nothing is cut.
            # Tried on a copy first: a turn that would not leave it standing is not made.
            turned = self.current.mesh.copy()
            matrix = np.eye(4)
            matrix[:3, :3] = np.asarray(base["level_matrix"], dtype=float)
            turned.apply_transform(matrix)
            if BASE.measure(turned, mm)["uneven"]:
                return {"status": "advice", "detail": BASE.words({**base, "level_matrix": None}), "need": "stand"}
            self.rotate(base["level_matrix"])
            return {"status": "done",
                    "detail": f"Turned it {base['tilt_deg']:g}° so its flat base of {base['base_mm2']:.0f} mm² sits "
                              f"on the plate, instead of one edge on {base['contact_mm2']:.1f} mm². Undo turns it "
                              "back."}
        if base["flatten_mm"] is None:
            return {"status": "advice", "detail": BASE.words(base), "need": "stand"}
        before = base["contact_mm2"]
        self.cut_flat_bottom(base["flatten_mm"] / mm)
        return {"status": "done",
                "detail": f"Cut {base['flatten_mm']:g} mm off the bottom, so it stands on a flat base of "
                          f"{base['contact_after_mm2']:.0f} mm² instead of touching the plate on "
                          f"{before:.1f} mm². Undo puts the bottom back."}

    def _flow_fit(self, profile, scale_unit="mm", **_):
        from engine.service import ServiceError

        doubt = self._size_doubt(scale_unit)
        if doubt:
            return doubt
        if not all(float(v) > 0 for v in profile["build_mm"]):
            return {"status": "advice", "need": "printer",
                    "detail": "Not cut: Meshwright does not know how big your printer is. Choose it in Print check, "
                              "then press Make printable again."}
        try:
            plan = self.fit_plan(printer_id=profile.get("id", ""), build_mm=profile["build_mm"],
                                 scale_unit=scale_unit)
        except ServiceError as why:
            return {"status": "advice", "detail": str(why)}
        if plan["fits"]:
            return {"status": "skipped", "detail": f"It fits {_the(profile)} as it is: nothing to cut."}
        # A model already in parts: only those too big are cut, so only what they make is counted.
        to_cut, now = plan.get("to_cut"), plan["parts_now"]
        made = sum(p["parts"] for p in to_cut) if to_cut else plan["parts"]
        if made > MAX_FIT_PARTS:
            too_big = f" ({len(to_cut)} of its {now} parts {'is' if len(to_cut) == 1 else 'are'} too big)" \
                if to_cut else ""
            return {"status": "advice",
                    "detail": f"Not cut: it would take {made} parts to fit {_the(profile)}{too_big}. Give it a smaller "
                              "size (Longest side above, or the Scale card), or cut it yourself on the Cut card."}
        res = self.cut_to_fit(printer_id=profile.get("id", ""), build_mm=profile["build_mm"], scale_unit=scale_unit)
        fit = res.get("fit") or {}
        parts = fit.get("parts") or plan["parts"]
        if to_cut:
            detail = (f"Cut {len(to_cut)} of its {now} parts, too big for {_the(profile)}: it is in {parts} parts "
                      "now, and each fits. Every cut face is closed.")
        else:
            ways = [f"{n} {word}" for n, word in zip(plan["counts"], ("side to side", "front to back",
                                                                      "top to bottom")) if n > 1]
            detail = (f"Cut into {parts} parts ({' × '.join(ways)}) so each fits {_the(profile)}. "
                      "Every cut face is closed.")
        try:
            laid = self.lay_out(printer_id=profile.get("id", ""), build_mm=profile["build_mm"], scale_unit=scale_unit)
            plates = (laid.get("layout") or {}).get("plates") or 1
            if not laid.get("unchanged"):
                detail += " The parts are laid out on the plate" + (f"s ({plates})." if plates > 1 else ".")
        except ServiceError:
            detail += " Lay them out on the Cut card."
        return {"status": "done", "detail": detail}

    def _flow_colours(self, profile, holds=0, **_):
        from engine import colour_service as CS
        from engine import printers as P

        st = self.current
        if profile["technology"] == "resin":
            return {"status": "skipped", "detail": "A resin printer prints in one colour."}
        source = self._colour_source(st)
        paint = st.paint
        if source is None and paint is None:
            return {"status": "skipped", "detail": "The model has no colours of its own: it prints in one filament."}
        # A paint already on the model was chosen (on the Colours card, or Full colour): it stays.
        if paint is not None and paint.get("mode") == "full":
            inks = len(paint.get("inks") or [])
            return {"status": "skipped",
                    "detail": f"Already in full colour: {len(paint['palette'])} colours mixed from {inks} "
                              f"filament{'s' if inks != 1 else ''}. Left as it is."}
        machine = P.find(profile.get("id", "")) if profile.get("id") else None
        try:
            asked = int(holds or 0)
        except (TypeError, ValueError):
            asked = 0
        # What the owner said it holds (Print check), else as sold.
        slots = min(asked, CS.MAX_COUNT) if asked > 0 else P.filament_slots(machine)
        if machine is None and asked <= 0:
            return {"status": "advice", "need": "printer",
                    "detail": "Not painted: choose your printer in Print check, so Meshwright knows how many "
                              "filaments it holds."}
        if paint is not None:
            count = len(paint["palette"])
            if count <= slots:
                return {"status": "skipped",
                        "detail": f"Already painted with {count} filament{'s' if count != 1 else ''}, which "
                                  f"{_the(profile)} holds. Left as it is."}
            return {"status": "advice",
                    "detail": f"Painted with {count} filaments, and {_the(profile)} holds {slots}, so {count - slots} "
                              f"would be swapped by hand during the print. To use fewer, set Filaments on the "
                              "Colours card and press Reduce colours."}
        if slots < 2:
            return {"status": "skipped",
                    "detail": f"{_the(profile, start=True)} holds one filament at a time, so it prints in one "
                              "colour. The model keeps its colours for a printer that holds more (Colours card)."}
        res = self.reduce_colours(count=slots)
        if not res.get("success"):
            return {"status": "kept", "detail": res.get("reason") or "The colours were not changed."}
        made = len((self.current.paint or {}).get("palette") or [])
        kept = "the texture is kept" if source == "texture" else "its own colours are kept"
        holds_said = (f"as many as {_the(profile)} holds" if made == slots else f"{_the(profile)} holds {slots}")
        return {"status": "done",
                "detail": f"Painted with {made} filament{'s' if made != 1 else ''} ({holds_said}), and {kept}. "
                          "The Colours card picks the spools and tidies the edges."}

    def _flow_slicer(self, profile, scale_unit="mm", slicer_id="", align_origin=True, report=(), **_):
        from engine import slicers as S

        # Another program is started only with a model worth slicing.
        doubt = self._size_doubt(scale_unit)
        if doubt:
            return {"status": "advice", "detail": "Not opened in the slicer: " + doubt["detail"].split(": ", 1)[-1]}
        failed = next((e for e in report if e.get("status") == "failed"), None)
        if failed is not None:
            return {"status": "advice",
                    "detail": f"Not opened in the slicer: {failed['title']} did not work. Put that right, then press "
                              "Make printable again."}
        check = next((e for e in report if e.get("id") == "check"), None)
        if check is not None and BIGGER in ((check.get("report") or {}).get("issues") or []):
            return {"status": "advice",
                    "detail": f"Not opened in the slicer: Print check found it larger than {_the(profile)}. Tick Cut "
                              "to fit, or give it a smaller size, then press Make printable again."}
        kind = "resin" if profile["technology"] == "resin" else "fdm"
        found = S.find()
        asked = next((s for s in found if s["id"] == str(slicer_id or "")), None)
        chosen = asked if asked is not None and asked["kind"] == kind else next((s for s in found if s["kind"] == kind), None)
        if chosen is None:
            what = "resin" if kind == "resin" else "filament"
            return {"status": "advice",
                    "detail": f"No {what} slicer was found on this PC. Use Export file, then open the file in your "
                              "slicer."}
        res = self.open_in_slicer(chosen["id"], scale_unit=scale_unit, align_origin=align_origin)
        detail = (f"Opened in {chosen['name']}" if res.get("started") else f"Saved for {chosen['name']}") \
            + f" as a {chosen['format'].upper()}. Save the project there; Export file keeps a copy of your own."
        if asked is not None and asked is not chosen:
            detail += (f" ({asked['name']} is for {'resin' if asked['kind'] == 'resin' else 'filament'} printers, "
                       f"so {chosen['name']} was used.)")
        if res.get("plates_note"):
            detail += " " + res["plates_note"]
        return {"status": "done", "detail": detail, "path": res.get("path")}

    def _flow_hollow(self, profile, scale_unit="mm", price_l=0.0, **_):
        if profile["technology"] != "resin":
            return {"status": "skipped",
                    "detail": "Hollowing is for resin printers. A filament printer fills the inside with sparse "
                              "infill by itself."}
        if self._hollowed_already():
            return {"status": "skipped", "detail": "The model is hollow already."}
        doubt = self._size_doubt(scale_unit)
        if doubt:
            return doubt
        preview = self.hollow_preview(scale_unit=scale_unit, price_per_litre=price_l)["hollow"]
        if not preview["cavities"]:
            return {"status": "skipped", "detail": preview["note"]}
        res = self.hollow_model(scale_unit=scale_unit, price_per_litre=price_l)
        done = res["hollow"]
        detail = (f"Hollowed to a {done['wall_mm']:g} mm wall with {done['holes']} drain hole{'s' if done['holes'] != 1 else ''}: "
                  f"{done['solid_ml']:g} → {done['hollow_ml']:g} ml of resin. The Hollow card changes the wall "
                  "and adds holes.")
        if done.get("cup_warning"):
            detail += " " + done["cup_warning"]
        return {"status": "done", "detail": detail}

    def _size_doubt(self, scale_unit="mm"):
        """What to say instead of measuring a model whose size is plainly wrong, or None."""
        from engine import units as UNITS
        largest = float(np.asarray(self.current.mesh.extents, float).max()) * self._unit_mm(scale_unit)
        if UNITS.looks_wrong(largest):
            return {"status": "skipped",
                    "detail": f"Not measured: at {largest:.3g} mm on its longest side the size is probably "
                              "wrong, and the answer would mean nothing. Put the size right first."}
        return None

    def _flow_check(self, profile, scale_unit="mm", **_):
        from engine.service import ServiceError

        doubt = self._size_doubt(scale_unit)
        if doubt:
            return doubt
        try:
            res = self.printability(printer_id=profile.get("id", ""), technology=profile["technology"],
                                    pixel_um=profile["unit_mm"] * 1000 if profile["technology"] == "resin" else 0.0,
                                    nozzle_mm=profile["unit_mm"] if profile["technology"] != "resin" else 0.0,
                                    layer_mm=profile["layer_mm"])
        except ServiceError:
            parts = len(self._parts(self.current)[0])
            if parts < 2:
                raise
            # Cut parts laid out side by side span more than the check can take at this detail.
            return {"status": "advice",
                    "detail": f"Not checked: the {parts} parts lie too far apart to check together at this "
                              "printer's detail. Keep one part (Pieces) and press Print check for it."}
        rep = res["report"]
        return {"status": "done" if rep["printable"] else "advice", "detail": rep["verdict"],
                "report": {"printable": rep["printable"], "verdict": rep["verdict"],
                           "issues": [i["title"] for i in rep["issues"]]}}

    def _flow_cost(self, profile, scale_unit="mm", material="PLA", infill=15.0, price_kg=0.0, price_l=0.0,
                   holds=0, **_):
        doubt = self._size_doubt(scale_unit)
        if doubt:
            return doubt
        res = self.estimate_cost(printer_id=profile.get("id", ""), material=material, infill_percent=infill,
                                 price_per_kg=price_kg, price_per_litre=price_l, holds=holds,
                                 layer_mm=profile["layer_mm"],
                                 nozzle_mm=profile["unit_mm"] if profile["technology"] != "resin" else 0.0,
                                 scale_unit=scale_unit)
        e = res["estimate"]
        amount = f"{e['ml']:g} ml of resin" if e["technology"] == "resin" else f"{e.get('total_g', e['grams']):g} g of {e['material']}"
        return {"status": "done", "detail": f"About {amount}, {e['duration']}.", "estimate": e}
