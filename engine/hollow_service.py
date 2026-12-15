"""
MeshService's hollowing for resin (roadmap 2.7.0): how much it saves first, then the
model hollowed with its drain holes (and plugs, if wanted) as one undo step, and more
drain holes where a person clicks (engine/hollow.py does the work).
"""
from __future__ import annotations

import numpy as np
import trimesh

from engine import validation as V


class HollowMixin:
    """hollow_preview, hollow_model, add_drain_hole."""

    # The last plan worked out: (mesh, wall, mm a unit, plan). Previewing then hollowing at
    # the same wall works it out once. Keyed on the mesh object itself, not the state id:
    # ids start again at 1 for each model opened.
    _hollow_cache = None
    _HOLLOW_MEMORY = ("There is not enough memory to hollow a model this big at this wall. Choose a thicker wall, "
                      "or close other models and try again.")

    def _hollow_args(self, wall_mm, scale_unit):
        from engine import hollow as H

        wall = float(V.number(wall_mm, "wall_mm", H.WALL_MIN_MM, H.WALL_MAX_MM, H.WALL_MM))
        return wall, self._unit_mm(scale_unit)

    def _hollowed_already(self) -> bool:
        """Whether the model on screen is hollow already (back to where it was opened)."""
        for state in reversed(self._states):
            if state.operation in ("load", "revert", "recover"):
                return False
            if state.operation == "hollow":
                return True
        return False

    def _hollow_plan(self, st, wall: float, mm: float) -> dict:
        from engine import hollow as H
        from engine.service import ServiceError

        cache = self._hollow_cache
        if cache is not None and cache[0] is st.mesh and cache[1] == round(wall, 4) and cache[2] == mm:
            return cache[3]
        if self._hollowed_already():
            raise ServiceError("The model is hollow already. To change the wall, Undo the hollowing and hollow it "
                               "again; to add a drain hole, press Add a drain hole and click on the model.")
        if not st.mesh.is_watertight:
            raise ServiceError("This model is not a closed solid, so it has no inside to hollow. Press Repair first, "
                               "then hollow it.")
        try:
            out = H.plan(st.mesh.vertices, st.mesh.faces, wall_mm=wall, unit_mm=mm)
        except H.HollowError as why:
            raise ServiceError(str(why))
        except MemoryError:
            raise ServiceError(self._HOLLOW_MEMORY)
        self._hollow_cache = (st.mesh, round(wall, 4), mm, out)
        return out

    def _hollow_summary(self, plan: dict, price_per_litre: float, holes_per_cavity: int) -> dict:
        from engine import hollow as H

        saved = H.saved_words(plan, price_per_litre=price_per_litre)
        return {
            **saved,
            "wall_mm": plan["wall"]["asked_mm"], "thinnest_mm": plan["wall"]["min_mm"],
            "mean_mm": plan["wall"]["mean_mm"], "cavities": len(plan["cavities"]),
            "holes": len(plan["cavities"]) * int(holes_per_cavity),
            "cups": len(plan["cups"]), "cup_warning": H.cup_warning(plan["cups"]),
            "note": H.thin_note(plan), "voxel_mm": plan["voxel_mm"], "relevelled": plan["relevelled"],
            "buried": plan["buried_parts"], "seconds": plan["seconds"],
            # The inner wall's triangles, as marching cubes made them and as kept (simplified
            # where the wall still held, HOLLOW.md §3.6).
            "inner_faces": plan["shell"]["faces"], "inner_faces_made": plan["shell"]["faces_made"],
        }

    def hollow_preview(self, wall_mm=None, scale_unit: str = "mm", price_per_litre: float = 0.0,
                       holes_per_cavity: int = 2) -> dict:
        """
        What hollowing to a wall `wall_mm` thick (default 2) would save, without changing
        the model: resin in ml before and after (and money, with `price_per_litre`), the
        thinnest wall it measures, how many hollows (cavities) and drain holes, and a
        warning when the model is hollow underneath, open towards the build plate.
        """
        holes = int(V.number(holes_per_cavity, "holes_per_cavity", 1, 2, 2))
        price = float(V.number(price_per_litre, "price_per_litre", 0.0, 100000.0, 0.0))
        with self.lock:
            st = self._require()
            wall, mm = self._hollow_args(wall_mm, scale_unit)
            with self._job("hollow", "Working out the hollow", faces=len(st.mesh.faces)):
                plan = self._hollow_plan(st, wall, mm)
            return {"success": True, "state_id": st.id, "hollow": self._hollow_summary(plan, price, holes)}

    def _face_values(self, st):
        """The per-face layers to carry: {name: array}, and the paint's layer names."""
        values = {}
        if st.rgb is not None and len(st.rgb) == len(st.mesh.faces):
            values["rgb"] = np.asarray(st.rgb)
        layers = self._layers(st.paint)
        if layers is not None:
            values["paint"] = np.asarray(layers)
        return values

    def _paint_from(self, st, columns):
        """The paint dict for new faces, from its layer columns (as plinth does)."""
        if columns is None or st.paint is None:
            return None
        paint = dict(st.paint)
        present = [key for key in self.PAINT_LAYERS if key in st.paint]
        columns = np.asarray(columns).reshape(len(columns), -1)
        for column, key in enumerate(present):
            paint[key] = np.ascontiguousarray(columns[:, column])
        return paint

    def _commit_drilled(self, st, out, operation: str, detail: dict, extra=None):
        """Commit drilled geometry (`out` from hollow.drill), plus `extra` (vertices,
        faces) such as plugs, which take the values of the nearest face."""
        from scipy.spatial import cKDTree

        v, f = out["vertices"], out["faces"]
        values = dict(out["face_values"])
        uv = out["corner_uv"]
        if extra is not None and len(extra[1]):
            ev, ef = extra
            centres = v[f].mean(axis=1)
            _, near = cKDTree(centres).query(np.asarray(ev)[ef].mean(axis=1))
            values = {k: np.concatenate([a, a[near]]) for k, a in values.items()}
            if uv is not None:
                uv = np.concatenate([uv, uv[near].mean(axis=1, keepdims=True).repeat(3, axis=1)])
            f = np.vstack([f, np.asarray(ef, dtype=np.int64) + len(v)])
            v = np.vstack([v, ev])
        return self._commit(trimesh.Trimesh(v, f, process=False), operation, detail, guard=False, uv=uv,
                            rgb=values.get("rgb"), paint=self._paint_from(st, values.get("paint")))

    def hollow_model(self, wall_mm=None, drain_mm=None, holes_per_cavity: int = 2, plugs: bool = False,
                     scale_unit: str = "mm", price_per_litre: float = 0.0) -> dict:
        """
        Hollow the model for a resin printer: a wall `wall_mm` thick (default 2) all
        round, every hollow drained by `holes_per_cavity` holes `drain_mm` across
        (default 3): one at its lowest point, near the build plate, and with two one at
        its highest to let the air in. `plugs` adds a plug for each hole beside the model,
        to glue in after washing and curing. The model's outside is not changed except at
        the holes. One Undo takes it all back.
        """
        from engine import hollow as H
        from engine.service import ServiceError

        holes = int(V.number(holes_per_cavity, "holes_per_cavity", 1, 2, 2))
        drain = float(V.number(drain_mm, "drain_mm", H.DRAIN_MIN_MM, H.DRAIN_MAX_MM, H.DRAIN_MM))
        price = float(V.number(price_per_litre, "price_per_litre", 0.0, 100000.0, 0.0))
        with_plugs = V.boolean(plugs, False)
        with self.lock:
            st = self._require()
            wall, mm = self._hollow_args(wall_mm, scale_unit)
            try:
                res, summary = self._hollow_now(st, wall, mm, drain, holes, with_plugs, price)
            except MemoryError:
                raise ServiceError(self._HOLLOW_MEMORY + " Nothing was changed.")
            finally:
                self._hollow_cache = None                       # its arrays are not needed now
            res["hollow"] = summary
            return res

    def _hollow_now(self, st, wall, mm, drain, holes, with_plugs, price):
        from engine import hollow as H
        from engine.service import ServiceError

        with self._job("hollow", "Hollowing the model", faces=len(st.mesh.faces)):
            plan = self._hollow_plan(st, wall, mm)
            if not plan["cavities"]:
                raise ServiceError(H.thin_note(plan) + " Nothing was changed.")
            from scipy.spatial import cKDTree

            ov = np.asarray(st.mesh.vertices, dtype=np.float64)
            of = np.asarray(st.mesh.faces, dtype=np.int64)
            values = self._face_values(st)
            st_uv = np.asarray(st.uv, dtype=np.float64) if st.uv is not None and len(st.uv) == len(of) else None
            if len(plan["buried"]):
                # Parts wholly inside another would lie loose in the hollow: out they go.
                keep = np.ones(len(of), dtype=bool)
                keep[plan["buried"]] = False
                values = {k: a[keep] for k, a in values.items()}
                st_uv = st_uv[keep] if st_uv is not None else None
                of = of[keep]
                used = np.unique(of)
                remap = np.full(len(ov), -1, dtype=np.int64)
                remap[used] = np.arange(len(used))
                ov, of = ov[used], remap[of]
            iv, inf = plan["inner_vertices"], plan["inner_faces"]
            v = np.vstack([ov, iv])
            f = np.vstack([of, inf + len(ov)])
            # The hollow's own faces take the values of the nearest face of the model
            # (never seen, but every face has a colour and a filament).
            _, near = cKDTree(ov[of].mean(axis=1)).query(iv[inf].mean(axis=1))
            values = {k: np.concatenate([a, a[near]]) for k, a in values.items()}
            uv = None
            if st_uv is not None:
                uv = np.concatenate([st_uv, st_uv[near].mean(axis=1, keepdims=True).repeat(3, axis=1)])
            try:
                out = H.drill(v, f, H.drain_points(plan, holes), unit_mm=mm, drain_mm=drain,
                              outer_faces=len(of), face_values=values, corner_uv=uv)
            except H.HollowError as why:
                raise ServiceError(f"{why} Nothing was changed.")
            extra = None
            if with_plugs and out["holes"]:
                extra = H.plugs(out["holes"], unit_mm=mm, drain_mm=drain,
                                bounds=[out["vertices"].min(axis=0), out["vertices"].max(axis=0)])
            summary = self._hollow_summary(plan, price, holes)
            summary.update(holes=len(out["holes"]), drain_mm=drain, plugs=len(out["holes"]) if extra else 0)
            detail = {"wall_mm": wall, "thinnest_mm": summary["thinnest_mm"], "saved_ml": summary["saved_ml"],
                      "holes": summary["holes"], "drain_mm": drain}
            said = (f"Hollowed the model to a {wall:g} mm wall (thinnest {summary['thinnest_mm']:g} mm), with "
                    f"{summary['holes']} drain hole{'s' if summary['holes'] != 1 else ''} of {drain:g} mm: it "
                    f"takes {summary['hollow_ml']:g} ml of resin instead of {summary['solid_ml']:g} ml")
            if extra:
                said += f", and {summary['plugs']} plug{'s' if summary['plugs'] != 1 else ''} beside it"
            self.log(said, "ok")
            if summary["buried"]:
                n = summary["buried"]
                self.log(f"Took out {n} part{'s' if n != 1 else ''} hidden inside the model: in the hollow "
                         f"{'they' if n != 1 else 'it'} would have been loose.", "warn")
            if summary["cup_warning"]:
                self.log(summary["cup_warning"], "warn")
            res = self._commit_drilled(st, out, "hollow", detail, extra)
        return res, summary

    def add_drain_hole(self, x: float, y: float, z: float, nx: float, ny: float, nz: float, drain_mm=None,
                       plug: bool = False, scale_unit: str = "mm") -> dict:
        """
        Another drain hole where a person clicked on a hollow model: (x, y, z) on its
        outside, (nx, ny, nz) the outward normal there, `drain_mm` across (default 3).
        Refused where there is no hollow behind the spot. `plug` adds a plug for it
        beside the model. One Undo takes it back.
        """
        from engine import hollow as H
        from engine.service import ServiceError

        drain = float(V.number(drain_mm, "drain_mm", H.DRAIN_MIN_MM, H.DRAIN_MAX_MM, H.DRAIN_MM))
        point = [float(V.number(c, "point", -1e9, 1e9, 0.0)) for c in (x, y, z)]
        normal = [float(V.number(c, "normal", -1e9, 1e9, 0.0)) for c in (nx, ny, nz)]
        with_plug = V.boolean(plug, False)
        with self.lock:
            st = self._require()
            mm = self._unit_mm(scale_unit)
            # No look at the history: a model hollowed elsewhere, or saved and opened again,
            # takes holes too. drain_at refuses where there is no hollow behind the spot.
            with self._job("add_drain", "Drilling the drain hole", faces=len(st.mesh.faces)):
                try:
                    hole = H.drain_at(st.mesh.vertices, st.mesh.faces, point, normal, unit_mm=mm)
                    uv = np.asarray(st.uv, dtype=np.float64) if st.uv is not None and \
                        len(st.uv) == len(st.mesh.faces) else None
                    out = H.drill(st.mesh.vertices, st.mesh.faces, [hole], unit_mm=mm, drain_mm=drain,
                                  face_values=self._face_values(st), corner_uv=uv)
                except H.HollowError as why:
                    raise ServiceError(str(why))
                except MemoryError:
                    raise ServiceError("There is not enough memory to drill this model. Close other models and "
                                       "try again.")
                extra = None
                if with_plug and out["holes"]:
                    extra = H.plugs(out["holes"], unit_mm=mm, drain_mm=drain,
                                    bounds=[out["vertices"].min(axis=0), out["vertices"].max(axis=0)])
                depth = out["holes"][0]["depth_mm"] if out["holes"] else 0.0
                self.log(f"Drilled a {drain:g} mm drain hole through a {depth:g} mm wall"
                         + (", with a plug beside the model" if extra else ""), "ok")
                res = self._commit_drilled(st, out, "add_drain", {"drain_mm": drain, "depth_mm": depth}, extra)
            res["drain"] = {"drain_mm": drain, "depth_mm": depth, "plug": bool(extra)}
            return res
