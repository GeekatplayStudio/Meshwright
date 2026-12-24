"""Non-destructive fur preview and multipart export for the current model."""
import contextlib
import copy
import json
import os
import re

import numpy as np

from engine import colour_export, filament_colours, fur, fur_slicer
from engine import validation as V
from engine.version import __version__


class FurMixin:
    def _fur_selection(self, st, a, mm):
        mask = np.ones(len(st.mesh.faces), dtype=bool)
        if "side" in a:
            side = a["side"]
            if side not in ("+x", "-x", "+y", "-y", "+z", "-z"):
                raise ValueError("Choose an axis such as +z for the fur side.")
            threshold = np.cos(np.radians(fur._number(a.get("angle", 45), "Angle", 0, 89)))
            mask &= st.mesh.face_normals[:, "xyz".index(side[1])] * (1 if side[0] == "+" else -1) >= threshold - 1e-9
        if "part" in a:
            rows = self._parts(st)[0]
            if type(a["part"]) is not int or not 1 <= a["part"] <= len(rows):
                raise ValueError("Choose an existing part, numbered from 1.")
            part = np.zeros_like(mask)
            part[rows[a["part"] - 1]] = True
            mask &= part
        if "only" in a:
            only = a["only"]
            if not isinstance(only, dict) or not only or None in only.values() or set(only) - {"hue", "brightness", "saturation", "filament", "swatches"}:
                raise ValueError("Choose a colour range, swatches or a filament.")
            if not st.paint and ("filament" in only or "swatches" in only):
                raise ValueError("Apply filament colours before selecting a filament or swatch.")
            mask &= self._only(st, only)
        if "points" in a:
            points = self._points(a["points"])
            if np.size(a["points"]) != points.size:
                raise ValueError("Use at most 2,000 brush points.")
            radius = fur._number(a.get("radius_mm", 3), "Brush radius (mm)", .01, 1000) / mm
            tree = self._centres(st)
            # Small strokes can use the cached face tree. For large, overlapping
            # discs, reverse the query to bound memory to one distance per face.
            if tree.query_ball_point(points, radius, return_length=True).sum() < 250000:
                stroke = np.zeros_like(mask)
                for hits in tree.query_ball_point(points, radius):
                    stroke[hits] = True
            else:
                from scipy.spatial import cKDTree
                near = cKDTree(points).query(tree.data, distance_upper_bound=np.nextafter(radius, np.inf), workers=-1)[0]
                stroke = np.isfinite(near)
            # Each point also takes the face it is on, when its disc misses that face's centre (a big
            # face), but not a face far away: a point off the model selects nothing.
            gap, nearest = tree.query(points)
            corners = st.mesh.vertices[st.mesh.faces[nearest]]
            reach = np.linalg.norm(corners - tree.data[nearest][:, None], axis=2).max(axis=1)
            stroke[nearest[gap <= radius + reach]] = True
            mask &= stroke
        if not mask.any():
            if a.get("filled"):
                raise ValueError(f'No part of the model is filament {a["only"]["filament"]} now. '
                                 "Pick another colour under On colour and grow the fur again.")
            if "only" in a:
                raise ValueError("Nothing in this fur area is on the colour it keeps to. Paint over that colour, "
                                 "or choose Any colour under On colour.")
            raise ValueError("No faces matched this fur area. Try another selection.")
        return mask

    def apply_fur(self, areas, scale_unit="mm", state_id=None):
        """Commit a validated recipe as one undo step, sharing the unchanged body."""
        from engine.service import ServiceError

        with self.lock:
            st = self._require()
            if state_id is not None and st.id != state_id:
                raise ServiceError("The model changed. Check the fur areas and apply them again.")
            if not isinstance(areas, list):
                raise ServiceError("Give between 1 and 31 fur areas.")
            # Kept as Cost, Print check and Save look it up: "MM" or " cm" are read the same way.
            scale_unit = self._unit_name(scale_unit)
            # Build what Cost, Print check and Save will build, so what they would refuse
            # (a body Manifold will not take) is refused here, while the areas are still in hand.
            measured = self._fur_run(areas, scale_unit, False, None, measure=True) if areas else None
            recipe = {"areas": copy.deepcopy(areas), "scale_unit": scale_unit} if areas else None
            if recipe != st.fur:
                st = self._push_paint(st, st.paint, "apply_fur", {"areas": len(areas)})
                st.fur = recipe
                if measured is not None:
                    self._fur_measured = (st.id, st.fur, measured)
            return self._result(st, preview=False)

    def list_fur(self):
        with self.lock:
            st = self._require()
            recipe = st.fur or {"areas": [], "scale_unit": "mm"}
            rows = []
            for i, area in enumerate(recipe["areas"], 1):
                info = {k: v for k, v in area.items() if k not in ("points", "strokes")}
                info.setdefault("name", f"Fur {i}")
                info.setdefault("style", "porcupine")
                rows.append({**info, "index": i, "strokes": len(area.get("strokes", []))})
            return {"success": True, "state_id": st.id, "scale_unit": recipe["scale_unit"], "areas": rows}

    def add_fur(self, area, scale_unit=None):
        from engine.service import ServiceError

        with self.lock:
            recipe = self._require().fur
            if recipe and scale_unit and self._unit_name(scale_unit) != recipe["scale_unit"]:
                raise ServiceError("Use the model unit shown by list_fur.")
            areas = list(recipe["areas"]) if recipe else []
            areas.append(area)
            self.apply_fur(areas, recipe["scale_unit"] if recipe else scale_unit or "mm")
            return self.list_fur()

    def remove_fur(self, index):
        from engine.service import ServiceError

        with self.lock:
            recipe = self._require().fur
            if not recipe or type(index) is not int or not 1 <= index <= len(recipe["areas"]):
                raise ServiceError("Choose an area number from list_fur.")
            areas = list(recipe["areas"])
            areas.pop(index - 1)
            self.apply_fur(areas, recipe["scale_unit"])
            return self.list_fur()

    # ------------------------------------------------------------------ slicer settings
    def fur_slicer_settings(self, areas=None, scale_unit="mm", slicer_id=""):
        """
        The slicer settings these fur areas need (engine/fur_slicer.py), and whether a
        settings file can be written for the slicer `slicer_id` (its id from list_slicers).
        Changes nothing.
        """
        from engine import fur_slicer
        from engine import slicers as SL
        summary = self._fur_run(areas, scale_unit, False, None)["areas"]
        found = SL.get(slicer_id) if slicer_id else None
        family = found["slicer"] if found else str(slicer_id or "").split("-")[0]
        out = fur_slicer.settings(summary, family)
        out.update(success=True, slicer=found["name"] if found else "",
                   preset=bool(found) and family in fur_slicer.PRESET_SLICERS and bool(out["rows"]))
        return out

    def fur_settings_preset(self, areas=None, scale_unit="mm", slicer_id="", printer_id=""):
        """
        The process preset for `slicer_id` and the printer `printer_id`, built on that
        slicer's own process for the printer: what Save slicer settings writes. Refuses,
        in words, what it cannot do (no such slicer, no printer chosen, no process found).
        """
        from engine import fur_slicer, printers
        from engine import slicers as SL
        from engine.service import ServiceError
        found = SL.get(slicer_id) if slicer_id else None
        if found is None:
            raise ServiceError("Choose the slicer you print with. Meshwright looks for its own settings "
                               "for your printer there.")
        if found["slicer"] not in fur_slicer.PRESET_SLICERS:
            raise ServiceError(f"{found['name']} does not read a settings file of this kind. Set the settings "
                               "listed under Slicer settings by hand.")
        out = fur_slicer.settings(self._fur_run(areas, scale_unit, False, None)["areas"], found["slicer"])
        if out["conflict"]:
            raise ServiceError(out["conflict"])
        if not out["rows"]:
            raise ServiceError("These fur areas need no special slicer settings: print with your usual ones.")
        machine = printers.find_or_refuse(printer_id) if printer_id else None
        if not machine or (machine.get("technology") or "fdm") != "fdm":
            raise ServiceError("Choose your filament printer under Print check first: the settings are made "
                               "for its own process in the slicer.")
        maker, model = str(machine.get("maker") or ""), str(machine.get("model") or "")
        nozzle = float(machine.get("nozzle_mm") or 0.4)
        layer = next((float(r["value"]) for r in out["rows"] if r["key"] == "layer_height"), None)
        base = fur_slicer.find_base(fur_slicer.profile_roots(found["exe"]), maker, model, nozzle, layer)
        if base is None:
            raise ServiceError(f"{found['name']} has no settings of its own for the {maker} {model} with a "
                               f"{nozzle:g} mm nozzle. Add the printer in {found['name']} first, or set the "
                               "settings listed under Slicer settings by hand.")
        name = fur_slicer.preset_name(base["name"])
        return {"success": True, "preset": fur_slicer.preset(base, out["rows"], name), "name": name,
                "base": base["name"], "slicer": found["name"], "rows": out["rows"], "notes": out["notes"]}

    def export_fur_settings(self, path, areas=None, scale_unit="mm", slicer_id="", printer_id=""):
        """Write the process preset (fur_settings_preset) as a JSON file at `path`."""
        from engine.service import ServiceError
        built = self.fur_settings_preset(areas, scale_unit, slicer_id, printer_id)
        path = V.output_path(path, ".json")
        temp = f"{path}.part"
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(built["preset"], handle, indent=4)
            os.replace(temp, path)
        except OSError as exc:
            with contextlib.suppress(OSError):
                os.remove(temp)
            raise ServiceError(f"The settings file could not be saved ({exc}). Choose another folder.") from exc
        slicer = built["slicer"]
        steps = [f"In {slicer}: File > Import > Import Configs…, and choose {os.path.basename(path)}.",
                 f"Pick \"{built['name']}\" as the process (it is listed under your own presets).",
                 "Open the fur 3MF and slice. The settings it changes are listed in the Fur card."]
        return {"success": True, "output_path": path, "name": built["name"], "base": built["base"],
                "slicer": slicer, "steps": steps, "rows": built["rows"]}

    def check_fur(self, areas=None, scale_unit="mm"):
        """Build what Save builds, and measure it, without writing: what it would refuse, refused now."""
        return self._fur_run(areas, scale_unit, False, None, measure=True)

    def fur_preview(self, areas=None, scale_unit="mm", shape=False, fit=False):
        """With `fit`, an area asking for more strands than the limit leaves it is shown at the
        highest density that fits, and `fitted` says which and to what: painting starts from
        settings that work, and the density is raised from there."""
        return self._fur_run(areas, scale_unit, shape, None, fit=fit)

    def export_fur(self, path, areas=None, scale_unit="mm"):
        return self._fur_run(areas, scale_unit, False, V.output_path(path, ".3mf"))

    def _fur_metrics(self, st):
        """Cache only the last applied recipe's measurements, never the generated meshes."""
        from engine.service import ServiceError

        cached = getattr(self, "_fur_measured", None)
        if not cached or cached[0] != st.id or cached[1] is not st.fur:
            try:
                measurements = self._fur_run(None, st.fur["scale_unit"], False, None, measure=True)
            except ServiceError as exc:
                # Fur kept through a repair or a simplify can stop fitting the changed model.
                raise ServiceError(f"The applied fur does not fit the model as it is now: {exc} "
                                   "Open Fur and hair to change the areas, or Undo.") from exc
            self._fur_measured = (st.id, st.fur, measurements)
        return self._fur_measured[2]

    def _fur_run(self, areas, scale_unit, shape, path, measure=False, fit=False):
        from engine import cost
        from engine.service import ServiceError

        with self.lock:
            st = self._require()
            if areas is None:
                if not st.fur:
                    raise ServiceError("No fur is applied to this model. Give the fur areas, or add some first.")
                areas, scale_unit = st.fur["areas"], st.fur["scale_unit"]
            mm = self._unit_mm(scale_unit)
            if st.paint and st.paint.get("mode") == "full":
                raise ServiceError("Full colour mixes are not supported by solid fur yet.")
            if not isinstance(areas, list) or not 1 <= len(areas) <= 31:
                raise ServiceError("Give between 1 and 31 fur areas.")
            palette = list(st.paint["palette"]) if st.paint else [{"name": "Body", "hex": "#B9BEC6"}]
            owners = np.zeros(len(st.mesh.faces), dtype=np.uint8)
            specs = []
            allowed = {"side", "angle", "part", "only", "points", "radius_mm", "name", "style",
                       "layer_mm", "first_layer_mm", "line_mm", "material", "price_per_kg",
                       "length_mm", "root_mm", "tip_mm", "density", "spread", "vary", "lift", "seed", "colour", "strokes",
                       "order", "fill", "fuzz"}
            try:
                passes = []
                def queue(order, owner, selection):
                    if type(order) is not int or order < 0:
                        raise ValueError("Give each stroke a non-negative paint order.")
                    passes.append((order, owner, selection))

                for i, a in enumerate(areas, 1):
                    if not isinstance(a, dict) or set(a) - allowed:
                        raise ValueError("Unknown fur area settings. Check the field names.")
                    colour = a.get("colour", "#975D3B")
                    name = a.get("name", f"Fur {i}")
                    if not isinstance(colour, str) or not re.fullmatch("#[0-9A-Fa-f]{6}", colour):
                        raise ValueError("Use a fur colour such as #975D3B.")
                    if not isinstance(name, str) or not name.strip() or len(name) > 80 or not name.isprintable():
                        raise ValueError("Use a short name for each fur area.")
                    if a.get("material", "") not in ("", *cost.MATERIALS):
                        raise ValueError("Choose a known filament material or leave it empty to use the body material.")
                    fur._number(a.get("price_per_kg", 0), "Price per kg", 0, 100000)
                    if "fuzz" in a and (a.get("style") != "fuzzy" or not isinstance(a["fuzz"], str)
                                        or a["fuzz"] not in fur_slicer.FUZZ):
                        raise ValueError("Fuzz is for fuzzy areas: felt, fur or shaggy.")
                    # All of one filament, kept as the area's own: brush strokes add to it.
                    fill = a.get("fill")
                    if fill is not None:
                        if (not isinstance(fill, dict) or set(fill) != {"filament"} or type(fill["filament"]) is not int
                                or any(key in a for key in ("side", "part", "points"))):
                            raise ValueError('Give a fill as {"filament": n}, alone or with brush strokes.')
                        queue(a.get("order", i), i, {"only": fill, "filled": True})
                    if "strokes" in a:
                        strokes = a["strokes"]
                        if (not isinstance(strokes, list) or not strokes or len(strokes) > 2000
                                or "points" in a):
                            raise ValueError("Paint at least one stroke in each brush area.")
                        count = 0
                        for stroke in strokes:
                            if (not isinstance(stroke, dict) or not isinstance(stroke.get("points"), list)
                                    or set(stroke) - {"points", "radius_mm", "order"}):
                                raise ValueError("Invalid brush stroke.")
                            if not stroke["points"]:
                                raise ValueError("A stroke must contain at least one point.")
                            count += len(stroke["points"])
                            if count > 2000:
                                raise ValueError("Use at most 2,000 points per brush area.")
                            queue(stroke.get("order", i), i, {**a, **stroke})
                    elif fill is None:
                        queue(a.get("order", i), i, a)
                    specs.append(dict(a, id=i, name=name, colour=colour))
                # Each stroke only replaces the faces it touches, even when returning to an older area.
                batches = []
                for _, owner, selection in sorted(passes, key=lambda item: item[0]):
                    if "strokes" in selection:
                        if (batches and batches[-1][0] == owner
                                and batches[-1][1].get("radius_mm") == selection.get("radius_mm")):
                            batches[-1][1]["points"].extend(selection["points"])
                            continue
                        selection = {**selection, "points": list(selection["points"])}
                    batches.append((owner, selection))
                for owner, selection in batches:
                    owners[self._fur_selection(st, selection, mm)] = owner
                fitted = {}
                while True:
                    try:
                        plans = fur.plan(st.mesh, owners, specs, unit_mm=mm)
                        break
                    except fur.TooManyStrands as exc:
                        if not fit or exc.density is None or exc.area_id in fitted:
                            raise
                        specs[exc.area_id - 1]["density"] = fitted[exc.area_id] = exc.density
                if not plans:
                    raise ValueError("Select faces with a non-zero surface area.")
                # Said at the first preview, not after the areas are painted and applied:
                # Save, Cost and Print check all need a closed body to join the strands to.
                if any(p["style"] != "fuzzy" for p in plans) and not st.mesh.is_watertight:
                    raise ValueError("This model is not a closed solid yet, and strands can only be joined to a "
                                     "closed one. Press Repair first, then add the fur.")
                if len(plans) + len(palette) > filament_colours.MAX_FILAMENTS:
                    raise ValueError("Too many filaments. Reduce the body palette or the number of fur areas.")
                summary, shapes, warnings = [], [], []
                for i, density in fitted.items():
                    warnings.append(f'{specs[i - 1]["name"]} is set to {density:g} strands per cm\u00b2, the most '
                                    f'that fits the {fur.MAX_STRANDS:,}-strand limit. Paint a smaller area to allow more.')
                has_hair = any(p["style"] == "hair" for p in plans)
                if has_hair:
                    warnings.append("Keep the exported orientation and scale. Check bridge cooling, continuous single "
                                    "lines and wall adhesion in the slicer. Disable adaptive layers.")
                if path or has_hair or measure:
                    added = fur.printable_parts(st.mesh, plans, mm)
                if len(plans) < len(areas):
                    warnings.append("Fully covered areas have no visible strands and use no filament.")
                if not st.paint and self._colour_source(st):
                    warnings.append("The body uses one filament. Reduce its colours first to retain them.")
                for p in plans:
                    spec = specs[p["id"] - 1]
                    palette.append({"name": spec["name"], "hex": spec["colour"]})
                    summary.append({"name": spec["name"], "colour": spec["colour"], "filament": len(palette),
                                    "style": p["style"]})
                    if p["style"] == "fuzzy":
                        summary[-1].update(faces=len(p["faces"]), area_mm2=p["area_mm2"],
                                           fuzz=spec.get("fuzz", "fur"))
                        warnings.append("Check fuzzy skin in the sliced layers. If the marks are missing, use the "
                                        "slicer's fuzzy skin brush over the indicated filament colour.")
                        if np.all(np.abs(st.mesh.face_normals[p["faces"], 2]) > .95):
                            warnings.append(f'{spec["name"]} is nearly horizontal. Try a side wall for visible texture.')
                        if shape:
                            from engine import material_areas
                            patch = material_areas._used_only(st.mesh.vertices, st.mesh.faces[p["faces"]])
                            shapes.append({**material_areas.shape(patch), "colour": spec["colour"], "fuzzy": True, "unit_mm": mm})
                        continue
                    summary[-1].update(count=len(p["roots"]), requested=p["requested"])
                    if np.any(p["tips"][:, 2] < p["roots"][:, 2] - 1e-6):
                        warnings.append("Downward strands may need supports.")
                    if p["style"] == "hair":
                        summary[-1].update({k: p[k] for k in ("span_mm", "line_mm", "layer_mm", "first_layer_mm")})
                        # The wall follows the shape: its outline's area times its height, not its box.
                        summary[-1]["wall_mm3"] = float(p["wall_area_mm2"] * (p["wall"][1, 2] - p["wall"][0, 2]))
                        summary[-1].update(rows=p["rows"], per_cm2=p["per_cm2"], dropped=dict(p["dropped"]),
                                           wall_closed=p["wall_closed"])
                        warnings.append(f'{spec["name"]} needs {p["layer_mm"]:g} mm layers, '
                                        f'{p["first_layer_mm"]:g} mm first layer and {p["line_mm"]:g} mm lines.')
                        left = p["dropped"]

                        def strands(n):
                            return "1 strand was" if n == 1 else f"{n:,} strands were"
                        if left["crossing"]:
                            warnings.append(f'{spec["name"]}: {strands(left["crossing"])} left out where they '
                                            "would cross each other, where the skin curves inwards.")
                        if left["body"]:
                            warnings.append(f'{spec["name"]}: {strands(left["body"])} left out because they '
                                            "would run into the model on the way to the wall, or lie a layer "
                                            "above or below it and be printed onto it.")
                        if left.get("areas"):
                            warnings.append(f'{spec["name"]}: {strands(left["areas"])} left out because another '
                                            "fur area is in their way to the wall.")
                        if left.get("wall"):
                            warnings.append(f'{spec["name"]}: {strands(left["wall"])} left out where their stretch '
                                            "of the cut-away wall would be too short to stand on its own.")
                        if not p["wall_closed"]:
                            warnings.append(f'{spec["name"]}: the cut-away wall goes only part of the way round, '
                                            "with a leg at each end so it stands. Print with a brim so it stays "
                                            "on the plate.")
                        if p.get("wall_with") and not p["wall_rings"]:
                            owner = specs[p["wall_with"][0] - 1]["name"]
                            warnings.append(f'{spec["name"]} is next to {owner}, so their strands share one cut-away '
                                            f'wall, printed in {owner}\'s colour.')
                        if left["long"]:
                            warnings.append(f'{spec["name"]}: {strands(left["long"])} left out because they would '
                                            "reach more than 60 mm. The wall stands on the bed, so it goes round "
                                            "anything wider below the hair.")
                        if left["flat"]:
                            worth = "1 strand's" if left["flat"] == 1 else f"{left['flat']:,} strands'"
                            warnings.append(f'{spec["name"]}: some of the painted area faces up or down (about '
                                            f"{worth} worth) and has no hair. Hair grows only from the upright sides.")
                    elif p["tip_mm"] < .8:
                        warnings.append("Tips below 0.8 mm may be shortened with a 0.4 mm nozzle.")
                    if p.get("under"):
                        warnings.append("Strands that would reach below the plate were left off, "
                                        "so the model still stands on it.")
                    if len(p["roots"]) < p["requested"] and p["style"] != "hair":
                        warnings.append("Spacing limited the number of strands.")
                    if shape:
                        item = {"roots": (p["roots"] / mm).tolist(), "tips": (p["tips"] / mm).tolist(),
                                "colour": spec["colour"]}
                        if p["style"] == "hair":
                            # `wall` stays the wall's box for older viewers; `wall_mesh` is the wall itself,
                            # which follows the shape, in the form material_areas.shape gives.
                            from engine import material_areas
                            # An area sharing another's wall has none of its own: an empty one is drawn.
                            solids = added[p["id"]]
                            v, f = fur.arrays(solids[1]) if len(solids) > 1 else (np.zeros((0, 3)), np.zeros((0, 3), int))
                            item.update(wall=(p["wall"] / mm).tolist(), width=p["line_mm"] / mm,
                                        height=p["layer_mm"] / mm,
                                        wall_mesh=material_areas.shape((np.asarray(v, dtype=np.float64) / mm, f)))
                        else:
                            item.update(root=p["root_mm"] / mm, tip=p["tip_mm"] / mm)
                        shapes.append(item)
                if measure:
                    from engine.fur_print import measure_parts
                    return measure_parts(st, mm, specs, plans, summary, palette, added)
                result = {"success": True, "state_id": st.id, "areas": summary, "warnings": list(dict.fromkeys(warnings)),
                          "strands": sum(row.get("count", 0) for row in summary), "limit": fur.MAX_STRANDS}
                if fitted:
                    result["fitted"] = [{"index": i - 1, "density": d} for i, d in fitted.items()]
                if shape:
                    result["shape"] = shapes
                if path:
                    with self._job("export", f"Saving {os.path.basename(path)}"):
                        states = st.paint["slots"].copy() if st.paint else np.zeros(len(owners), dtype=np.uint8)
                        parts = [{"name": "Body", "vertices": st.mesh.vertices * mm, "faces": st.mesh.faces,
                                      "states": states, "filament": 1}]
                        for row, plan in zip(summary, plans):
                            if plan["style"] == "fuzzy":
                                if "fuzzy" not in parts[0]:
                                    parts[0]["fuzzy"] = np.zeros(len(owners), dtype=bool)
                                parts[0]["fuzzy"][plan["faces"]] = True
                                states[plan["faces"]] = row["filament"]
                                continue
                            for index, solid in enumerate(added[plan["id"]]):
                                v, f = fur.arrays(solid)
                                name = row["name"] + (" - Cut away wall" if index else "")
                                parts.append({"name": name, "filament": row["filament"], "vertices": v, "faces": f,
                                              "states": np.full(len(f), row["filament"], dtype=np.uint8)})
                        # This is a third-party model, not a native printer project.
                        # Bambu Studio's CLI can crash when loading the latter without
                        # a complete printer profile. Leave printer settings to the user.
                        colour_export.write_parts_3mf(
                            parts, palette, path, application=f"Meshwright-{__version__}",
                            project_settings={"filament_colour": [entry["hex"] for entry in palette]},
                            tools=len(palette))
                    self._remember_save(path, "3mf")
                    result["output_path"] = path
                return result
            except (ValueError, OSError) as exc:
                raise ServiceError(str(exc)) from exc
