"""
MeshService's overhang map and Stand for printing (engine/overhang.py,
engine/orient_print.py).

Looking changes nothing. Picking a way to stand the model is a turn like any other
(MeshService.rotate), one Undo step, so everything that follows a turn (texture,
colours, filaments, labels, the layout) follows this one too.
"""
from __future__ import annotations

import math
import time

import numpy as np

_REASON_WORDS = {
    "fewest_supports": "fewest supports",
    "balanced": "supports and height balanced",
    "steadiest": "steadiest on the plate",
    "gentlest_layers": "gentlest layers",
}


class OrientMixin:
    """overhang_map, orient_options, orient_for_print."""

    # The options for one model as it stands, printer, threshold and unit, so picking
    # one does not search again. Dropped with the model's other caches.
    _orient_cache = None

    def _orient_setup(self, printer_id, threshold_deg, scale_unit, technology=None, layer_mm=0.0):
        """
        (profile or None, technology, threshold, mm per model unit, how close to the
        plate a face prints in the first layer, the printer's build height or 0).
        `layer_mm` (0.01 to 2; else the printer's own) is the layer height typed in
        Print check, so the window's colours and these numbers agree.
        """
        from engine import overhang as OH
        from engine import printers as P
        from engine.service import ServiceError

        asked = str(printer_id or "")[:120]
        pid = asked or getattr(self, "_panel_printer", "") or ""
        profile = P.profile(printer_id=pid) if pid else None
        if asked and profile is not None and not profile.get("id"):
            raise ServiceError("That printer is not in Meshwright's list. Choose it in Print check (list_printers "
                               "for AI assistants), or leave the printer empty to use the one chosen there.")
        tech = str(technology or (profile["technology"] if profile else "fdm")).lower()
        try:
            wanted = float(threshold_deg or 0.0)
        except (TypeError, ValueError):
            wanted = float("nan")
        if isinstance(threshold_deg, bool) or not math.isfinite(wanted) or \
                (wanted and not OH.MIN_THRESHOLD_DEG <= wanted <= OH.MAX_THRESHOLD_DEG):
            raise ServiceError(f"Choose an overhang angle from {OH.MIN_THRESHOLD_DEG:g} to "
                               f"{OH.MAX_THRESHOLD_DEG:g} degrees from level, or 0 for the printer's own "
                               f"({OH.THRESHOLD_DEG['fdm']:g} for filament, {OH.THRESHOLD_DEG['resin']:g} for resin).")
        threshold = OH.threshold_for(tech, wanted)
        layer = float(profile.get("layer_mm") or 0.0) if profile else 0.0
        try:
            typed = float(layer_mm or 0.0)
        except (TypeError, ValueError):
            typed = 0.0
        if not isinstance(layer_mm, bool) and math.isfinite(typed) and 0.01 <= typed <= 2.0:
            layer = typed
        on_plate = layer if layer > 0 else OH.ON_PLATE_MM
        tall = float(profile["build_mm"][2]) if profile and profile.get("build_mm") and profile["build_mm"][2] else 0.0
        return profile, tech, threshold, self._unit_mm(scale_unit), on_plate, tall

    @staticmethod
    def _plain(measured: dict) -> dict:
        """A measurement as the window and the AI tools get it: rounded, no per-face array."""
        out = {
            "threshold_deg": measured["threshold_deg"],
            "up": measured["up"],
            "support_area_cm2": round(measured["projected_mm2"] / 100, 2),
            "support_area_mm2": measured["projected_mm2"],
            "overhang_area_cm2": round(measured["area_mm2"] / 100, 2),
            "support_volume_cm3": round(measured["support_volume_mm3"] / 1000, 1),
            "contact_area_cm2": round(measured["contact_mm2"] / 100, 2),
            "flat_area_cm2": round(measured["flat_mm2"] / 100, 2),
            "height_mm": round(measured["height_mm"], 1),
            "islands": int(measured.get("island_count", 0)),
            "island_points": measured.get("islands", []),
            "overhang_faces": int(measured["faces"]),
        }
        for key in ("reason", "matrix", "current", "held"):
            if key in measured:
                out[key] = measured[key]
        return out

    def _parts_note(self, st) -> str | None:
        """Said when the model is in several parts: they are stood together, as one."""
        count = len(self._parts(st)[0])
        if count < 2:
            return None
        return (f"The model is in {count} parts, and they are stood together as one: the shorter ones may end up "
                "in the air. To stand one part its own way, keep only that part (Pieces), stand it, then save it.")

    def overhang_map(self, printer_id: str = "", threshold_deg: float = 0.0, scale_unit: str = "mm",
                     layer_mm: float = 0.0) -> dict:
        """
        What would need supports with the model standing as it is now: faces facing
        down at less than `threshold_deg` from level (0: the printer's own, 45 for
        filament and 30 for resin; filament when no printer is chosen), their area
        and footprint, a rough support volume, the area on the plate, and islands
        (points that start in mid-air, model units). Changes nothing.
        """
        from engine import overhang as OH

        with self.lock:
            st = self._require()
            profile, technology, threshold, mm, on_plate, _ = self._orient_setup(printer_id, threshold_deg,
                                                                                 scale_unit, None, layer_mm)
            # No progress toast and no log line: under a second even at 700k faces, and the
            # card asks again after every edit while Show overhangs is on.
            measured = OH.measure(st.mesh, (0, 0, 1), threshold, mm, on_plate_mm=on_plate)
            out = self._plain(measured)
            out.update(technology=technology, printer=profile["name"] if profile else "")
            return {"success": True, "state_id": st.id, "overhang": out}

    def orient_options(self, printer_id: str = "", threshold_deg: float = 0.0, scale_unit: str = "mm",
                       technology: str | None = None, layer_mm: float = 0.0) -> dict:
        """
        Up to three ways to stand the model for printing, each with its numbers (as
        overhang_map), the reason it is offered (fewest_supports, balanced, then
        steadiest for filament or gentlest_layers for resin) and the turn that stands
        it so; and the way it stands now, measured the same. Changes nothing.
        """
        from engine import orient_print as OP

        with self.lock:
            st = self._require()
            profile, tech, threshold, mm, on_plate, tall = self._orient_setup(printer_id, threshold_deg,
                                                                              scale_unit, technology, layer_mm)
            mesh = st.mesh
            key = (st.id, st.gid, len(mesh.faces), tuple(np.nan_to_num(np.round(mesh.bounds.ravel(), 9))), tech,
                   threshold, mm, on_plate, tall)
            if self._orient_cache is not None and self._orient_cache[0] == key:
                found = self._orient_cache[1]
            else:
                began = time.perf_counter()
                with self._job("orient", "Trying ways to stand the model", faces=len(mesh.faces)):
                    found = OP.best(mesh, tech, threshold, mm, on_plate_mm=on_plate,
                                    max_height_mm=tall)
                self._orient_cache = (key, found)
                self.log(f"Tried {found['tried']} ways to stand the model in "
                         f"{time.perf_counter() - began:.1f} s", "info")
            out = {"options": [self._plain(o) for o in found["options"]], "current": self._plain(found["current"]),
                   "threshold_deg": threshold, "technology": tech, "printer": profile["name"] if profile else "",
                   "tried": found["tried"]}
            note = self._parts_note(st)
            if note:
                out["note"] = note
            return {"success": True, "state_id": st.id, "orient": out}

    def orient_for_print(self, choice: int = 1, printer_id: str = "", threshold_deg: float = 0.0,
                         scale_unit: str = "mm", technology: str | None = None, layer_mm: float = 0.0,
                         expect_state_id=None) -> dict:
        """
        Stand the model the way orient_options offers as `choice` (1 to 3): a turn
        about its centre, one Undo step. The same printer, threshold and unit as the
        options asked for give the same ones. `expect_state_id` (the state_id
        orient_options answered with) refuses when the model has changed since, so the
        way turned to is the way that was shown.
        """
        from engine.service import ServiceError

        if isinstance(choice, bool) or not isinstance(choice, (int, float, str)):
            number = 0
        else:
            try:
                number = float(choice)
            except ValueError:
                number = 0
            number = int(number) if float(number).is_integer() else 0
        with self.lock:
            if expect_state_id is not None and str(self._require().id) != str(expect_state_id):
                raise ServiceError("The model has changed since these ways were found. Find them again, then "
                                   "choose one.")
            offered = self.orient_options(printer_id, threshold_deg, scale_unit, technology, layer_mm)["orient"]
            count = len(offered["options"])
            if not 1 <= number <= count:
                raise ServiceError(f"Choose a way from 1 to {count}, as Stand for printing lists them.")
            option = offered["options"][number - 1]
            words = _REASON_WORDS.get(option["reason"], option["reason"])
            if option.get("current"):
                return {"success": True, "unchanged": True, "state_id": self.current.id,
                        "reason": f"The model already stands this way ({words}).", "orient": option}
            res = self.rotate(np.asarray(option["matrix"], dtype=np.float64))
            self.log(f"Stood the model for printing: {words}, {option['support_area_cm2']:g} cm² to support, "
                     f"{option['height_mm']:g} mm tall", "ok")
            res["orient"] = option
            if offered.get("note"):
                res["note"] = offered["note"]
            return res
