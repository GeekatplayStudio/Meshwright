"""
"For my model" for the service: plain facts about the open model, handed to the rules in
engine/filament_fit.py. Reads the model only; nothing here changes it, the printer or a setting.
"""
from __future__ import annotations

import weakref
from contextlib import nullcontext

from engine import filament_fit as FF
from engine import i18n


class FilamentFitMixin:
    """MeshService: which filaments or resins suit a part on one printer."""

    def _measured_walls(self, st, tell: bool = False):
        """Wall thickness over the surface in the model's own units, measured once for each model
        (the unit can change between questions), or None when the model is not a closed solid.
        `tell`: show it as a job of its own."""
        from engine import printability as PA

        kept = getattr(self, "_compare_walls", None)
        if kept is not None and kept[0]() is st.mesh:
            return kept[1]
        with self._job("compare", i18n.t("engine.filament_fit_service.measuring_walls"), faces=len(st.mesh.faces)) if tell else nullcontext():
            found = PA._wall_thickness(st.mesh)
        raw = None if found is None else found["thickness"]
        self._compare_walls = (weakref.ref(st.mesh), raw)      # without keeping the model alive once it is gone
        return raw

    def _fit_model(self, printer_id: str, unit: str) -> dict | None:
        """The open model's size and thin walls against this printer; None when no model is open."""
        from engine import compare as CMP
        from engine import printers as P
        from engine import units as UNITS

        if self.mesh is None:
            return None
        st = self._require()
        profile = P.profile(printer_id=printer_id)
        mm = float(UNITS.UNITS[unit][1])
        _, lows, highs = self._parts(st)
        sizes = (highs - lows) * mm
        walls = self._measured_walls(st, tell=True)
        walls = None if walls is None else walls * mm
        detail, plate = CMP.detail(walls, profile), CMP.fit(sizes, profile.get("build_mm"))
        limits = FF.rules()["limits"]
        largest = float(sizes.max())
        whole = (highs.max(axis=0) - lows.min(axis=0)) * mm
        return {
            "size_mm": [round(float(v), 1) for v in whole],
            "parts": len(sizes),
            "unit_doubtful": bool(UNITS.looks_wrong(float(whole.max()))),
            "fits_plate": plate["fits"] if plate else None,
            "build_mm": plate["build_mm"] if plate else None,
            "large": largest >= limits["large_mm"],
            "thin_share": None if detail is None else round(detail["lost_share"] + detail["fragile_share"], 4),
            "thin_below_mm": round(float(profile.get("fragile_below_mm") or profile["min_feature_mm"]), 3),
            "thin": None if detail is None else detail["lost_share"] + detail["fragile_share"] >= limits["thin_share"],
        }

    def filament_fit(self, printer_id: str = "", needs=None, feel: str = "any", hottest_c=None, limits=None,
                     scale_unit: str = "mm") -> dict:
        """
        The kinds and products that fit this part on this printer, fit with care, or do not
        (engine/filament_fit.py). Works without a model, then only from the answers and the printer.
        Nothing is ranked or chosen, and nothing changes.
        """
        from engine import validation as V

        unit = V.choice(scale_unit, "scale_unit", ("mm", "cm", "in"), "mm")
        printer_id = printer_id or getattr(self, "_panel_printer", "")
        chosen = FF.printer(printer_id, limits)                # refuses in words before anything is measured
        with self.lock:
            model = self._fit_model(chosen["id"], unit)
        return FF.check(chosen["id"], needs, feel, hottest_c, limits, model)
