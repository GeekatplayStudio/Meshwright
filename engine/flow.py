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
import traceback

import numpy as np

from engine import i18n
from engine import memory as MEM

# Walls are thickened a gentle step at a time (engine/wall_thickness.py); this many
# steps at most, stopping early once no wall is too thin or a step changes nothing.
WALL_PASSES = 3
# Thinner than this share of the surface, the walls are left alone: a few thousand faces of a
# 5M-face figure took two passes and eight minutes, and moved nothing (measured 2026-12-18).
# The Walls card still shows where they are.
WALL_TRACE = 0.001
# Thinner than this share, it is only where faces meet in a sharp edge: nearly every figure has
# some, and nobody needs to go and look (16 of 16 real models, 2026-12-24). A hair on a 150 mm
# figure is five times as much, and the print check looks for those as well.
WALL_EDGES = 0.0001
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
# Print check's id for a model too big for the printer (printability.py): its title is in the
# person's language, so it is told by this.
BIGGER = "too_big"
DEFAULT_STEPS = tuple(s for s in STEPS if s not in OPT_IN)
# Each step's title, as the window names its card or box (the same message ids).
TITLES = {
    "repair": "card.repair.title", "scale": "measure.size", "walls": "flow.step.walls", "orient": "card.stand.title",
    "base": "flow.step.base", "fit": "fit.go", "hollow": "engine.flow.title.hollow", "colours": "colour.colours",
    "check": "card.check.title", "cost": "card.cost.title", "slicer": "flow.step.slicer",
}
# Why a step was skipped without measuring: the model's size is plainly wrong. The window tells
# "not measured" apart by this (flow.js rows), not by the words.
SIZE_WRONG = "size_wrong"


def _title(step: str) -> str:
    return i18n.t(TITLES[step])


# Every message of this module is under one id prefix (ui/locales, "engine.flow....").
_IDS = "engine.flow."


def _t(_id: str, **params) -> str:
    return i18n.t(_IDS + _id, **params)


def _broke(why: Exception, partway: bool) -> str:
    """What to say about a step that stopped on an error of its own. `partway`: after changing the model."""
    said = _t("no_memory") if MEM.ran_out(why) else _t("broke", kind=type(why).__name__, why=why)
    return f"{said} {_t('broke_kept' if partway else 'broke_left')}"


def _fig(text: str) -> str:
    """A number already written the English way ("0.4", "12.5"), with the decimal comma in Russian."""
    return text if i18n.language() == "en" else text.replace(".", ",")


def _g(x) -> str:
    return _fig(f"{x:g}")


def _pct(x: float) -> str:
    """A share as f"{x:.1%}" writes it: "12.3%" ("12,3 %" in Russian)."""
    return f"{x:.1%}" if i18n.language() == "en" else i18n.percent(100.0 * float(x), 1)


class Cancelled(Exception):
    pass


def _share(x: float) -> str:
    """A share as a percentage that never reads 0.0% when it is not nothing: 0.000222 → "0.02%"."""
    pct = 100.0 * float(x)
    if pct >= 0.1:
        text = f"{pct:.1f}"
    elif pct >= 0.01:
        text = f"{pct:.1g}"
    else:
        return _t("share_under")
    return f"{text}%" if i18n.language() == "en" else i18n.t("format.percent", value=_fig(text))


