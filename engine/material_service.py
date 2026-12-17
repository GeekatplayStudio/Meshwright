"""
MeshService's material areas: what a model in one or more skins and an inside, a filament
each, would be (and how it looks cut open), then those parts saved as one 3MF
(engine/material_areas.py does the work). Neither changes the model.
"""
from __future__ import annotations

import os
import time

import numpy as np

from engine import validation as V


class MaterialMixin:
    """material_preview, export_materials."""

    # The last split worked out: (mesh, the thicknesses, added outside, mm a unit, split).
    # Looking then saving works it out once, and a change of filament or colour not at all.
    # Keyed on the mesh object itself, not the state id: ids start again at 1 for each model
    # opened.
    _material_cache = None

    def _material_split(self, st, asked, add_outside, scale_unit) -> dict:
        from engine import material_areas as M
        from engine.service import ServiceError

        mm = self._unit_mm(scale_unit)
        key = (tuple(p["mm"] for p in asked[:-1]), add_outside, mm)
        cache = self._material_cache
        if cache is not None and cache[0] is st.mesh and cache[1:4] == key:
            return cache[4]
        self._material_cache = None
        try:
            if not st.mesh.is_watertight:
                raise M.MaterialError(M._WHY["open"])
            if not st.mesh.is_winding_consistent:
                raise M.MaterialError(M._WHY["inside-out"])
            eta = M.expected_seconds(st.mesh.extents * mm, len(st.mesh.faces), key[0], add_outside)
            with self._job("materials", "Finding the skins and the inside", faces=len(st.mesh.faces), eta=eta):
                out = M.split(st.mesh.vertices, st.mesh.faces, key[0], add_outside=add_outside, unit_mm=mm)
        except M.MaterialError as why:
            raise ServiceError(str(why)) from why
        except MemoryError:
            raise ServiceError("There is not enough memory to find the skins of a model this big. Choose thicker "
                               "skins, or close other models and try again.") from None
        self._material_cache = (st.mesh, *key, out)
        return out

    @staticmethod
    def _material_asked(skins, inside, add_outside) -> tuple:
        from engine import material_areas as M
        from engine.service import ServiceError

        outside = V.boolean(add_outside, False)
        try:
            return M.asked(skins, inside, outside), outside
        except M.MaterialError as why:
            raise ServiceError(str(why)) from why

    def _material_summary(self, st, asked: list, out: dict, outside: bool) -> dict:
        from engine import material_areas as M

        total = sum(out["mm3"])
        parts = [{**p, "cm3": round(mm3 / 1000.0, 2), "share": round(mm3 / total, 4) if total > 0 else 0.0,
                  "thinnest_mm": thin, "made": made is not None}
                 for p, mm3, thin, made in zip(asked, out["mm3"], out["thinnest_mm"], out["parts"])]
        missing = [p["name"] for p in parts if not p["made"]]
        note = ""
        if missing:
            deep = sum(p["mm"] for p in asked[1 if outside else 0:-1])
            names = ["the inside" if n == "Inside" else n for n in missing]
            listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
            note = (f"This model is nowhere thick enough for {listed}: its skins go {deep:g} mm deep from every side. "
                    "Choose thinner or fewer skins. If you have hollowed this model, use it as it was before.")
        return {"parts": parts, "add_outside": outside, "pieces": out["pieces"], "closed": out["closed"],
                "buried": out["buried_parts"], "overlap_cm3": round((out["overlap_mm3"] or 0.0) / 1000.0, 2),
                "overlap_unknown": out["overlap_mm3"] is None, "painted": st.paint is not None, "note": note,
                "can_save": len(parts) - len(missing) > 1, "doubts": M.doubts(asked), "seconds": out["seconds"]}

    def material_preview(self, skins=None, inside=None, add_outside: bool = False, scale_unit: str = "mm",
                         shape: bool = False) -> dict:
        """
        What the model would be in `skins`, a list from the outside in of {mm, filament,
        material, colour, infill, nozzle_mm}, round an `inside` given the same way without mm,
        without changing it: for each part its volume, its share and the thinnest it
        measures, and a note when the model is too thin for some of them. `add_outside`: the
        first skin is added on the outside, so the model grows by it all round. `shape`: the
        parts cut open too, for the window to draw.
        """
        from engine import material_areas as M

        asked, outside = self._material_asked(skins, inside, add_outside)
        with self.lock:
            st = self._require()
            out = self._material_split(st, asked, outside, scale_unit)
            res = {"success": True, "state_id": st.id, "materials": self._material_summary(st, asked, out, outside)}
            if V.boolean(shape, False):
                res["shape"] = [{**M.shape(half), "colour": p["colour"]}
                                for p, half in zip(asked, M.halves(out["parts"])) if half is not None]
            return res

    def export_materials(self, path: str, skins=None, inside=None, add_outside: bool = False,
                         scale_unit: str = "mm", align_origin: bool = True, check: bool = False) -> dict:
        """
        Save the model as a 3MF of parts, its skins from the outside in and its inside (as
        material_preview takes them), each given its filament number in the slicer. Infill and
        nozzle sizes are not in the file: `advice` says where to set them. The model on screen
        is not changed. `check`: work it out and refuse what would be refused, but write
        nothing (the window asks before its Save dialog).
        """
        from engine import material_areas as M
        from engine.colour_service import _cannot_write
        from engine.service import ServiceError

        asked, outside = self._material_asked(skins, inside, add_outside)
        with self.lock:
            st = self._require()
            p = None if V.boolean(check, False) else V.output_path(path, ".3mf")
            out = self._material_split(st, asked, outside, scale_unit)
            summary = self._material_summary(st, asked, out, outside)
            if not summary["can_save"]:
                raise ServiceError(summary["note"] + " Nothing was saved.")
            if p is None:
                return {"success": True, "state_id": st.id, "materials": summary}
            mm = self._unit_mm(scale_unit)
            made = [(a, part) for a, part in zip(asked, out["parts"]) if part is not None]
            outer = np.asarray(made[0][1][0]) * mm
            low, high = outer.min(axis=0), outer.max(axis=0)
            shift = np.zeros(3)
            if V.boolean(align_origin, True):
                # Centred on the plate and standing on it, as every export is: every part by the same step.
                shift = np.array([-(low[0] + high[0]) / 2.0, -(low[1] + high[1]) / 2.0, -low[2]])
            parts = [{"vertices": np.asarray(v) * mm + shift, "faces": f, "name": M.part_name(a),
                      "filament": a["filament"], "hex": a["colour"]} for a, (v, f) in made]
            with self._job("export", f"Saving {os.path.basename(p)}"):
                try:
                    faces = M.write_3mf(parts, p, whole=out["whole"])
                except OSError as why:
                    raise ServiceError(_cannot_write(p, why)) from why
            said = [{"name": part["name"], "filament": part["filament"]} for part in parts]
            self.log(f"Saved {os.path.basename(p)} in {len(parts)} parts: "
                     + ", ".join(f"{s['name']} in filament {s['filament']}" for s in said), "ok")
            if summary["note"]:
                self.log(summary["note"], "warn")
            if summary["painted"]:
                self.log("The filament colours painted in Colour printing are not in this file: here each part is one "
                         "filament.", "warn")
            self.history.append({"operation": "export_materials_3mf", "path": p, "time": time.strftime("%H:%M:%S")})
            self._remember_save(p, "3mf")
            return {"success": True, "state_id": st.id, "output_path": p, "filename": os.path.basename(p),
                    "format": "3MF", "face_count": faces, "file_size_mb": round(os.path.getsize(p) / 1048576.0, 2),
                    "dimensions_mm": [round(float(x), 2) for x in high - low], "materials": summary,
                    "parts": said, "advice": M.advice([a for a, _ in made])}
