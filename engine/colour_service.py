"""
Colour printing for MeshService: reducing a model's colours to the filaments a
printer holds, and making its walls thick enough to print.

A model's colours come from one of two places — the texture it is wearing, read
through its UVs, or colours stored on the geometry itself — and are never changed by
anything here. What this produces is the *paint*: one filament number per face plus
the palette those numbers mean. The paint lives on the state beside the mesh, so it
is undone, redone and carried through repair like everything else, and it is what a
colour export writes.
"""
import time

import numpy as np

from engine import filament_colours as FC
from engine import validation as V

# Bambu's AMS takes four spools and chains to sixteen; a tool changer such as the
# P3C has seven heads. Two is the fewest that is still "colour".
MIN_COUNT, MAX_COUNT = 2, FC.MAX_FILAMENTS
# With nothing else to go on: two lines of a 0.4 mm nozzle.
DEFAULT_NOZZLE_MM = 0.4


def _fail(message: str):
    from engine.service import ServiceError
    raise ServiceError(message)


class ColourServiceMixin:
    """Methods for filament colours and printable wall thickness."""

    # Per-face data in the paint, each one byte a face:
    #   slots   the filament each face is printed in, 1-based
    #   swatch  which of the model's own colours (reduced to a few dozen) it is
    #   auto    the filament Meshwright first chose for it, which is what a brush
    #           set to "put back" restores
    PAINT_LAYERS = ("slots", "swatch", "auto")

    def _layers(self, paint):
        """The paint's per-face data as one (F, layers) array, to be carried as one."""
        if paint is None:
            return None
        return np.column_stack([paint[key] for key in self.PAINT_LAYERS if key in paint])

    @staticmethod
    def _swatch_table(paint, face_area) -> list:
        """Each swatch with the filament most of it is now printed in."""
        area = np.asarray(face_area, dtype=np.float64)
        total = float(area.sum()) or 1.0
        width = len(paint["palette"]) + 1
        swatch, slots = paint["swatch"].astype(np.int64), np.minimum(paint["slots"], width - 1).astype(np.int64)
        table = np.bincount(swatch * width + slots, weights=area,
                            minlength=(len(paint["swatches"]) + 1) * width).reshape(-1, width)
        out = []
        for entry in paint["swatches"]:
            row = table[int(entry["id"])]
            covered = float(row.sum())
            lead = int(np.argmax(row)) if covered > 0 else 0
            out.append(dict(entry, share=round(covered / total, 4), slot=lead,
                            split=bool(covered > 0 and row[lead] / covered < 0.9)))
        return out

    # ------------------------------------------------------------------ what there is
    def _colour_source(self, st) -> str | None:
        # The model's own colours win. A file only has them when it had no texture
        # of its own, so an image that happens to sit in the same folder — bound to
        # a layout Meshwright made up — must not be what gets printed.
        if st.rgb is not None:
            return "model"
        if st.uv is not None and getattr(self.materials, "albedo", None) is not None:
            return "texture"
        return None

    def _face_colours(self, st):
        source = self._colour_source(st)
        if source == "texture":
            return FC.from_texture(st.uv, self.materials.albedo)
        return st.rgb if source == "model" else None

    def _colour_summary(self, st) -> dict:
        source = self._colour_source(st)
        out = {"available": source is not None, "source": source, "paint": None}
        if st.paint is not None:
            out["paint"] = {key: value for key, value in st.paint.items() if key not in self.PAINT_LAYERS}
            out["paint"]["count"] = len(st.paint["palette"])
        return out

    def colour_info(self) -> dict:
        """What colour this model carries and how it is currently painted. Changes nothing."""
        with self.lock:
            st = self._require()
            return {"success": True, "state_id": st.id, "colours": self._colour_summary(st)}

    # ------------------------------------------------------------------ states
    def _push_paint(self, st, paint, operation: str, detail: dict | None = None):
        """
        A new undo step that changes the paint and nothing else.

        The mesh, its analysis and its UVs are the same objects as before — the
        geometry has not moved, so there is nothing to re-measure and nothing to
        snapshot for crash recovery.
        """
        from engine.service import UNDO_DEPTH, _State

        new = _State(self._next_id, st.mesh, st.analysis, operation, st.shells,
                     uv=st.uv, rgb=st.rgb, paint=paint)
        self._next_id += 1
        self._states.append(new)
        if len(self._states) > UNDO_DEPTH:
            self._states.pop(0)
        self._redo.clear()
        entry = {"state_id": new.id, "operation": operation, "time": time.strftime("%H:%M:%S")}
        if detail:
            entry.update(detail)
        self.history.append(entry)
        return new

    def _painted(self):
        st = self._require()
        if st.paint is None:
            _fail("The colours have not been reduced to filaments yet. Do that first.")
        return st

    def _detail(self, st, asked_mm: float):
        """
        The smallest patch of colour worth keeping, and a note if it had to be adjusted.

        A file does not say what its numbers mean, and one modelled in metres arrives
        a fraction of a millimetre tall. Judged against 0.8 mm, every colour on it is
        a speck. So the limit never exceeds a hundredth of the model's size.
        """
        size = float(np.asarray(st.mesh.extents, dtype=np.float64).max())
        if asked_mm <= 0 or size <= 0 or asked_mm <= size / 100.0:
            return asked_mm, None
        return size / 100.0, (f"This model measures only {size:.3g} mm across, so it is probably in metres or "
                              f"inches. Specks were judged against its own size instead of {asked_mm:g} mm. "
                              "Set its real size when you export.")

    # ------------------------------------------------------------------ reduce
    def reduce_colours(self, count: int = 4, mode: str = "families", filaments=None,
                       min_detail_mm: float = 0.8) -> dict:
        """
        Reduce the model's colours to at most `count` filaments, one per face.

        `mode` is "families" (shades of a colour become that one colour), "closest"
        (the nearest colours by eye, no grouping) or "primary" (plain standard
        colours). `filaments` may list the hex colours of the spools actually owned.
        Patches of colour smaller than `min_detail_mm` across are repainted to match
        their surroundings; 0 keeps every one.
        """
        with self.lock:
            st = self._require()
            count = int(V.number(count, "count", MIN_COUNT, MAX_COUNT, 4))
            mode = V.choice(mode, "mode", FC.MODES, "families")
            detail_mm = float(V.number(min_detail_mm, "min_detail_mm", 0.0, 20.0, 0.8))
            owned = []
            for value in list(filaments or [])[:MAX_COUNT]:
                try:
                    owned.append(FC.rgb_to_hex(FC.hex_to_rgb(value)))
                except ValueError as why:
                    _fail(str(why))

            source = self._colour_source(st)
            if source is None:
                _fail("This model has no colours to work from. Open a model with a texture or "
                      "vertex colours, or load its colour image in the Textures panel first.")

            # Triangles much larger than the picture painted on them cannot hold its
            # edges: a logo on the side of a twelve-triangle box would come out as
            # twelve flat colours. Split them first, when that is really the case.
            refined = None
            if source == "texture" and len(st.uv) == len(st.mesh.faces) \
                    and FC.mixed_share(st.uv, self.materials.albedo, st.mesh.area_faces) > FC.REFINE_MIXED_SHARE:
                with self._job("colours", "Splitting large triangles so colour edges stay sharp",
                               faces=len(st.mesh.faces)):
                    mesh, uv, levels = FC.refine(st.mesh, st.uv)
                if levels:
                    refined = (len(st.mesh.faces), len(mesh.faces))
                    committed = self._commit(mesh, "refine_for_colour", {"faces": len(mesh.faces)},
                                             guard=False, uv=uv)
                    if not committed.get("success"):
                        return committed
                    st = self.current

            with self._job("colours", f"Reducing the colours to {count} filaments", faces=len(st.mesh.faces)):
                face_rgb = self._face_colours(st)
                if face_rgb is None or len(face_rgb) != len(st.mesh.faces):
                    _fail("The colours could not be read off this model's surface. Try Unwrap UV "
                          "again in the Textures panel, or re-open the file.")
                area = np.asarray(st.mesh.area_faces, dtype=np.float64)
                result = FC.reduce(face_rgb, area, count=count, mode=mode, filaments=owned or None)
                speck, size_note = self._detail(st, detail_mm)
                slots, repainted = FC.despeckle(st.mesh, result["slots"], speck)
                if detail_mm > 0:
                    # Tidy the edges, then once more for any speck that tidying isolated.
                    slots, teeth = FC.smooth_boundaries(st.mesh, slots)
                    slots, again = FC.despeckle(st.mesh, slots, speck)
                    repainted += teeth + again
                slots, palette = FC.compact(slots, FC.measure(slots, area, result["palette"]))
                palette = FC.measure(slots, area, palette)
                swatch, table = FC.swatches(face_rgb, area)

            notes = list(result["notes"])
            if size_note:
                notes.append(size_note)
            if refined:
                notes.append(f"The model's triangles were larger than the detail in its colours, so they were "
                             f"split ({refined[0]:,} → {refined[1]:,} faces) to keep colour edges sharp. "
                             "The shape is unchanged.")
            if repainted:
                notes.append(f"{repainted:,} faces in specks smaller than {speck:.3g} mm, or sticking out "
                             "of a colour's edge, were repainted to match their surroundings.")
            paint = {"slots": slots, "palette": palette, "notes": notes, "mode": mode,
                     "requested": count, "min_detail_mm": detail_mm, "repainted": int(repainted),
                     "filaments": owned, "source": source,
                     "swatch": swatch, "auto": slots, "swatches": table}
            paint["swatches"] = self._swatch_table(paint, area)
            new = self._push_paint(st, paint, "reduce_colours",
                                   {"filaments": len(palette), "mode": mode})
            self.log(f"State #{new.id} (colours): {len(palette)} filaments — "
                     + ", ".join(f"{e['name']} {e['share']:.0%}" for e in palette), "ok")
            for note in notes:
                self.log(note, "info")
            return self._result(new)

    # ------------------------------------------------------------------ edit
    def set_filament_colour(self, slot: int, colour: str) -> dict:
        """
        Change the colour of one filament — the spool that will actually be loaded.

        Which faces it paints does not change, so the viewport only needs the new
        palette, not new geometry: the result carries no preview.
        """
        with self.lock:
            st = self._painted()
            palette = [dict(entry) for entry in st.paint["palette"]]
            slot = int(V.number(slot, "slot", 1, len(palette), 1))
            try:
                rgb = FC.hex_to_rgb(colour)
            except ValueError as why:
                _fail(str(why))
            entry = palette[slot - 1]
            entry["hex"], entry["name"] = FC.rgb_to_hex(rgb), FC.name_of(rgb)
            new = self._push_paint(st, dict(st.paint, palette=palette), "filament_colour",
                                   {"slot": slot, "hex": entry["hex"]})
            self.log(f"Filament {slot} is now {entry['name']} ({entry['hex']})", "ok")
            return {"success": True, "state_id": new.id, "operation": new.operation,
                    "colours": self._colour_summary(new),
                    "can_undo": len(self._states) > 1, "can_redo": False}

    def merge_colours(self, slot: int, into: int) -> dict:
        """Print everything painted with filament `slot` in filament `into` instead, and drop `slot`."""
        with self.lock:
            st = self._painted()
            palette = st.paint["palette"]
            if len(palette) < 2:
                _fail("There is only one filament left, so there is nothing to merge it into.")
            slot = int(V.number(slot, "slot", 1, len(palette), 1))
            into = int(V.number(into, "into", 1, len(palette), 1))
            if slot == into:
                _fail("Choose two different filaments to merge.")
            gone, kept = palette[slot - 1], palette[into - 1]
            # Everything above the one removed moves down a place, in what is painted
            # now and in what "put back" would restore.
            remap = np.arange(256, dtype=np.uint8)
            remap[slot] = into
            remap[remap > slot] -= 1
            paint = dict(st.paint, slots=remap[st.paint["slots"]])
            if "auto" in paint:
                paint["auto"] = remap[paint["auto"]]
            merged = []
            for entry in palette:
                if entry is gone:
                    continue
                entry = dict(entry, slot=int(remap[entry["slot"]]))
                if entry["slot"] == int(remap[into]):
                    entry["includes"] = entry.get("includes", []) + gone.get("includes", [])
                merged.append(entry)
            new = self._push_paint(st, self._measured(st, paint, merged),
                                   "merge_colours", {"merged": gone["name"], "into": kept["name"]})
            self.log(f"{gone['name']} is now printed in {kept['name']}: "
                     f"{len(new.paint['palette'])} filaments", "ok")
            return self._result(new)

    def add_filament(self, colour: str) -> dict:
        """
        Add a filament the automatic reduction did not choose — the red for a mouth
        the model's own colours barely show. Nothing is painted with it yet; the
        brush, a colour range or a swatch puts it on the model.
        """
        with self.lock:
            st = self._painted()
            palette = [dict(entry) for entry in st.paint["palette"]]
            if len(palette) >= MAX_COUNT:
                _fail(f"There are already {MAX_COUNT} filaments, which is the most a printer takes. "
                      "Merge two of them first.")
            try:
                rgb = FC.hex_to_rgb(colour)
            except ValueError as why:
                _fail(str(why))
            lab = FC.srgb_to_oklab(rgb.reshape(1, 3))
            entry = {"slot": len(palette) + 1, "hex": FC.rgb_to_hex(rgb), "name": FC.name_of(rgb),
                     "family": FC.FAMILIES[int(FC.family_of(lab)[0])], "includes": [],
                     "share": 0.0, "faces": 0, "added": True}
            palette.append(entry)
            new = self._push_paint(st, dict(st.paint, palette=palette), "add_filament",
                                   {"slot": entry["slot"], "hex": entry["hex"]})
            self.log(f"Filament {entry['slot']} added: {entry['name']} ({entry['hex']}). "
                     "Paint with it using the brush, a colour range or the colour list.", "ok")
            return {"success": True, "state_id": new.id, "operation": new.operation,
                    "colours": self._colour_summary(new),
                    "can_undo": len(self._states) > 1, "can_redo": False}

    def clear_colours(self) -> dict:
        """Take the filament paint off and go back to the model's own colours, which are never changed."""
        with self.lock:
            st = self._painted()
            new = self._push_paint(st, None, "clear_colours")
            self.log("Filament colours removed; the model shows its original colours again", "warn")
            return self._result(new)

    # ------------------------------------------------------------------ choosing by hand
    def _measured(self, st, paint, palette=None) -> dict:
        """`paint` with its palette shares and swatch table brought up to date."""
        area = np.asarray(st.mesh.area_faces, dtype=np.float64)
        paint = dict(paint, palette=FC.measure(paint["slots"], area, palette or paint["palette"]))
        if "swatches" in paint:
            paint["swatches"] = self._swatch_table(paint, area)
        return paint

    def _hsv(self, st):
        """Hue, saturation and brightness of every face's own colour, kept while the mesh stays the same."""
        kept = getattr(self, "_hsv_cache", None)
        if kept is not None and kept[0] is st.mesh and kept[1] is st.uv and kept[2] is st.rgb:
            return kept[3]
        face_rgb = self._face_colours(st)
        if face_rgb is None or len(face_rgb) != len(st.mesh.faces):
            _fail("The model's own colours could not be read, so a colour range cannot be used. "
                  "Use the brush without a colour limit instead.")
        hsv = FC.face_hsv(face_rgb)
        self._hsv_cache = (st.mesh, st.uv, st.rgb, hsv)
        return hsv

    def _only(self, st, only):
        """
        Which faces a limit lets through, or None for no limit.

        `only` may hold any of: "hue" [from, to] in degrees as a colour picker shows
        them (wrapping through 0), "saturation" [from, to] and "brightness" [from, to]
        in percent, "swatches" [ids] from the colour list, and "filament" n for faces
        currently printed in filament n. Several together must all hold.
        """
        if not only:
            return None
        if not isinstance(only, dict):
            _fail("The colour limit was not understood.")
        paint = st.paint
        keep = np.ones(len(st.mesh.faces), dtype=bool)

        def span(name, low, high):
            value = only.get(name)
            if value is None:
                return None
            try:
                a, b = float(value[0]), float(value[1])
            except (TypeError, ValueError, IndexError):
                _fail(f"The {name} range needs a start and an end.")
            if name != "hue":
                a, b = max(low, min(a, b)), min(high, max(a, b))
            return a, b

        hue, saturation, brightness = span("hue", 0, 360), span("saturation", 0, 100), span("brightness", 0, 100)
        if hue or saturation or brightness:
            keep &= FC.in_range(self._hsv(st), hue, saturation, brightness)
        if only.get("swatches") is not None:
            if "swatch" not in paint:
                _fail("Reduce the colours again to get the colour list for this model.")
            wanted = np.zeros(256, dtype=bool)
            for number in list(only["swatches"])[:256]:
                wanted[int(V.number(number, "swatch", 1, 255, 1))] = True
            keep &= wanted[paint["swatch"]]
        if only.get("filament") is not None:
            keep &= paint["slots"] == int(V.number(only["filament"], "filament", 1, len(paint["palette"]), 1))
        return keep

    def _slot(self, st, slot) -> int:
        """A filament number, where 0 means "whatever Meshwright first chose here"."""
        return int(V.number(slot, "slot", 0, len(st.paint["palette"]), 1))

    def _repaint(self, st, mask, slot: int, operation: str, what: str) -> dict:
        slots = st.paint["slots"].copy()
        if slot == 0:
            if "auto" not in st.paint:
                _fail("There is no automatic result to put back. Reduce the colours again first.")
            slots[mask] = st.paint["auto"][mask]
        else:
            slots[mask] = slot
        changed = int((slots != st.paint["slots"]).sum())
        if not changed:
            if not mask.any():
                reason = f"Nothing on the model matches {what}, so nothing was repainted."
            elif slot == 0:
                reason = "That area is already as Meshwright first painted it."
            else:
                reason = f"That area is already filament {slot}."
            self.log(reason, "warn")
            return {"success": True, "unchanged": True, "reason": reason, "state_id": st.id,
                    "colours": self._colour_summary(st)}
        new = self._push_paint(st, self._measured(st, dict(st.paint, slots=slots)), operation,
                               {"slot": slot, "faces": changed})
        target = "put back as first painted" if slot == 0 else \
            f"now filament {slot} ({new.paint['palette'][slot - 1]['name']})"
        self.log(f"{changed:,} faces {target}: {what}", "ok")
        out = self._result(new)
        out["repainted"] = changed
        return out

    def recolour(self, slot: int, only=None) -> dict:
        """
        Print every face that matches `only` in filament `slot`, over the whole model.

        `only` is a colour range of the model's own colours and/or a list of swatches
        (see `_only`): {"hue": [200, 260]} sends the blues to one filament,
        {"hue": [330, 30], "saturation": [25, 100]} the strong reds, {"swatches": [3, 7]}
        two entries of the colour list. `slot` 0 puts those faces back as first painted.
        """
        with self.lock:
            st = self._painted()
            slot = self._slot(st, slot)
            mask = self._only(st, only)
            if mask is None:
                _fail("Choose a colour range or a colour from the list to repaint.")
            return self._repaint(st, mask, slot, "recolour", self._describe(only))

    def assign_swatch(self, swatch: int, slot: int) -> dict:
        """Print one of the model's colours, wherever it appears, in filament `slot`."""
        return self.recolour(slot, {"swatches": [swatch]})

    @staticmethod
    def _describe(only) -> str:
        parts = []
        if not only:
            return "the brushed area"
        if only.get("swatches") is not None:
            count = len(only["swatches"])
            parts.append("that colour" if count == 1 else f"those {count} colours")
        if only.get("hue") is not None:
            parts.append(f"hue {float(only['hue'][0]):g}°–{float(only['hue'][1]):g}°")
        if only.get("saturation") is not None:
            parts.append(f"saturation {float(only['saturation'][0]):g}–{float(only['saturation'][1]):g}%")
        if only.get("brightness") is not None:
            parts.append(f"brightness {float(only['brightness'][0]):g}–{float(only['brightness'][1]):g}%")
        if only.get("filament") is not None:
            parts.append(f"what was filament {int(only['filament'])}")
        return ", ".join(parts)

    def _centres(self, st):
        """A search tree over the face centres, kept while the mesh stays the same."""
        from scipy.spatial import cKDTree

        kept = getattr(self, "_centre_cache", None)
        if kept is not None and kept[0] is st.mesh:
            return kept[1]
        tree = cKDTree(np.asarray(st.mesh.triangles_center, dtype=np.float64))
        self._centre_cache = (st.mesh, tree)
        return tree

    def _points(self, points):
        try:
            array = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        except (TypeError, ValueError):
            _fail("The brush position was not understood.")
        if not len(array) or not np.isfinite(array).all():
            _fail("The brush did not touch the model. Click on the model itself.")
        return array[:2000]

    def brush_colours(self, points, radius: float, slot: int, only=None) -> dict:
        """
        Paint filament `slot` on the faces within `radius` of a brush stroke.

        `points` are the positions the brush passed over, in the model's own
        coordinates (the ones its preview vertices are in); one stroke is one undo
        step. `only` limits the stroke to matching faces (see `_only`) — brush across
        a mouth with a hue range and only the reds inside the circle change. `slot` 0
        puts the area back as Meshwright first painted it.
        """
        with self.lock:
            st = self._painted()
            slot = self._slot(st, slot)
            points = self._points(points)
            size = float(np.asarray(st.mesh.extents, dtype=np.float64).max())
            radius = float(V.number(radius, "radius", 0.0, size, size * 0.02)) or size * 0.02
            tree = self._centres(st)
            mask = np.zeros(len(st.mesh.faces), dtype=bool)
            for hit in tree.query_ball_point(points, r=radius, workers=-1):
                mask[hit] = True
            # A brush smaller than the triangle under it still paints that triangle.
            mask[tree.query(points, k=1, workers=-1)[1]] = True
            limit = self._only(st, only)
            if limit is not None:
                mask &= limit
            return self._repaint(st, mask, slot, "brush_colours", self._describe(only))

    def fill_colours(self, point, slot: int) -> dict:
        """
        Flood-fill: the patch of one filament under `point`, out to where it meets
        another filament, becomes filament `slot`. Where the brush is for drawing a
        region, this is for claiming one that is already outlined.
        """
        from scipy import sparse
        from scipy.sparse import csgraph

        with self.lock:
            st = self._painted()
            slot = self._slot(st, slot)
            seed = int(self._centres(st).query(self._points(point)[:1], k=1)[1][0])
            slots = st.paint["slots"]
            count = len(slots)
            with self._job("colours", "Finding the edges of that patch", faces=count):
                adjacency = np.asarray(st.mesh.face_adjacency, dtype=np.int64)
                same = (slots[adjacency[:, 0]] == slots[seed]) & (slots[adjacency[:, 1]] == slots[seed])
                graph = sparse.coo_matrix((np.ones(int(same.sum()), dtype=np.int8),
                                           (adjacency[same, 0], adjacency[same, 1])), shape=(count, count))
                label = csgraph.connected_components(graph, directed=False)[1]
            return self._repaint(st, label == label[seed], slot, "fill_colours", "the patch that was clicked")

    def tidy_colours(self, min_detail_mm: float = 0.8) -> dict:
        """
        Repaint specks smaller than `min_detail_mm` across, and single triangles
        sticking out of a colour's edge, to match what surrounds them. Worth doing
        after assigning colours by hand, which can leave both.
        """
        with self.lock:
            st = self._painted()
            detail_mm = float(V.number(min_detail_mm, "min_detail_mm", 0.01, 20.0, 0.8))
            speck, size_note = self._detail(st, detail_mm)
            if size_note:
                self.log(size_note, "info")
            with self._job("colours", "Tidying specks and ragged edges", faces=len(st.mesh.faces)):
                slots, specks = FC.despeckle(st.mesh, st.paint["slots"], speck)
                slots, teeth = FC.smooth_boundaries(st.mesh, slots)
                slots, again = FC.despeckle(st.mesh, slots, speck)
            changed = int((slots != st.paint["slots"]).sum())
            if not changed:
                self.log(f"No specks smaller than {detail_mm:g} mm and no ragged edges were found", "ok")
                return {"success": True, "unchanged": True, "state_id": st.id,
                        "reason": "There was nothing to tidy.", "colours": self._colour_summary(st)}
            new = self._push_paint(st, self._measured(st, dict(st.paint, slots=slots, min_detail_mm=detail_mm)),
                                   "tidy_colours", {"faces": changed})
            self.log(f"{changed:,} faces in specks under {detail_mm:g} mm or on ragged edges repainted", "ok")
            out = self._result(new)
            out["repainted"] = changed
            return out

    # ------------------------------------------------------------------ walls
    def _wall_limit(self, min_wall_mm, nozzle_mm) -> float:
        nozzle = float(V.number(nozzle_mm, "nozzle_mm", 0.0, 5.0, 0.0)) or DEFAULT_NOZZLE_MM
        asked = float(V.number(min_wall_mm, "min_wall_mm", 0.0, 50.0, 0.0))
        # Two lines side by side is the thinnest wall a nozzle lays reliably.
        return round(asked or 2.0 * nozzle, 3)

    def wall_check(self, min_wall_mm: float = 0.0, nozzle_mm: float = 0.0) -> dict:
        """
        Measure wall thickness against what the nozzle can print. Changes nothing.

        `min_wall_mm` of 0 means two nozzle widths; `nozzle_mm` of 0 means 0.4.
        """
        from engine import wall_thickness as W

        with self.lock:
            st = self._require()
            limit = self._wall_limit(min_wall_mm, nozzle_mm)
            with self._job("walls", f"Measuring walls against {limit:g} mm", faces=len(st.mesh.faces)):
                report = W.measure(st.mesh, limit)
            report.pop("thickness", None)
            if not report.get("available"):
                self.log(report.get("reason", "The walls could not be measured."), "warn")
            elif report.get("thinnest_mm") is None:
                self.log("No wall could be measured on this model.", "warn")
            elif report["thin_share"] > 0:
                self.log(f"{report['thin_share']:.1%} of the surface is thinner than {limit:g} mm "
                         f"(thinnest {report['thinnest_mm']:.2f} mm)", "warn")
            else:
                self.log(f"Every wall is at least {limit:g} mm (thinnest {report['thinnest_mm']:.2f} mm)", "ok")
            return {"success": True, "state_id": st.id, "walls": report}

    def thicken_walls(self, min_wall_mm: float = 0.0, nozzle_mm: float = 0.0, force: bool = False) -> dict:
        """
        Thicken the walls that are too thin to print, by moving the surface outward
        there. Faces are not added or removed, so colours stay exactly where they are.
        """
        from engine import wall_thickness as W

        with self.lock:
            st = self._require()
            limit = self._wall_limit(min_wall_mm, nozzle_mm)
            with self._job("walls", f"Thickening walls to {limit:g} mm", faces=len(st.mesh.faces)):
                try:
                    mesh, report = W.thicken(st.mesh, limit)
                except ValueError as why:
                    _fail(str(why))
            for note in report.get("notes", []):
                self.log(note, "info")
            if not report.get("changed"):
                self.log(f"No wall needed thickening to reach {limit:g} mm", "ok")
                return {"success": True, "unchanged": True, "state_id": st.id, "walls": report}
            result = self._commit(mesh, "thicken_walls",
                                  {"min_wall_mm": limit, "vertices_moved": report["vertices_moved"]},
                                  force=V.boolean(force, False), uv=st.uv)
            result["walls"] = report
            if result.get("success"):
                self.log(f"Thinnest wall {report['before']['thinnest_mm']:.2f} mm → "
                         f"{report['after']['thinnest_mm']:.2f} mm; "
                         f"{report['vertices_moved']:,} points moved, at most "
                         f"{report['largest_move_mm']:.2f} mm", "ok")
            return result
