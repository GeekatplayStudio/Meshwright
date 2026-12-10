"""
Make printable: the steps that turn a model from a generator into one a printer
can make, run in order, each one shown with what it changed.

Every step is an operation Meshwright already has, run the way the person would run
it from its own card: repair, put a wrong size right, thicken walls too thin for the
printer, check it against the printer, and say what it costs. So each change is its
own numbered state and Undo takes back one step at a time; nothing here edits the
model any other way.

It decides only what a person would decide the same way every time — repair a
model that is not a closed solid, thicken walls thinner than the nozzle can print.
What needs a judgement is asked for up front instead: putting the size right
changes what the file means, so it happens only when `fix_scale` is on (and the
report names the unit it chose); a size of its own is given as `longest_mm`.

A step that would make the model worse is refused by the same guard as everywhere
else, and the flow carries on with the model as it was, saying so.
"""
import time

import numpy as np

# Walls are thickened a gentle step at a time (engine/wall_thickness.py); this many
# steps at most, stopping early once no wall is too thin or a step changes nothing.
WALL_PASSES = 3

STEPS = ("repair", "scale", "walls", "orient", "hollow", "check", "cost")
# Standing the model another way up is a judgement (which side shows, where supports
# leave marks), and so is hollowing it (resin only: drain holes go through the model),
# so they run only when asked for. Hollowing comes after the turn, because the drain
# holes go at the bottom of the way it stands, and before the cost, which it lowers.
DEFAULT_STEPS = tuple(s for s in STEPS if s not in ("orient", "hollow"))
TITLES = {
    "repair": "Repair", "scale": "Size", "walls": "Walls", "orient": "Stand for printing", "hollow": "Hollow",
    "check": "Print check", "cost": "Cost and time",
}


class Cancelled(Exception):
    pass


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
                       price_per_litre: float = 0.0, holds: int = 0) -> dict:
        """
        Run the steps that make the model printable on one printer, in order, and
        report each one's before and after. `steps` picks which of repair, scale,
        walls, orient, check, cost to run (all but orient by default), always in that
        order.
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
                                                                    holds=holds))
                    except ServiceError as why:
                        entry.update(status="failed", detail=str(why))
                    entry["after"] = _summary(self.current)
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
        passes = 0
        last = check
        for _ in range(WALL_PASSES):
            self._flow_stop_point()
            res = self.thicken_walls(**args)
            if res.get("unchanged") or not res.get("success"):
                break
            passes += 1
            last = res["walls"]["after"]
            if not last.get("thin_share"):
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

    def _flow_hollow(self, profile, scale_unit="mm", price_l=0.0, **_):
        if profile["technology"] != "resin":
            return {"status": "skipped",
                    "detail": "Hollowing is for resin printers. A filament printer fills the inside with sparse "
                              "infill by itself."}
        if self._hollowed_already():
            return {"status": "skipped", "detail": "The model is hollow already."}
        doubt = self._size_doubt()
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

    def _size_doubt(self):
        """What to say instead of measuring a model whose size is plainly wrong, or None."""
        from engine import units as UNITS
        largest = float(np.asarray(self.current.mesh.extents, float).max())
        if UNITS.looks_wrong(largest):
            return {"status": "skipped",
                    "detail": f"Not measured: at {largest:.3g} mm on its longest side the size is probably "
                              "wrong, and the answer would mean nothing. Put the size right first."}
        return None

    def _flow_check(self, profile, **_):
        doubt = self._size_doubt()
        if doubt:
            return doubt
        res = self.printability(printer_id=profile.get("id", ""), technology=profile["technology"],
                                pixel_um=profile["unit_mm"] * 1000 if profile["technology"] == "resin" else 0.0,
                                nozzle_mm=profile["unit_mm"] if profile["technology"] != "resin" else 0.0,
                                layer_mm=profile["layer_mm"])
        rep = res["report"]
        return {"status": "done" if rep["printable"] else "advice", "detail": rep["verdict"],
                "report": {"printable": rep["printable"], "verdict": rep["verdict"],
                           "issues": [i["title"] for i in rep["issues"]]}}

    def _flow_cost(self, profile, scale_unit="mm", material="PLA", infill=15.0, price_kg=0.0, price_l=0.0,
                   holds=0, **_):
        doubt = self._size_doubt()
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