def _the(profile, start=False) -> str:
    """"the Bambu Lab A1 mini", but one of My printers by its own name ("Mini", not "the Mini")."""
    from engine import printers as P
    if str(profile.get("id") or "").lower().startswith(P.MINE_PREFIX):
        return profile["name"]
    return _t("the_start" if start else "the", name=profile["name"])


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
            raise ServiceError(_t("no_steps"))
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
            self.log(_t("log.start", printer=profile["name"], steps=", ".join(_title(s) for s in wanted)), "info")
            try:
                for step in wanted:
                    self._flow_stop_point()
                    self._flow_step = step
                    before = _summary(self.current)
                    entry = {"id": step, "title": _title(step), "before": before}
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
                    except Cancelled:
                        raise
                    except Exception as why:         # noqa: BLE001 - one step's fault must not lose the others
                        traceback.print_exc()
                        entry.update(status="failed", detail=_broke(why, self.current.id != before["state_id"]))
                        self.log(f"{_title(step)}: {entry['detail']}", "error")
                    MEM.let_go()
                    entry["after"] = _summary(self.current)
                    # Undo presses it takes back: the states it made (cut to fit lays the parts
                    # out too; colours may split large triangles first).
                    entry["changes"] = sum(1 for s in self._states if s.id > before["state_id"])
                    report.append(entry)
            except Cancelled:
                # The step that did not run (or did not finish: what it had done is kept).
                stopped = wanted[len(report)] if len(report) < len(wanted) else None
                self.log(_t("log.stopped"), "warn")
            finally:
                self._flow_step = None
                self._flow_cancel = False
            last = _summary(self.current)
            changed = [e["title"] for e in report if e.get("status") == "done" and e["before"]["state_id"] != e["after"]["state_id"]]
            # Stopped between two passes of a step (walls): what it had done is kept.
            partway = bool(stopped) and last["state_id"] != (report[-1]["after"] if report else first)["state_id"]
            said = changed + [_t("part_of", step=e["title"]) for e in report if e.get("status") == "failed"
                              and e["before"]["state_id"] != e["after"]["state_id"]]
            said += [_t("part_of", step=_title(stopped))] if partway else []
            self.log(_t("log.finished", steps=", ".join(said)) if said else _t("log.finished_nothing"), "ok")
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
            return {"status": "skipped", "detail": _t("repair.fine")}
        res = self.repair()
        if res.get("rejected"):
            return {"status": "kept", "detail": _t("repair.worse", reason=res["reason"])}
        fixes = (res.get("report") or {}).get("fixes") or []
        return {"status": "done", "detail": "; ".join(f["description"] for f in fixes[:6]) or _t("nothing_needed")}

    def _flow_scale(self, profile, fix_scale=False, longest=0.0, **_):
        if longest > 0:
            res = self.set_size(longest)
            if not res.get("success"):
                return {"status": "kept", "detail": res.get("reason") or _t("scale.unchanged")}
            return {"status": "done", "detail": _t("scale.scaled", mm=_g(longest))}
        info = self.scale_info()
        if not info["looks_wrong"]:
            return {"status": "skipped", "detail": _t("scale.right", mm=_g(info["largest_mm"]))}
        suggestion = (info.get("suggestions") or [None])[0]
        if not fix_scale or not suggestion:
            made = (_t("scale.if", label=suggestion["label"][0].lower() + suggestion["label"][1:],
                       mm=_g(suggestion["largest_mm"])) if suggestion else "")
            return {"status": "advice",
                    "detail": _t("scale.wrong", mm=_fig(f"{info['largest_mm']:.3g}"), made=made)}
        res = self.fix_scale(fix=suggestion["key"])
        if not res.get("success"):
            return {"status": "kept", "detail": res.get("reason") or _t("scale.unchanged")}
        return {"status": "done", "detail": _t("scale.fixed", label=suggestion["label"], mm=_g(suggestion["largest_mm"]))}

    def _wall_args(self, profile):
        if profile["technology"] == "resin":
            return {"min_wall_mm": profile["fragile_below_mm"], "nozzle_mm": 0.0}
        return {"min_wall_mm": 0.0, "nozzle_mm": profile["unit_mm"]}

    def _flow_walls(self, profile, **_):
        args = self._wall_args(profile)
        check = self.wall_check(**args)["walls"]
        if not check.get("available"):
            return {"status": "skipped", "detail": check.get("reason") or _t("walls.unmeasured")}
        least, thinnest = _g(check["min_wall_mm"]), _fig(f"{check['thinnest_mm']:.2f}")
        if not check.get("thin_share"):
            return {"status": "skipped", "detail": _t("walls.fine", least=least, thinnest=thinnest)}
        start = check["thin_share"]
        if start < WALL_EDGES:
            return {"status": "skipped", "detail": _t("walls.edges", least=least)}
        if start < WALL_TRACE:
            # Your call, not "nothing needed": a few spots can be a tip or a prong that snaps.
            return {"status": "advice", "detail": _t("walls.trace", share=_share(start), least=least, thinnest=thinnest)}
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
            return {"status": "kept", "detail": _t("walls.kept", share=_pct(start), least=least)}
        end = last.get("thin_share") or 0.0
        return {"status": "done",
                "detail": _t("walls.done", before=_pct(start), after=_pct(end), count=passes, least=least)}

    def _flow_orient(self, profile, scale_unit="mm", **_):
        parts = len(self._parts(self.current)[0])
        if parts > 1:
            return {"status": "advice", "detail": _t("orient.parts", count=parts)}
        # The flow's own printer, so the angle and the layer are the ones the rest of it uses.
        args = {"printer_id": profile.get("id", ""), "scale_unit": scale_unit, "technology": profile["technology"]}
        offered = self.orient_options(**args)["orient"]
        now, best = offered["current"], offered["options"][0]
        if best.get("current"):
            return {"status": "skipped", "detail": _t("orient.already", cm2=_g(now["support_area_cm2"]))}
        if best["support_area_mm2"] >= now["support_area_mm2"] * (1 - 1e-6):
            return {"status": "skipped", "detail": _t("orient.none_better", cm2=_g(now["support_area_cm2"]))}
        self.orient_for_print(1, **args)
        return {"status": "done",
                "detail": _t("orient.turned", before=_g(now["support_area_cm2"]), after=_g(best["support_area_cm2"]),
                             tall=_g(best["height_mm"]))}

    def _flow_base(self, profile, scale_unit="mm", **_):
        """A model that only touches the plate gets a flat bottom, a sliver cut off (engine/base.py)."""
        from engine import base as BASE

        if profile["technology"] == "resin":
            return {"status": "skipped", "detail": _t("base.resin")}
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
                    "detail": _t("base.turned", deg=_g(base["tilt_deg"]), base=f"{base['base_mm2']:.0f}",
                                 edge=_fig(f"{base['contact_mm2']:.1f}"))}
        if base["flatten_mm"] is None:
            return {"status": "advice", "detail": BASE.words(base), "need": "stand"}
        before = base["contact_mm2"]
        self.cut_flat_bottom(base["flatten_mm"] / mm)
        return {"status": "done",
                "detail": _t("base.cut", mm=_g(base["flatten_mm"]), base=f"{base['contact_after_mm2']:.0f}",
                             before=_fig(f"{before:.1f}"))}

    def _flow_fit(self, profile, scale_unit="mm", **_):
        from engine.service import ServiceError

        doubt = self._size_doubt(scale_unit)
        if doubt:
            return doubt
        if not all(float(v) > 0 for v in profile["build_mm"]):
            return {"status": "advice", "need": "printer", "detail": _t("fit.no_printer")}
        try:
            plan = self.fit_plan(printer_id=profile.get("id", ""), build_mm=profile["build_mm"],
                                 scale_unit=scale_unit)
        except ServiceError as why:
            return {"status": "advice", "detail": str(why)}
        if plan["fits"]:
            return {"status": "skipped", "detail": _t("fit.fits", printer=_the(profile))}
        # A model already in parts: only those too big are cut, so only what they make is counted.
        to_cut, now = plan.get("to_cut"), plan["parts_now"]
        made = sum(p["parts"] for p in to_cut) if to_cut else plan["parts"]
        if made > MAX_FIT_PARTS:
            too_big = _t("fit.of_parts", count=len(to_cut), now=now) if to_cut else ""
            return {"status": "advice",
                    "detail": _t("fit.too_many", count=made, printer=_the(profile), too_big=too_big)}
        res = self.cut_to_fit(printer_id=profile.get("id", ""), build_mm=profile["build_mm"], scale_unit=scale_unit)
        fit = res.get("fit") or {}
        parts = fit.get("parts") or plan["parts"]
        if to_cut:
            detail = _t("fit.cut_some", cut=len(to_cut), now=now, printer=_the(profile), parts=parts)
        else:
            ways = [_t("fit.way." + axis, n=n) for n, axis in zip(plan["counts"], ("x", "y", "z")) if n > 1]
            detail = _t("fit.cut", count=parts, ways=" × ".join(ways), printer=_the(profile))
        try:
            laid = self.lay_out(printer_id=profile.get("id", ""), build_mm=profile["build_mm"], scale_unit=scale_unit)
            plates = (laid.get("layout") or {}).get("plates") or 1
            if not laid.get("unchanged"):
                detail += _t("fit.laid_plates", plates=plates) if plates > 1 else _t("fit.laid")
        except ServiceError:
            detail += _t("fit.lay_them")
        return {"status": "done", "detail": detail}

    def _flow_colours(self, profile, holds=0, **_):
        from engine import colour_service as CS
        from engine import printers as P

        st = self.current
        if profile["technology"] == "resin":
            return {"status": "skipped", "detail": _t("colours.resin")}
        source = self._colour_source(st)
        paint = st.paint
        if source is None and paint is None:
            return {"status": "skipped", "detail": _t("colours.none")}
        # A paint already on the model was chosen (on the Colours card, or Full colour): it stays.
        if paint is not None and paint.get("mode") == "full":
            inks = len(paint.get("inks") or [])
            return {"status": "skipped", "detail": _t("colours.full", colours=len(paint["palette"]), count=inks)}
        machine = P.find(profile.get("id", "")) if profile.get("id") else None
        try:
            asked = int(holds or 0)
        except (TypeError, ValueError):
            asked = 0
        # What the owner said it holds (Print check), else as sold.
        slots = min(asked, CS.MAX_COUNT) if asked > 0 else P.filament_slots(machine)
        if machine is None and asked <= 0:
            return {"status": "advice", "need": "printer", "detail": _t("colours.no_printer")}
        if paint is not None:
            count = len(paint["palette"])
            if count <= slots:
                return {"status": "skipped", "detail": _t("colours.painted", count=count, printer=_the(profile))}
            return {"status": "advice",
                    "detail": _t("colours.too_many", painted=count, printer=_the(profile), slots=slots, extra=count - slots)}
        if slots < 2:
            return {"status": "skipped", "detail": _t("colours.one_slot", printer=_the(profile, start=True))}
        res = self.reduce_colours(count=slots)
        if not res.get("success"):
            return {"status": "kept", "detail": res.get("reason") or _t("colours.unchanged")}
        made = len((self.current.paint or {}).get("palette") or [])
        kept = _t("colours.kept_texture") if source == "texture" else _t("colours.kept_own")
        holds_said = (_t("colours.as_many", printer=_the(profile)) if made == slots
                      else _t("colours.holds", printer=_the(profile), slots=slots))
        return {"status": "done", "detail": _t("colours.done", count=made, holds=holds_said, kept=kept)}

    def _flow_slicer(self, profile, scale_unit="mm", slicer_id="", align_origin=True, report=(), **_):
        from engine import slicers as S

        # Another program is started only with a model worth slicing.
        wrong = self._wrong_size(scale_unit)
        if wrong:
            return {"status": "advice", "detail": _t("slicer.not_opened", why=wrong)}
        failed = next((e for e in report if e.get("status") == "failed"), None)
        if failed is not None:
            return {"status": "advice", "detail": _t("slicer.failed", step=failed["title"])}
        check = next((e for e in report if e.get("id") == "check"), None)
        if check is not None and BIGGER in ((check.get("report") or {}).get("issue_ids") or []):
            return {"status": "advice", "detail": _t("slicer.too_big", printer=_the(profile))}
        kind = "resin" if profile["technology"] == "resin" else "fdm"
        found = S.find()
        asked = next((s for s in found if s["id"] == str(slicer_id or "")), None)
        chosen = asked if asked is not None and asked["kind"] == kind else next((s for s in found if s["kind"] == kind), None)
        if chosen is None:
            return {"status": "advice", "detail": _t("slicer.none_resin" if kind == "resin" else "slicer.none_filament")}
        res = self.open_in_slicer(chosen["id"], scale_unit=scale_unit, align_origin=align_origin)
        detail = _t("slicer.opened" if res.get("started") else "slicer.saved", name=chosen["name"],
                    format=chosen["format"].upper())
        if asked is not None and asked is not chosen:
            detail += _t("slicer.other_kind_resin" if asked["kind"] == "resin" else "slicer.other_kind_filament",
                         asked=asked["name"], used=chosen["name"])
        if res.get("plates_note"):
            detail += " " + res["plates_note"]
        return {"status": "done", "detail": detail, "path": res.get("path")}

    def _flow_hollow(self, profile, scale_unit="mm", price_l=0.0, **_):
        if profile["technology"] != "resin":
            return {"status": "skipped", "detail": _t("hollow.filament")}
        if self._hollowed_already():
            return {"status": "skipped", "detail": _t("hollow.already")}
        doubt = self._size_doubt(scale_unit)
        if doubt:
            return doubt
        preview = self.hollow_preview(scale_unit=scale_unit, price_per_litre=price_l)["hollow"]
        if not preview["cavities"]:
            return {"status": "skipped", "detail": preview["note"]}
        res = self.hollow_model(scale_unit=scale_unit, price_per_litre=price_l)
        done = res["hollow"]
        detail = _t("hollow.done", wall=_g(done["wall_mm"]), count=done["holes"], solid=_g(done["solid_ml"]),
                    hollow=_g(done["hollow_ml"]))
        if done.get("cup_warning"):
            detail += " " + done["cup_warning"]
        return {"status": "done", "detail": detail}

    def _wrong_size(self, scale_unit="mm"):
        """Why the model's size is plainly wrong, in words ("at 0.06 mm on its longest side..."), or None."""
        from engine import units as UNITS
        largest = float(np.asarray(self.current.mesh.extents, float).max()) * self._unit_mm(scale_unit)
        if UNITS.looks_wrong(largest):
            return _t("size_wrong", mm=_fig(f"{largest:.3g}"))
        return None

    def _size_doubt(self, scale_unit="mm"):
        """What to say instead of measuring a model whose size is plainly wrong, or None."""
        wrong = self._wrong_size(scale_unit)
        if wrong:
            return {"status": "skipped", "reason": SIZE_WRONG, "detail": _t("not_measured", why=wrong)}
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
            return {"status": "advice", "detail": _t("check.apart", count=parts)}
        rep = res["report"]
        return {"status": "done" if rep["printable"] else "advice", "detail": rep["verdict"],
                "report": {"printable": rep["printable"], "verdict": rep["verdict"],
                           "issues": [i["title"] for i in rep["issues"]],
                           "issue_ids": [i.get("id") for i in rep["issues"]]}}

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
        amount = (_t("cost.resin", ml=_g(e["ml"])) if e["technology"] == "resin"
                  else _t("cost.filament", g=_g(e.get("total_g", e["grams"])), material=e["material"]))
        return {"status": "done", "detail": _t("cost.about", amount=amount, duration=e["duration"]), "estimate": e}
