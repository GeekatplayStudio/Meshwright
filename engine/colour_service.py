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
import math
import os
import time

import numpy as np

from engine import filament_colours as FC
from engine import units as UNITS
from engine import validation as V
from engine.estimation import estimate_seconds

# Bambu's AMS takes four spools and chains to sixteen, more with AMS HT units, and
# Bambu Studio paints up to 32; a tool changer such as the P3C has seven heads. Two
# is the fewest that is still "colour".
MIN_COUNT, MAX_COUNT = 2, FC.MAX_FILAMENTS
# The most filaments a printer can be said to hold. Chained AMS units reach 16 on a
# Bambu and 24 with an AMS HT; the rest is room for what comes next.
MAX_HOLDS = 64
# With nothing else to go on: two lines of a 0.4 mm nozzle.
DEFAULT_NOZZLE_MM = 0.4
# Said when a full-colour export is asked of a model without a full-colour paint.
NOT_FULL_YET = ("This model's colours are not full colour yet. Choose Full colour under How to print the colours, "
                "press Make full colour, then export.")
# A model whose longest side is under this many minimum walls is not a model with
# thin walls; it is a model in the wrong units (8 mm across at the usual 0.8 mm).
TOO_SMALL_WALLS = 10.0
# A colour painted by hand within this CIEDE2000 of one of a picture's colours is taken for
# it; further off, it is kept as a filament of its own. Chosen, not measured: two colours 10
# apart are plainly different side by side (picture_colours.SPLIT_DE).
HAND_SAME_DE = 10.0
# ...and one within this is the picture's colour itself (rounding to 8 bits moves a colour
# by well under 1), so painting it was no change to tell anyone about.
HAND_EXACT_DE = 1.0
# White or black under each colour: a file past this many times the model's triangles is
# said (the edge between the two backing parts follows finely mixed light and dark).
HEAVY_SKINS = 4


def _fail(message: str):
    from engine.service import ServiceError
    raise ServiceError(message)


def _printer_name(machine) -> str | None:
    from engine import printers as P
    return P.display_name(machine) if machine else None


def _cannot_write(path: str, error: OSError | None = None) -> str:
    # 28 is "no space left" (errno); 112 and 39 are what Windows calls a full disk.
    if error is not None and (error.errno == 28 or getattr(error, "winerror", None) in (112, 39)):
        return (f"Meshwright could not save {os.path.basename(path)}: there is not enough room left on that "
                "drive. Free some space or choose a folder on another drive, then try again.")
    return (f"Meshwright could not save {os.path.basename(path)} in {os.path.dirname(path)}. The file may be "
            "open in another program, its name may hold a character Windows does not allow, or the folder may "
            "not allow saving. Close it there or choose another name or folder, then try again.")


def _side_readme(path: str, write, notes: list):
    """
    Write the how-to-print text beside a 3MF already saved; returns its path, or None.
    The 3MF is what the person asked for, so a text file that cannot be written is a
    note, not a failed export.
    """
    try:
        return write()
    except OSError:
        notes.append(f"{os.path.basename(path)} was saved, but its how-to-print notes could not be saved beside "
                     "it. The steps are listed here and in the log.")
        return None


def _norm_hex(value) -> str:
    """A colour as '#RRGGBB' in capitals, so two spellings of one colour compare equal."""
    return FC.rgb_to_hex(FC.hex_to_rgb(value))


def _lightness(hex_: str) -> float:
    from engine import colour_math as CM
    return float(CM.hex_to_lab(hex_)[0])


class ColourServiceMixin:
    """Methods for filament colours and printable wall thickness."""

    # Per-face data in the paint, each one byte a face:
    #   slots   the filament each face is printed in, 1-based
    #   swatch  which of the model's own colours (reduced to a few dozen) it is
    #   auto    the filament Meshwright first chose for it, which is what a brush
    #           set to "put back" restores
    #   hand    1 where a person chose the filament (brush, fill, a colour rule);
    #           there the paint, not the texture under it, is the model's colour
    PAINT_LAYERS = ("slots", "swatch", "auto", "hand")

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

    def _shown_colours(self, st):
        """One RGB colour per face as the model would print: the filament paint if it is
        painted, otherwise its own colours or texture. None for a model without colour."""
        if st.paint is not None:
            palette = np.array([FC.hex_to_rgb(e["hex"]) for e in st.paint["palette"]], dtype=np.uint8)
            return palette[np.clip(st.paint["slots"].astype(np.int64) - 1, 0, len(palette) - 1)]
        if self._colour_source(st) is not None:
            return self._face_colours(st)
        return None

    def _own_colours(self, st):
        """
        A coloured-per-face model's colours as the viewport can draw them before any
        filament is chosen: (number of each face, [{slot, hex}]), or None when the
        model is painted already, textured, or has no colours of its own.
        """
        if st.paint is not None or st.rgb is None or len(st.rgb) != len(st.mesh.faces):
            return None
        kept = getattr(self, "_own_cache", None)
        if kept is None or kept[0] is not st.rgb or kept[1] is not st.mesh:
            numbers, table = FC.swatches(st.rgb, st.mesh.area_faces, limit=64)
            kept = (st.rgb, st.mesh, numbers, [{"slot": e["id"], "hex": e["hex"]} for e in table])
            self._own_cache = kept
        return kept[2], kept[3]

    def _colour_summary(self, st) -> dict:
        source = self._colour_source(st)
        out = {"available": source is not None, "source": source, "paint": None}
        own = self._own_colours(st)
        if own is not None:
            out["own"] = own[1]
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
                     uv=st.uv, rgb=st.rgb, paint=paint, gid=st.gid)
        new.maps = dict(self.materials.maps)            # so Undo back to here puts these maps back
        new.fur = st.fur
        new.place = st.place or st.id
        new.letters = st.letters
        new.plates = st.plates
        self._next_id += 1
        self._states.append(new)
        if len(self._states) > UNDO_DEPTH:
            self._states.pop(0)
        self._redo.clear()
        entry = {"state_id": new.id, "operation": operation, "time": time.strftime("%H:%M:%S")}
        if detail:
            entry.update(detail)
        self.history.append(entry)
        # Not every paint step builds a full result (a spool colour change sends back
        # only the palette), so the history is trimmed here too. The mesh is the one
        # already on screen; it only loses what a stroke never reads.
        self._trim_history()
        return new

    def _painted(self):
        st = self._require()
        if st.paint is None:
            _fail("The colours have not been reduced to filaments yet. Do that first.")
        return st

    def _detail(self, st, asked_mm: float, again: str = "reduce the colours again"):
        """
        The smallest patch of colour worth keeping, and a note if it had to be adjusted.

        A file does not say what its numbers mean, and one modelled in metres arrives
        a fraction of a millimetre tall. Judged against 0.8 mm, every colour on it is
        a speck. So the limit never exceeds a hundredth of the model's size.
        """
        size = float(np.asarray(st.mesh.extents, dtype=np.float64).max())
        if asked_mm <= 0 or size <= 0 or asked_mm <= size / 100.0:
            return asked_mm, None
        if UNITS.looks_wrong(size):
            # The line the Diagnostics card and Fix scale draw: only under it is the
            # unit doubted. A 40 mm box is a small model, not one made in metres.
            return size / 100.0, (f"This model measures only {size:.3g} mm across, so it is probably in metres or "
                                  f"inches. Specks were judged against its own size instead of {asked_mm:g} mm. "
                                  "Set its real size when you export.")
        return size / 100.0, (f"This model is {size:.3g} mm across, so specks were judged at {size / 100.0:.2g} mm, "
                              f"a hundredth of its size, instead of {asked_mm:g} mm: that keeps its small "
                              f"colours. If it should be bigger, set its real size (Scale), then {again}.")

    # ------------------------------------------------------------------ reduce
    def _refine_for_colour(self, st, source):
        """
        Triangles much larger than the picture painted on them cannot hold its edges: a
        logo on the side of a twelve-triangle box would come out as twelve flat colours.
        Split them first, when that is really the case (a geometry step of its own,
        "refine_for_colour", before the paint step).

        Returns (state to paint, (faces before, after) or None, a failed commit's result
        to hand back or None).
        """
        # A model already too big to split once (refine would stop before its first
        # pass) is not measured for it: on a million faces that measuring alone took
        # 1.5 s, for a split that could never happen.
        if source == "texture" and len(st.uv) == len(st.mesh.faces) \
                and len(st.mesh.faces) * 4 <= FC.REFINE_MAX_FACES \
                and FC.mixed_share(st.uv, self.materials.albedo, st.mesh.area_faces) > FC.REFINE_MIXED_SHARE:
            with self._job("colours", "Splitting large triangles so colour edges stay sharp",
                           faces=len(st.mesh.faces)):
                mesh, uv, levels = FC.refine(st.mesh, st.uv)
            if levels:
                refined = (len(st.mesh.faces), len(mesh.faces))
                committed = self._commit(mesh, "refine_for_colour", {"faces": len(mesh.faces)},
                                         guard=False, uv=uv)
                if not committed.get("success"):
                    return st, None, committed
                return self.current, refined, None
        return st, None, None

    def reduce_colours(self, count: int = 4, mode: str = "families", filaments=None,
                       min_detail_mm: float = 0.8, priority: str = "area") -> dict:
        """
        Reduce the model's colours to at most `count` filaments, one per face.

        `mode` is "families" (shades of a colour become that one colour), "closest"
        (the nearest colours by eye, no grouping) or "primary" (plain standard
        colours). `filaments` may list the hex colours of the spools actually owned.
        Patches of colour smaller than `min_detail_mm` across are repainted to match
        their surroundings; 0 keeps every one. `priority` says what gives way when
        there are too many colours: "area" the ones covering least surface,
        "difference" the ones most alike (so a small but distinct colour is kept).

        Where the model was already painted by hand, the paint is its colour: a red
        mouth brushed on is red here too, whatever the texture underneath says.
        """
        with self.lock:
            st = self._require()
            count = int(V.number(count, "count", MIN_COUNT, MAX_COUNT, 4))
            mode = V.choice(mode, "mode", FC.MODES, "families")
            priority = V.choice(priority, "priority", FC.PRIORITIES, "area")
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

            st, refined, failed = self._refine_for_colour(st, source)
            if failed is not None:
                return failed

            with self._job("colours", f"Reducing the colours to {count} filaments", faces=len(st.mesh.faces)):
                face_rgb = self._face_colours(st)
                if face_rgb is None or len(face_rgb) != len(st.mesh.faces):
                    _fail("The colours could not be read off this model's surface. Try Unwrap UV "
                          "again in the Textures panel, or re-open the file.")
                area = np.asarray(st.mesh.area_faces, dtype=np.float64)
                hand = self._hand(st)
                if hand is not None:
                    face_rgb = np.array(face_rgb, dtype=np.uint8)
                    spools = np.array([FC.hex_to_rgb(e["hex"]) for e in st.paint["palette"]], dtype=np.uint8)
                    face_rgb[hand] = spools[st.paint["slots"][hand].astype(np.int64) - 1]
                result = FC.reduce(face_rgb, area, count=count, mode=mode, filaments=owned or None,
                                   priority=priority)
                speck, size_note = self._detail(st, detail_mm)
                slots, repainted = FC.despeckle(st.mesh, result["slots"], speck)
                if detail_mm > 0:
                    # Tidy the edges, then once more for any speck that tidying isolated.
                    slots, teeth = FC.smooth_boundaries(st.mesh, slots)
                    slots, again = FC.despeckle(st.mesh, slots, speck)
                    repainted += teeth + again
                if hand is not None:
                    # What a person painted is not a speck to be tidied away.
                    slots = np.array(slots)
                    repainted = max(0, repainted - int((slots[hand] != result["slots"][hand]).sum()))
                    slots[hand] = result["slots"][hand]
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
            if hand is not None:
                notes.append(f"{int(hand.sum()):,} faces you painted by hand were counted as the colour "
                             "you gave them, not the colour of the texture underneath.")
            paint = {"slots": slots, "palette": palette, "notes": notes, "mode": mode, "priority": priority,
                     "requested": count, "min_detail_mm": detail_mm, "repainted": int(repainted),
                     "filaments": owned, "source": source,
                     "swatch": swatch, "auto": slots, "swatches": table}
            if hand is not None:
                paint["hand"] = hand.astype(np.uint8)
            paint["swatches"] = self._swatch_table(paint, area)
            new = self._push_paint(st, paint, "reduce_colours",
                                   {"filaments": len(palette), "mode": mode})
            self.log(f"State #{new.id} (colours): {len(palette)} filaments — "
                     + ", ".join(f"{e['name']} {e['share']:.0%}" for e in palette), "ok")
            for note in notes:
                self.log(note, "info")
            return self._result(new)

    # ------------------------------------------------------------------ from a picture
    @staticmethod
    def _picture_path(path) -> str:
        from engine import picture_colours as PC

        if not isinstance(path, str) or not path.strip():
            _fail("Choose a picture of the figure first: a PNG, JPG or WEBP file.")
        name = os.path.basename(path.strip())
        try:
            return V.input_path(path, set(PC.PICTURE_EXTENSIONS))
        except V.ValidationError as why:
            text = str(why)
            if text.startswith("File not found"):
                _fail(f"Meshwright could not find the picture {name}. It may have been moved, renamed or deleted. "
                      "Choose it again.")
            if text.startswith("Unsupported"):
                _fail(f"{name} is not a picture Meshwright can take colours from. Use a PNG, JPG or WEBP picture.")
            _fail(f"{name} is too large to read as a picture. Save a smaller copy (2000 pixels tall is plenty), "
                  "then try again.")

    def colours_from_picture(self, path: str, count: int = 0, min_detail_mm: float = 0.8) -> dict:
        """
        Paint the model in the colours of a picture of it, each where the picture shows it.

        `path` is a picture of the figure (PNG, JPG or WEBP) on a plain background, such as
        the one the model was generated from. `count` 0 takes as many colours as the picture
        has; otherwise exactly that many, joining the most alike or parting shades of one.
        The model is turned until its outline agrees with the figure's; every face the
        picture shows takes the colour there, and the rest the colour of the part of the
        model it belongs to (engine/picture_colours.py). If the outlines do not agree, each
        of the model's colours takes the most alike colour of the picture instead, and a note
        says so. Specks smaller than `min_detail_mm` are tidied as Reduce does, and faces
        painted by hand keep their colour.

        Colours are placed only when two independent measures agree that the picture is of
        this model seen this way: the outlines (`fit_iou`) and how well the model's own
        colours line up with the picture's (`colour_consistency`, None for a model without
        colours of its own). Otherwise they are matched by likeness, and a note says why.

        The result is an ordinary filament paint, one undo step, plus a `picture` block:
        {file, colours: [{hex, name, share_of_picture}], fit_iou, colour_consistency,
        visible_share, method ("place" or "likeness"), pose, overlay_png (a data URL of the
        model's outline over the picture, at most 400 pixels on its longest side)}.
        """
        from engine import colour_math as CM
        from engine import picture_colours as PC

        with self.lock:
            st = self._require()
            path = self._picture_path(path)
            asked = int(V.number(count, "count", 0, MAX_COUNT, 0))
            asked = 0 if asked == 0 else max(MIN_COUNT, asked)
            detail_mm = float(V.number(min_detail_mm, "min_detail_mm", 0.0, 20.0, 0.8))
            faces = len(st.mesh.faces)

            with self._job("colours", "Reading the colours of the picture", faces=faces,
                           eta=estimate_seconds("picture_colours", faces)):
                source = self._colour_source(st)
                own = self._face_colours(st) if source is not None else None
                if own is not None and len(own) != faces:
                    own = None
                area = np.asarray(st.mesh.area_faces, dtype=np.float64)
                # Which faces belong together: the paint's filaments split by the model's
                # own colours where there are both (a reduce to four lumps the muddy sleeve
                # with the muddy boots, its swatches do not), else whichever there is. Never
                # a paint this made from a picture before: run again, its colours would be
                # read off the same picture and "confirm" it (consistency 0.99 on the
                # raccoon), and a model with no colours of its own would seem to have some.
                again = st.paint is not None and st.paint.get("mode") == "picture"
                if st.paint is not None and not again:
                    groups = st.paint["slots"].astype(np.int64)
                    if "swatch" in st.paint and len(st.paint["swatch"]) == faces:
                        groups = groups * 256 + st.paint["swatch"].astype(np.int64)
                elif own is not None:
                    groups = FC.swatches(own, area)[0].astype(np.int64)
                else:
                    groups = None
                shown = self._shown_colours(st)
                alike = own if again else shown
                try:
                    rgb, alpha = PC.read_picture(path)
                    made = PC.colour_model(st.mesh.vertices, st.mesh.faces, area, st.mesh.face_adjacency,
                                           self._adjacency_lengths(st.mesh), rgb, alpha, groups=groups,
                                           face_rgb=alike, count=asked)
                except PC.PictureNotUsable as why:
                    _fail(str(why))
                picture = made["palette"]
                colours = [dict(e) for e in picture.entries()]
                labels = np.asarray(made["colour"], dtype=np.int64)
                swatch_hex = [e["hex"] for e in colours]
                notes = list(made["notes"])

                hand = self._hand(st)
                snapped = None
                if hand is not None:
                    # A colour a person chose stays, as the picture colour it matches or as
                    # one more filament beside the picture's.
                    spools = np.array([FC.hex_to_rgb(e["hex"]) for e in st.paint["palette"]], dtype=np.float64)
                    chosen = spools[st.paint["slots"][hand].astype(np.int64) - 1]
                    unique, which = np.unique(chosen, axis=0, return_inverse=True)
                    which = which.reshape(-1)
                    de = np.asarray(CM.delta_e2000(CM.rgb_to_lab(unique)[:, None, :], picture.lab[None, :, :]))
                    target = np.argmin(de, axis=1)
                    extra = 0
                    for k in np.nonzero(de.min(axis=1) >= HAND_SAME_DE)[0]:
                        target[k] = len(swatch_hex) + extra
                        swatch_hex.append(FC.rgb_to_hex(unique[k]))
                        extra += 1
                    labels[hand] = target[which]
                    # Said as it is: a colour that is exactly a picture colour, or added as a
                    # filament of its own, is kept; one merely near a picture colour now prints
                    # in the picture's, which is a change the person should hear about.
                    near = (de.min(axis=1) < HAND_SAME_DE) & (de.min(axis=1) >= HAND_EXACT_DE)
                    moved = near[which]
                    kept = int(hand.sum() - moved.sum())
                    if kept:
                        notes.append(f"{kept:,} faces you painted by hand kept their colour"
                                     + (f"; {extra} of those colours {'is' if extra == 1 else 'are'} not in the "
                                        f"picture, so {'it was' if extra == 1 else 'they were'} added as "
                                        f"{'a filament' if extra == 1 else 'filaments'} of "
                                        f"{'its' if extra == 1 else 'their'} own." if extra else "."))
                    if moved.any():
                        snapped = (int(moved.sum()), sorted({int(target[k]) for k in np.nonzero(near)[0]}))
                start = (labels + 1).astype(np.uint8)
                speck, size_note = self._detail(st, detail_mm, "take the colours from the picture again")
                slots, repainted = FC.despeckle(st.mesh, start, speck)
                if detail_mm > 0:
                    slots, teeth = FC.smooth_boundaries(st.mesh, slots)
                    slots, again = FC.despeckle(st.mesh, slots, speck)
                    repainted += teeth + again
                if hand is not None:
                    slots = np.array(slots)
                    repainted = max(0, repainted - int((slots[hand] != start[hand]).sum()))
                    slots[hand] = start[hand]
                entries = []
                names = PC.distinct_names([FC.hex_to_rgb(hex_) for hex_ in swatch_hex])
                for g, entry in enumerate(colours):
                    entry["name"] = names[g]
                if snapped is not None:
                    named = ", ".join(names[g] for g in snapped[1])
                    notes.append(f"{snapped[0]:,} faces you painted by hand in a colour close to the picture's "
                                 f"{named} now print in the picture's {named}, so the two are one filament. Paint "
                                 "them again if you want your own colour back.")
                for number, hex_ in enumerate(swatch_hex, start=1):
                    rgb_ = FC.hex_to_rgb(hex_)
                    family = FC.FAMILIES[int(FC.family_of(FC.srgb_to_oklab(rgb_.reshape(1, 3)))[0])]
                    entries.append({"slot": number, "hex": hex_, "name": names[number - 1], "family": family,
                                    "includes": []})
                slots, palette = FC.compact(slots, FC.measure(slots, area, entries))
                palette = FC.measure(slots, area, palette)
                # Largest first, as Reduce numbers them.
                order = sorted(range(len(palette)), key=lambda i: -palette[i]["share"])
                renumber = np.zeros(256, dtype=np.uint8)
                for number, i in enumerate(order, start=1):
                    renumber[int(palette[i]["slot"])] = number
                slots = renumber[slots]
                palette = FC.measure(slots, area, [dict(palette[i], slot=n) for n, i in enumerate(order, start=1)])
                # The swatches are the model's own colours, as Reduce keeps them; a model with
                # none is described by the colours it had, or else by the picture's.
                described = own if own is not None else shown if shown is not None \
                    else self._palette_rgb(palette, slots)
                swatch, table = FC.swatches(described, area)

            missing = [e["name"] for e in colours if e["hex"] not in {p["hex"] for p in palette}]
            if missing:
                notes.append(f"The picture's {', '.join(missing)} {'is' if len(missing) == 1 else 'are'} on no part "
                             "of the model now, so the model has fewer colours than the picture. Paint "
                             f"{'it' if len(missing) == 1 else 'them'} on by hand if needed.")
            if size_note:
                notes.append(size_note)
            if repainted:
                notes.append(f"{repainted:,} faces in specks smaller than {speck:.3g} mm, or sticking out "
                             "of a colour's edge, were repainted to match their surroundings.")
            agree = made.get("consistency")
            block = {"file": os.path.basename(path), "colours": colours, "fit_iou": round(made["fit"], 3),
                     "colour_consistency": None if agree is None else round(float(agree), 3),
                     "visible_share": round(made["seen_share"], 3), "method": made["method"],
                     "pose": made["pose"].as_dict()}
            paint = {"slots": slots, "palette": palette, "notes": notes, "mode": "picture", "priority": "area",
                     "requested": asked, "min_detail_mm": detail_mm, "repainted": int(repainted),
                     "filaments": [], "source": source or "picture", "picture": block,
                     "swatch": swatch, "auto": slots, "swatches": table}
            if hand is not None:
                paint["hand"] = hand.astype(np.uint8)
            paint["swatches"] = self._swatch_table(paint, area)
            new = self._push_paint(st, paint, "colours_from_picture",
                                   {"filaments": len(palette), "method": made["method"],
                                    "fit_iou": block["fit_iou"]})
            self.log(f"State #{new.id} (colours from {block['file']}): {len(palette)} filaments, by "
                     f"{made['method']} — " + ", ".join(f"{e['name']} {e['share']:.0%}" for e in palette), "ok")
            for note in notes:
                self.log(note, "info")
            return self._result(new, extra={"picture": dict(block, overlay_png=made["overlay"])})

    @staticmethod
    def _palette_rgb(palette, slots):
        """Each face's colour as its filament prints it."""
        table = np.array([FC.hex_to_rgb(e["hex"]) for e in palette], dtype=np.uint8)
        return table[np.clip(np.asarray(slots, dtype=np.int64) - 1, 0, len(table) - 1)]

    @staticmethod
    def _adjacency_lengths(mesh):
        """The length of the edge each pair of neighbouring faces shares."""
        edges = np.asarray(mesh.face_adjacency_edges, dtype=np.int64)
        vertices = np.asarray(mesh.vertices, dtype=np.float64)
        return np.linalg.norm(vertices[edges[:, 0]] - vertices[edges[:, 1]], axis=1)

    # ------------------------------------------------------------------ edit
    @staticmethod
    def _mix_entry(paint, entry) -> None:
        """
        In a full-colour paint, give a colour changed or added by hand its own mix from
        the paint's filaments, so the stored recipe never says another colour's. Left
        without one if it cannot be planned: the preview and the export plan it then.
        """
        if paint.get("mode") != "full":
            return
        from engine.cmyk import calibrate as CAL
        from engine.cmyk import fullcolour as FULL

        inks = [{k: i[k] for k in ("hex", "name", "code")} for i in paint.get("inks") or []]
        if len(inks) < 2:
            entry.pop("recipe", None)
            return
        fitted, _ = CAL.applying(str(paint.get("printer_id") or ""), [i["hex"] for i in inks])
        try:
            _, (made,) = FULL.recipes_for([entry["hex"]], inks, shares=[float(entry.get("share", 0.0))],
                                          model=fitted)
        except ValueError:
            entry.pop("recipe", None)
            return
        entry["recipe"] = made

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
            self._mix_entry(st.paint, entry)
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
            if st.paint.get("mode") == "full":
                from engine.cmyk.fullcolour import FULL_MAX
                if len(palette) >= FULL_MAX:
                    _fail(f"There are already {len(palette)} colours, which is the most full colour can mix. "
                          "Merge two of them first.")
            elif len(palette) >= MAX_COUNT:
                _fail(f"There are already {MAX_COUNT} filaments, which is the most Meshwright can make. "
                      "Merge two of them first.")
            try:
                rgb = FC.hex_to_rgb(colour)
            except ValueError as why:
                _fail(str(why))
            lab = FC.srgb_to_oklab(rgb.reshape(1, 3))
            entry = {"slot": len(palette) + 1, "hex": FC.rgb_to_hex(rgb), "name": FC.name_of(rgb),
                     "family": FC.FAMILIES[int(FC.family_of(lab)[0])], "includes": [],
                     "share": 0.0, "faces": 0, "added": True}
            self._mix_entry(st.paint, entry)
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

    # ------------------------------------------------------------------ filament changes
    def filament_changes(self, holds: int = 0, layer_mm: float = 0.2, scale_unit: str = "mm",
                         printer_id: str = "") -> dict:
        """
        How often the filament changes while this paint prints, and how many of those
        changes are spools swapped by hand on a printer holding `holds` filaments.

        `holds` 0 takes the number from the printer `printer_id` (its colour system,
        such as one AMS); a printer with none holds one. Changes nothing.
        """
        from engine import filament_changes as FCH
        from engine import printers as P

        with self.lock:
            st = self._require()
            if not st.fur and st.paint is None:
                _fail("The colours have not been reduced to filaments yet. Do that first.")
            unit = V.choice(scale_unit, "scale_unit", ("mm", "cm", "in"), "mm")
            layer = float(V.number(layer_mm, "layer_mm", 0.01, 2.0, 0.2))
            asked = int(V.number(holds, "holds", 0, MAX_HOLDS, 0))
            machine = P.find(str(printer_id or "")[:120]) if printer_id else None
            if machine and machine.get("technology") == "resin":
                _fail("A resin printer prints in one material at a time, so there are no filament "
                      "changes to count. Choose a filament printer in Print check.")
            count = asked or P.filament_slots(machine)
            fur = self._fur_metrics(st) if st.fur else None
            slots = fur["slots"] if fur else st.paint["slots"]
            palette = fur["palette"] if fur else st.paint["palette"]
            if fur:
                unit = st.fur["scale_unit"]
                layer = fur["layer_mm"] or layer
            # One answer per layer height, slot count and unit, for this mesh and paint:
            # comparing several printers asks for several at once.
            kept = getattr(self, "_changes_cache", None)
            if not (isinstance(kept, tuple) and len(kept) == 3 and kept[0] is st.mesh
                    and kept[1] is slots):
                kept = self._changes_cache = (st.mesh, slots, {})
            answers = kept[2]
            found = answers.get((layer, count, unit))
            if found is None:
                try:
                    found = FCH.plan(st.mesh, slots, layer, count, mm_per_unit=UNITS.UNITS[unit][1],
                                     first_mm=fur["first_mm"] if fur else None,
                                     extra_spans=fur["spans"] if fur else ())
                except ValueError as why:
                    _fail(str(why))
                if len(answers) >= 12:
                    answers.clear()
                answers[(layer, count, unit)] = found
            out = dict(found, palette=len(palette))
            if fur:
                out["notes"] = [*found["notes"], "Includes the applied fur areas and any removable walls."]
                if fur["first_mm"]:
                    out["first_layer_mm"] = fur["first_mm"]
            if machine:
                out["printer"] = P.display_name(machine)
                out["colour_system"] = machine.get("colour_system")
            out.update(self._slots_and_purge(st, found, count, machine, palette))
            out.pop("transitions", None)        # priced in `purge`; up to 992 pairs is noise in a reply
            return {"success": True, "state_id": st.id, "plan": out}

    @staticmethod
    def _slots_and_purge(st, found: dict, holds: int, machine, palette=None) -> dict:
        """The load plan (which filament in which slot) and the purge each change takes."""
        from engine import slots as SLOTS

        if palette is None:
            palette = st.paint["palette"]
        start = found["used"] if found["fits"] else found["first_load"]
        spools = machine.get("spools") if machine and machine.get("mine") else None
        load = SLOTS.load_plan(palette, start, holds, machine, spools)
        later = [n for n in found["used"] if n not in load["slicer"]]
        load["later"] = later
        return {"load": load, **SLOTS.purge(palette, found.get("transitions") or [], machine,
                                            found.get("tower_layers", 0), found.get("layer_mm", 0.2),
                                            by_hand=int(found.get("by_hand") or 0))}

    # ------------------------------------------------------------------ mixing (CMYK)
    # The printer last named to this service (Print check, the cost estimate, the
    # tools). An empty printer_id in cmyk_tools means that one: it is the printer the
    # panel has chosen, as far as the engine can know.
    _panel_printer = ""

    def _tools_machine(self, printer_id, remembered: bool = True):
        """The machine for the tools, refused in words; '' falls back to the one last named."""
        from engine.cmyk import tools as TOOLS

        wanted = str(printer_id or "").strip()[:120]
        if not wanted and remembered:
            wanted = self._panel_printer
        try:
            machine = TOOLS.machine(wanted)
        except TOOLS.ToolsError as why:
            _fail(str(why))
        if machine is not None:
            self._panel_printer = machine["id"]
        return machine

    def cmyk_tools(self, printer_id: str = "") -> dict:
        """
        A printer's tools for colour mixing: how many, how it changes between them
        (a tool changer in seconds, or one nozzle that purges every change), and what
        each tool holds (colour, support, spare or off, with its colour). The
        person's own changes, if any, are kept per printer (`custom`). Empty
        `printer_id` is the printer last chosen, else five tools on one nozzle.
        Changes nothing.
        """
        from engine.cmyk import tools as TOOLS
        return TOOLS.answer(self._tools_machine(printer_id))

    def set_cmyk_tools(self, printer_id: str = "", tools=None) -> dict:
        """
        Keep a printer's tools as the person set them: `tools` is {"slots": [{"role",
        "hex"?, "filament"?, "nozzle_mm"?}, ...]} with one slot for each of the
        printer's tools; how it changes filament stays the printer's own. None goes
        back to the printer's own tools. Kept between runs; the model is not changed.
        """
        from engine.cmyk import tools as TOOLS

        machine = self._tools_machine(printer_id)
        try:
            out = TOOLS.set_tools(machine, tools)
        except TOOLS.ToolsError as why:
            _fail(str(why))
        who = out["printer"]["maker"] + " " + out["printer"]["model"] if out["printer"] else "the printer"
        self.log(f"Mixing tools for {who}: {out['colour_slots']} colour tools"
                 + (" (your own)" if out["custom"] else " (its own again)"), "ok")
        return out

    def _mix_layers(self, st, layer: float, unit: str = "mm", first: float | None = None):
        """
        Which filament shows on which layer of the paint, kept while the paint and size
        stay the same: (present, layer height used, first layer height used).
        """
        from engine import filament_changes as FCH

        kept = getattr(self, "_mix_layers_cache", None)
        if (kept is not None and kept[0] is st.mesh and kept[1] is st.paint["slots"]
                and kept[2] == (layer, unit, first)):
            return kept[3], kept[4], kept[5]
        present, used, _ = FCH.colours_per_layer(st.mesh, st.paint["slots"], layer,
                                                 mm_per_unit=UNITS.UNITS[unit][1], first_mm=first)
        # Past MAX_LAYERS every layer was made taller, the first included.
        used_first = used if (first is None or used != layer) else first
        self._mix_layers_cache = (st.mesh, st.paint["slots"], (layer, unit, first), present, used, used_first)
        return present, used, used_first

    @staticmethod
    def _first_layer(first_layer_mm) -> float | None:
        """A first layer height for the cost count, None for "as tall as the rest" (0)."""
        from engine.cmyk import export as MIXOUT

        try:
            asked = float(first_layer_mm or 0)
        except (TypeError, ValueError):
            asked = float("nan")
        if asked == 0:
            return None
        try:
            return MIXOUT.heights(0, asked)[1]
        except MIXOUT.ExportError as why:
            _fail(str(why))

    def mix_preview(self, inks=None, colours=None, printer_id: str = "", layer_mm: float = 0.0,
                    scale_unit: str = "mm", first_layer_mm: float = 0.0, backing: str = "auto") -> dict:
        """
        How this model's filament colours would print if each were mixed by
        alternating layers of the filaments in `inks` (hex colours, or {hex, name,
        code}; empty loads cyan, magenta, yellow, white and black, or with
        `printer_id` that printer's colour tools).

        For each colour: the recipe ("C1 : Y1" is one layer of cyan, one of yellow),
        the colour it really prints as, and how far that is from the colour asked
        for (DE2000; over 6 is called out of reach). `colours` (hex) asks about those
        colours instead of the model's, and needs no model.

        `tools` says which tools the answer is for. On a painted model `stats` adds
        what mixing costs at `layer_mm` (0: the printer's own layer height, else
        0.2 mm): tool changes in all and per layer, and the minutes and grams of
        purge they take. `scale_unit` is the unit the model is in (mm, cm or in), as
        for filament_changes, so both count the same layers. `first_layer_mm` is the
        first layer's height (0: as tall as the rest, as before); give the same heights
        as export_mixed and both count the same layers. On a full-colour paint the
        counts include the backing, `backing` as export_full_colour takes it ("auto",
        "white", "black", "none" or "matched"): it prints on its layers like any colour.
        Changes nothing.

        Each colour carries `pattern`, the ink (index into `mix.inks`) of each layer of
        one repeat, and each ink `printed_hex`, the colour it really prints as. When a
        calibration kept for this printer applies to these inks, the recipes and their
        colours are predicted with it; `calibration` says whether one is kept and
        whether it applies.
        """
        from engine import printers as P
        from engine.cmyk import calibrate as CAL
        from engine.cmyk import plan as MIX
        from engine.cmyk import tools as TOOLS

        first = self._first_layer(first_layer_mm)
        for what, value in (("The filaments (inks)", inks), ("The colours", colours)):
            if value is not None and (not isinstance(value, (list, tuple))
                                      or any(not isinstance(v, (str, dict)) for v in value)):
                _fail(f"{what} must be a list of colours like #1F5FD0. Give them as a list, then try again.")
        given = list(inks or [])
        if 0 < len(given) < MIX.MIN_INKS:
            _fail(f"Mixing needs at least {MIX.MIN_INKS} filaments; only one was given. "
                  "Add another, then try again.")
        if len(given) > MIX.MAX_INKS:
            _fail(f"Mixing takes at most {MIX.MAX_INKS} filaments; {len(given)} were given. "
                  "Remove some, then try again.")
        layer = float(V.number(layer_mm, "layer_mm", 0.0, 2.0, 0.0))
        unit = V.choice(scale_unit, "scale_unit", ("mm", "cm", "in"), "mm")
        # Without a printer named, the answer is what it always was: cyan, magenta,
        # yellow, white and black, priced as five tools on one nozzle. A printer
        # remembered from elsewhere must not quietly change the inks of a call that
        # did not ask for one.
        named = str(printer_id or "").strip()
        if named:
            machine = self._tools_machine(named)
            tools = TOOLS.answer(machine)["tools"]
        else:
            machine, tools = None, TOOLS.default_tools(None)
        if not given and named:
            given = TOOLS.colour_inks(tools)
            if len(given) < MIX.MIN_INKS:
                if int(tools["count"]) <= 1:
                    _fail(TOOLS.ONE_FILAMENT_WARNING)
                _fail("This printer's tools have only one colour tool, and mixing needs at least two. "
                      "Under Full colour, open What each tool holds, set another tool to Colour, then try again.")
        if not layer:
            layer = float(P.profile(printer_id=machine["id"])["layer_mm"]) if machine else 0.2

        with self.lock:
            st, shares, slots = None, None, None
            if colours:
                asked = [str(c) for c in list(colours)[:MAX_COUNT * 4]]
            else:
                st = self._painted()
                if st.paint.get("mode") == "full":
                    # A full-colour paint answers from its own recipes (fine shares).
                    return self._full_preview(st, list(inks or []), named, machine, tools, layer, unit, first,
                                              backing)
                palette = st.paint["palette"]
                asked = [e["hex"] for e in palette]
                shares = [float(e.get("share", 0.0)) for e in palette]
                slots = list(range(1, len(palette) + 1))
        try:
            fitted, calibration = CAL.applying(TOOLS._key(machine), [i["hex"] for i in MIX._inks(given or None)])
            found = MIX.plan(asked, given or None, shares=shares, model=fitted)
        except ValueError as why:
            _fail(f"{str(why).rstrip('.')}. Check the colours, then try again.")
        if slots:
            for slot, entry in zip(slots, found["colours"]):
                entry["slot"] = slot
        for entry in found["colours"]:
            # The Printed view draws these: layer k of the colour is pattern[k % len].
            entry["pattern"] = TOOLS.layer_pattern(entry["parts"])
        if inks:
            # Inks of the caller's own: the tools are those inks, changed the printer's way.
            tools = TOOLS.from_inks(found["inks"], tools["change"])
        out = {"success": True, "mix": found, "tools": tools, "calibration": calibration}
        if st is not None:
            out["state_id"] = st.id
            present, used, used_first = self._mix_layers(st, layer, unit, first)
            out["stats"] = TOOLS.stats(present, [c["parts"] for c in found["colours"]], tools["change"], used,
                                       used_first,
                                       backing=self._backing_behind(present, tools, found["colours"], backing))
        return out

    # ------------------------------------------------------------------ full colour (2.4.13)
    @staticmethod
    def _stamp(fitted, status) -> dict | None:
        """What a paint records of the calibration its recipes were predicted with."""
        if fitted is None:
            return None
        return {"params": fitted.params.to_dict(), "printed": list(fitted.printed), "fitted": status.get("fitted")}

    @staticmethod
    def _same_stamp(one, other) -> bool:
        if one is None or other is None:
            return one is None and other is None
        return one.get("params") == other.get("params") and list(one.get("printed") or []) == \
            list(other.get("printed") or [])

    def _full_inks(self, printer_id, inks):
        """
        (machine, tools, colour inks, their tool numbers) for full colour: `inks` when
        given (a person's own filaments with no filament printer: tools 1..n), else the
        named printer's colour tools, else the tools for no printer (the generic five,
        or the person's own for it), as the exports use. Refused in words.
        """
        from engine.cmyk import export as MIXOUT
        from engine.cmyk import plan as MIX
        from engine.cmyk import tools as TOOLS

        if inks is not None and (not isinstance(inks, (list, tuple))
                                 or any(not isinstance(v, (str, dict)) for v in inks)):
            _fail("The filaments (inks) must be a list of colours like #1F5FD0. Give them as a list, then try again.")
        given = list(inks or [])
        named = str(printer_id or "").strip()
        machine = self._tools_machine(named) if named else None
        tools = TOOLS.answer(machine)["tools"]
        if given:
            if not MIX.MIN_INKS <= len(given) <= MIX.MAX_INKS:
                _fail(f"Full colour mixes between {MIX.MIN_INKS} and {MIX.MAX_INKS} filaments; {len(given)} "
                      f"{'was' if len(given) == 1 else 'were'} given. Change the list, then try again.")
            try:
                mix_inks = MIX._inks(given)
            except ValueError as why:
                _fail(f"{str(why).rstrip('.')}. Check the colours, then try again.")
            tools = TOOLS.from_inks(mix_inks, tools["change"])
            return machine, tools, mix_inks, list(range(1, len(mix_inks) + 1))
        try:
            MIXOUT.check_tools(tools)
        except MIXOUT.ExportError as why:
            _fail(str(why))
        return machine, tools, TOOLS.colour_inks(tools), MIXOUT.colour_tools(tools)

    def full_colour(self, count: int = 0, min_detail_mm: float = 0.8, printer_id: str = "", inks=None) -> dict:
        """
        Full colour: the model's own colours (texture or vertex colours) grouped into up
        to `count` colours (0 = Auto: as few as hold every colour but the rarest 1 %
        within DE 8; else 2 to 64, the panel offering 16, 32 and 64), each printed as a
        mix of the colour filaments with free shares ("Cyan 70 % + Yellow 30 %").

        The filaments are `inks` when given (hex colours, 2 to 9), else the colour tools
        of `printer_id`, else the tools for no printer (cyan, magenta, yellow, white and
        black unless the person set their own). Groups that end on the same mix are
        joined, specks smaller than `min_detail_mm` repainted, and the result is one
        undo step of paint (`mode: "full"`): each palette entry's `hex` is the colour
        asked for and its `recipe` the mix, what it prints as and how far off that is.
        """
        from engine.cmyk import calibrate as CAL
        from engine.cmyk import fullcolour as FULL
        from engine.cmyk import tools as TOOLS

        with self.lock:
            st = self._require()
            try:
                asked = float(count if count not in (None, "") else 0)
            except (TypeError, ValueError):
                asked = float("nan")
            if not (asked == 0 or (2 <= asked <= FULL.FULL_MAX)) or asked != int(asked):
                _fail(f"Choose Auto, or a number of colours from 2 to {FULL.FULL_MAX} (16, 32 or 64 in the panel), "
                      "then try again.")
            count = int(asked)
            detail_mm = float(V.number(min_detail_mm, "min_detail_mm", 0.0, 20.0, 0.8))
            machine, _, mix_inks, numbers = self._full_inks(printer_id, inks)

            source = self._colour_source(st)
            if source is None and st.paint is None:
                _fail("This model has no colours of its own. Paint it, or open a textured model, then try again.")
            # No colours of its own and a full-colour paint already: the groups are all
            # there is to group again, so they can merge but never come back apart.
            regrouped = source is None and st.paint.get("mode") == "full"
            if len(st.mesh.faces) > FULL.MAX_FACES:
                _fail(f"This model has {len(st.mesh.faces):,} faces, more than the {FULL.MAX_FACES:,} Full colour "
                      "works on. Simplify it first, then make full colour again.")
            st, refined, failed = self._refine_for_colour(st, source)
            if failed is not None:
                return failed

            what = f"{count} colours" if count else "as many colours as it needs"
            with self._job("colours", f"Grouping the model's colours into {what} and mixing each",
                           faces=len(st.mesh.faces)):
                face_rgb = self._face_colours(st) if source is not None else self._shown_colours(st)
                if face_rgb is None or len(face_rgb) != len(st.mesh.faces):
                    _fail("The colours could not be read off this model's surface. Try Unwrap UV "
                          "again in the Textures panel, or re-open the file.")
                area = np.asarray(st.mesh.area_faces, dtype=np.float64)
                hand = self._hand(st)
                if hand is not None:
                    face_rgb = np.array(face_rgb, dtype=np.uint8)
                    painted = np.array([FC.hex_to_rgb(e["hex"]) for e in st.paint["palette"]], dtype=np.uint8)
                    face_rgb[hand] = painted[st.paint["slots"][hand].astype(np.int64) - 1]
                fitted, calibration = CAL.applying(TOOLS._key(machine), [i["hex"] for i in mix_inks])
                try:
                    made = FULL.make(face_rgb, area, mix_inks, count, model=fitted)
                except ValueError as why:
                    _fail(f"{str(why).rstrip('.')}.")
                speck, size_note = self._detail(st, detail_mm, "make full colour again")
                slots, repainted = FC.despeckle(st.mesh, made["slots"], speck)
                if detail_mm > 0:
                    slots, teeth = FC.smooth_boundaries(st.mesh, slots)
                    slots, again = FC.despeckle(st.mesh, slots, speck)
                    repainted += teeth + again
                if hand is not None:
                    slots = np.array(slots)
                    repainted = max(0, repainted - int((slots[hand] != made["slots"][hand]).sum()))
                    slots[hand] = made["slots"][hand]
                palette = [FULL.entry(number, e) for number, e in enumerate(made["entries"], start=1)]
                slots, palette = FC.compact(slots, FC.measure(slots, area, palette))
                palette = FC.measure(slots, area, palette)
                swatch, table = FC.swatches(face_rgb, area)

            out_of_reach = [e for e in palette if e["recipe"]["out_of_gamut"]]
            notes = FULL.notes(made, count, sum(e["share"] for e in out_of_reach), len(out_of_reach))
            if regrouped:
                notes.insert(0, "This model has no colours of its own, so the colours of its last full-colour paint "
                                "were grouped again. They can be joined but not split apart: for more colours, Undo "
                                "back to the paint they came from.")
            missing = FULL.missing_inks_note(mix_inks)
            if missing:
                notes.append(missing)
            if size_note:
                notes.append(size_note)
            if refined:
                notes.append(f"The model's triangles were larger than the detail in its colours, so they were "
                             f"split ({refined[0]:,} → {refined[1]:,} faces) to keep colour edges sharp. "
                             "The shape is unchanged.")
            if repainted:
                notes.append(f"{repainted:,} faces in specks smaller than {speck:.3g} mm, or sticking out "
                             "of a colour's edge, were repainted to match their surroundings.")
            if hand is not None:
                notes.append(f"{int(hand.sum()):,} faces you painted by hand were counted as the colour "
                             "you gave them, not the colour of the texture underneath.")
            ink_list = [{"hex": i["hex"], "name": i["name"], "code": i["code"], "tool": number,
                         "printed_hex": i.get("printed_hex", i["hex"])} for i, number in zip(made["inks"], numbers)]
            paint = {"slots": slots, "palette": palette, "notes": notes, "mode": "full", "ratios": "fine",
                     "requested": count, "min_detail_mm": detail_mm, "repainted": int(repainted), "filaments": [],
                     "source": source or "paint", "swatch": swatch, "auto": slots, "swatches": table,
                     "inks": ink_list, "printer_id": machine["id"] if machine else "",
                     "inks_given": bool(inks), "calibration": self._stamp(fitted, calibration),
                     "clusters": made["clusters"], "radius_de": made["radius"], "auto_de": FULL.AUTO_DE,
                     "reached": made["reached"]}
            if hand is not None:
                paint["hand"] = hand.astype(np.uint8)
            paint["swatches"] = self._swatch_table(paint, area)
            new = self._push_paint(st, paint, "full_colour", {"colours": len(palette)})
            self.log(f"State #{new.id} (colours): full colour, {len(palette)} colour{'s' if len(palette) != 1 else ''} "
                     f"mixed from {', '.join(i['name'] for i in ink_list)}", "ok")
            for note in notes:
                self.log(note, "info")
            out = self._result(new)
            out["full_colour"] = self._full_summary(new.paint, calibration)
            return out

    @staticmethod
    def _full_summary(paint, calibration) -> dict:
        """The figures the panel's result line shows for a full-colour paint."""
        palette = paint["palette"]
        mixed = [e for e in palette if isinstance(e.get("recipe"), dict)]      # a hand edit may lack one
        out_of_reach = [e for e in mixed if e["recipe"]["out_of_gamut"]]
        return {"colours": len(palette), "clusters": paint.get("clusters"), "radius_de": paint.get("radius_de"),
                "auto": not paint.get("requested"), "reached": paint.get("reached"),
                "out_of_gamut": len(out_of_reach), "out_of_gamut_share": round(sum(e["share"] for e in out_of_reach), 4),
                "worst": round(max((e["recipe"]["delta_e"] for e in mixed), default=0.0), 1),
                "mixed": sum(1 for e in mixed if len(e["recipe"]["parts"]) > 1),
                "inks": paint["inks"], "calibration": calibration, "notes": paint.get("notes", [])}

    def _full_recipes(self, st, inks_now, fitted, status=None) -> tuple:
        """
        The recipe of every palette entry of a full-colour paint for `inks_now` and the
        calibration `fitted`: the paint's own where it still holds, re-planned (fine
        shares) where it does not. All of them when the filaments or the calibration
        changed; only the stale ones (a colour changed or added by hand) otherwise, so
        an edit to one colour never moves another's mix.

        Returns (recipes, mixing inks with printed_hex, how many were re-planned).
        """
        from engine.cmyk import fullcolour as FULL

        paint = st.paint
        palette = paint["palette"]
        kept_inks = paint.get("inks") or []
        same_inks = [_norm_hex(i["hex"]) for i in kept_inks] == [_norm_hex(i["hex"]) for i in inks_now]
        same_model = self._same_stamp(paint.get("calibration"), self._stamp(fitted, status or {}))
        stale = [index for index, e in enumerate(palette)
                 if not (same_inks and same_model) or not isinstance(e.get("recipe"), dict)
                 or str(e["recipe"].get("asked", "")).upper() != str(e["hex"]).upper()]
        recipes = [e.get("recipe") for e in palette]
        if not stale and same_inks:
            inks = [{"hex": i["hex"], "name": i["name"], "code": i["code"],
                     "printed_hex": i.get("printed_hex", i["hex"])} for i in kept_inks]
            return recipes, inks, 0
        try:
            found, fresh = FULL.recipes_for([palette[i]["hex"] for i in stale], [dict(i) for i in inks_now],
                                            shares=[float(palette[i].get("share", 0.0)) for i in stale],
                                            model=fitted)
        except ValueError as why:
            _fail(f"{str(why).rstrip('.')}. Check the colours, then try again.")
        for index, made in zip(stale, fresh):
            recipes[index] = made
        return recipes, found["inks"], len(stale)

    @staticmethod
    def _paint_tools(paint) -> tuple:
        """
        With no printer named: the filaments a full-colour paint was mixed from, as
        tools 1 to N (or the tools of the printer it was made for), judged against that
        printer's calibration. What the preview shows, so what the export writes.
        Returns (machine, calibration key, inks, tools).
        """
        from engine.cmyk import plan as MIX
        from engine.cmyk import tools as TOOLS

        inks_now = [{k: i[k] for k in ("hex", "name", "code")} for i in paint.get("inks") or []]
        if len(inks_now) < MIX.MIN_INKS:
            _fail("This full-colour paint does not say which filaments it was mixed from. Make full colour "
                  "again, then try again.")
        key = str(paint.get("printer_id") or "")
        try:
            machine = TOOLS.machine(key) if key else None
        except TOOLS.ToolsError:
            machine, key = None, ""
        tools = TOOLS.answer(machine)["tools"] if not paint.get("inks_given") else \
            TOOLS.from_inks(MIX._inks(inks_now), TOOLS.default_tools(None)["change"])
        return machine, key, inks_now, tools

    def _full_preview(self, st, inks, named, machine, tools, layer, unit, first, backing="auto") -> dict:
        """mix_preview for a full-colour paint (the lock is held)."""
        from engine.cmyk import calibrate as CAL
        from engine.cmyk import plan as MIX
        from engine.cmyk import tools as TOOLS

        paint = st.paint
        if inks:
            try:
                inks_now = MIX._inks(inks)
            except ValueError as why:
                _fail(f"{str(why).rstrip('.')}. Check the colours, then try again.")
            key = TOOLS._key(machine)
        elif named:
            inks_now, key = TOOLS.colour_inks(tools), TOOLS._key(machine)
        else:
            machine, key, inks_now, tools = self._paint_tools(paint)
        if len(inks_now) < MIX.MIN_INKS:
            _fail("This full-colour paint does not say which filaments it was mixed from. Make full colour "
                  "again, then try again.")
        fitted, calibration = CAL.applying(key, [i["hex"] for i in inks_now])
        recipes, mix_inks, replanned = self._full_recipes(st, inks_now, fitted, calibration)
        palette = paint["palette"]
        colours = []
        for number, (entry, r) in enumerate(zip(palette, recipes), start=1):
            colours.append({"slot": number, "asked": entry["hex"], "label": r["label"], "words": r["words"],
                            "parts": [list(p) for p in r["parts"]], "hex": r["printed_hex"],
                            "cycle_hex": r.get("cycle_hex", r["printed_hex"]), "delta_e": r["delta_e"],
                            "out_of_gamut": bool(r["out_of_gamut"]), "share": float(entry.get("share", 0.0)),
                            "pattern": list(r["pattern"]), "sublayers": [list(s) for s in r["sublayers"]]})
        out_share = sum(c["share"] for c in colours if c["out_of_gamut"])
        from engine.cmyk import gamut as GAMUT
        found = {"inks": mix_inks, "colours": colours, "limit": GAMUT.OUT_OF_GAMUT, "fewer_swaps": True,
                 "out_of_gamut": sum(1 for c in colours if c["out_of_gamut"]),
                 "out_of_gamut_share": round(out_share, 4),
                 "worst": round(max((c["delta_e"] for c in colours), default=0.0), 1),
                 "ratios": "fine", "replanned": replanned}
        if inks:
            tools = TOOLS.from_inks(mix_inks, tools["change"])
        out = {"success": True, "mix": found, "tools": tools, "calibration": calibration, "ratios": "fine",
               "state_id": st.id}
        present, used, used_first = self._mix_layers(st, layer, unit, first)
        parts = [c["parts"] for c in colours]
        out["tops"] = self._tops_advice(st, colours, mix_inks)
        behind = self._backing_behind(present, tools, colours, backing)
        out["stats"] = TOOLS.stats(present, parts, tools["change"], used, used_first,
                                   patterns=[c["pattern"] for c in colours], backing=behind)
        out["stats_sublayers"] = TOOLS.stats(present, parts, tools["change"], used, used_first,
                                             patterns=[[sorted({int(i) for i, _ in p})] for p in parts],
                                             first=[c["pattern"][0] for c in colours], backing=behind)
        return out

    @staticmethod
    def _tops_advice(st, colours, inks) -> dict:
        """Which filament tops each mix with Mixed color sublayer on, and a better order (tops.py)."""
        from engine.cmyk import tops as TOPS

        slots = np.asarray(st.paint["slots"], dtype=np.int64)
        weights = TOPS.up_weights(np.asarray(st.mesh.face_normals)[:, 2], np.asarray(st.mesh.area_faces), slots,
                                  len(colours))
        found = TOPS.advice([c["parts"] for c in colours], [c["asked"] for c in colours], inks, weights)
        found["inks"] = [{"hex": i["hex"], "name": i["name"], "code": i["code"]} for i in inks]
        return found

    @staticmethod
    def _backing_behind(present, tools, colours, backing) -> list:
        """The backing the export would choose, as stats counts it (tools.backing_layers); none
        where it cannot be had (no white tool for White, say): the export says why."""
        from engine.cmyk import export as MIXOUT
        from engine.cmyk import tools as TOOLS

        printed = [c["hex"] for c in colours]
        shares = [float(c.get("share", 0.0)) for c in colours]
        numbers = MIXOUT.colour_tools(tools)
        try:
            if str(backing or "").strip().lower() == "matched":
                matched = MIXOUT.matched_backing(tools, printed)
                return TOOLS.backing_layers(present, numbers, matched=matched, light=matched["light"],
                                            either=matched["either"], shares=shares)
            chosen, _ = MIXOUT.choose_backing(backing or "auto", tools, list(zip(printed, shares)))
        except MIXOUT.ExportError:
            return []
        return TOOLS.backing_layers(present, numbers, single=(chosen or {}).get("tool"))

    def _full_painted(self):
        """The current state, refused in the Full colour path's own words when it has no full-colour paint."""
        st = self._require()
        if st.paint is None or st.paint.get("mode") != "full":
            _fail(NOT_FULL_YET)
        return st

    def _full_export_plan(self, st, printer_id, method, layer_mm, first_layer_mm, backing, inks=None,
                          segment_mm=0.0) -> dict:
        """
        Everything a full-colour export decides before it writes, each refused in
        words: cheap (no geometry), so the window asks it before the save dialog opens.
        """
        from engine.cmyk import calibrate as CAL
        from engine.cmyk import export as MIXOUT
        from engine.cmyk import tools as TOOLS

        if st.paint is None or st.paint.get("mode") != "full":
            _fail(NOT_FULL_YET)
        method = str(method or "mixed").strip().lower()
        if method not in MIXOUT.FULL_METHODS:
            _fail(f"The method must be Bambu Studio mixed filaments (mixed), PrusaSlicer ColorMix (prusa), Layer "
                  f"bands (bands) or Dithered patches (dither); '{method[:20]}' is not one of them.")
        from engine.cmyk import dither as DITHER
        segment = float(V.number(segment_mm, "segment_mm", 0.0, 50.0, 0.0)) or DITHER.SEGMENT_MM
        if method == "dither" and segment < 1.0:
            _fail("Patches shorter than 1 mm are more start and stop marks than colour. Choose a patch length "
                  "of 2, 4 or 8 mm, then export again.")
        try:
            layer, first = MIXOUT.heights(layer_mm, first_layer_mm,
                                          MIXOUT.MIXED_LAYER_MM if method == "mixed" else MIXOUT.DEFAULT_LAYER_MM)
        except MIXOUT.ExportError as why:
            _fail(str(why))
        if str(printer_id or "").strip():
            machine, tools = self._mix_tools(printer_id)
            key = TOOLS._key(machine)
        else:
            # No printer named: the filaments the preview shows (those named here, else
            # the paint's own), not a generic five the rows and the viewport never showed.
            if inks:
                from engine.cmyk import plan as MIX
                try:
                    given = MIX._inks(inks)
                except ValueError as why:
                    _fail(f"{str(why).rstrip('.')}. Check the colours, then try again.")
                machine, key = None, ""
                tools = TOOLS.from_inks(given, TOOLS.default_tools(None)["change"])
            else:
                machine, key, _, tools = self._paint_tools(st.paint)
            try:
                MIXOUT.check_tools(tools)
            except MIXOUT.ExportError as why:
                _fail(str(why))
        inks_now, numbers = TOOLS.colour_inks(tools), MIXOUT.colour_tools(tools)
        fitted, calibration = CAL.applying(key, [i["hex"] for i in inks_now])
        recipes, mix_inks, replanned = self._full_recipes(st, inks_now, fitted, calibration)
        palette = st.paint["palette"]
        shortened = 0
        if method != "mixed":
            # Printed as whole layers in turn: a mix that repeats only every 30 layers would be
            # stripes. Those are mixed again from the ones that repeat within SHORT_CYCLE.
            from engine.cmyk import fullcolour as FULL
            from engine.cmyk import palette as PALETTE
            long = [i for i, r in enumerate(recipes) if len(r.get("pattern") or []) > PALETTE.SHORT_CYCLE]
            if long:
                try:
                    _, fresh = FULL.recipes_for([palette[i]["hex"] for i in long], [dict(i) for i in inks_now],
                                                shares=[float(palette[i].get("share", 0.0)) for i in long],
                                                model=fitted, max_cycle=PALETTE.SHORT_CYCLE)
                except ValueError as why:
                    _fail(f"{str(why).rstrip('.')}. Check the colours, then try again.")
                recipes = list(recipes)
                for index, made in zip(long, fresh):
                    recipes[index] = made
                shortened = len(long)
        slots = st.paint["slots"].astype(np.int64)
        if len(slots) != len(st.mesh.faces) or (len(slots) and slots.max() > len(palette)):
            _fail("The colours no longer match the model's faces. Make full colour again, then export.")
        area = np.bincount(np.clip(slots, 0, len(palette)), weights=np.asarray(st.mesh.area_faces),
                           minlength=len(palette) + 1)[1:]
        matched = None
        try:
            if str(backing or "").strip().lower() == "matched":
                if method not in MIXOUT.MATCHED_METHODS:
                    _fail("White or black under each colour works with Bambu Studio's mixed filaments only. Choose "
                          "the Mixed filaments method, or one backing (Auto, White, Black or None).")
                matched = MIXOUT.matched_backing(tools, [r["printed_hex"] for r in recipes])
                chosen, notes = None, []
            else:
                chosen, notes = MIXOUT.choose_backing(backing, tools, [(r["printed_hex"], a)
                                                                       for r, a in zip(recipes, area)])
            states, rows, definitions = (MIXOUT.mixed_definitions(recipes, numbers, int(tools["count"]),
                                                                  MIXOUT.SLICER_OF[method])
                                         if method in MIXOUT.MIXING_METHODS else (None, [], ""))
        except MIXOUT.ExportError as why:
            _fail(str(why))
        if shortened:
            notes = list(notes) + [
                f"{shortened} of the {len(palette)} mixes would repeat only every 11 or more layers when printed a "
                f"whole layer of each filament at a time, which shows as stripes, so {'it was' if shortened == 1 else 'they were'} "
                "mixed again from shorter repeats, a little further from the colour. Bambu Studio's mixed filaments "
                "with Mixed color sublayer on print the closer mixes."]
        if replanned:
            notes = list(notes) + [
                f"{replanned} of the {len(palette)} colours {'was' if replanned == 1 else 'were'} mixed again for "
                + (f"the filaments the {_printer_name(machine)} holds" if machine else "these filaments")
                + ", so the file's mixes differ from the ones shown before. The how-to-print notes list the "
                "mixes in the file."]
        patterns = [[numbers[int(i)] for i in r["pattern"]] for r in recipes]
        return {"method": method, "layer": layer, "first": first, "machine": machine, "tools": tools,
                "numbers": numbers, "inks": mix_inks, "recipes": recipes, "palette": palette, "slots": slots,
                "area": area, "chosen": chosen, "notes": notes, "states": states, "rows": rows,
                "definitions": definitions, "patterns": patterns, "fitted": fitted, "calibration": calibration,
                "replanned": replanned, "segment": segment, "matched": matched}

    def export_full_colour(self, path: str, printer_id: str = "", method: str = "mixed", layer_mm: float = 0.0,
                           first_layer_mm: float = 0.0, backing: str = "auto", scale_unit: str = "mm",
                           inks=None, segment_mm: float = 0.0, colour_skin_mm: float = 0.0,
                           backing_skin_mm: float = 0.0) -> dict:
        """
        Write a full-colour paint for the slicer. `method` "mixed" (the default): a 3MF
        that Bambu Studio 2.9.2 or later opens with its own mixed filaments (filament k
        = tool k, then one mixed filament per mix, every triangle painted whole), to be
        opened on its own on an empty plate; Snapmaker Orca takes it too, imported as
        geometry. "prusa": the same mixes as PrusaSlicer 2.9.6's ColorMix (virtual
        extruders), opened with File > Open Project. "bands": the 2.4.10 export, each mix cut
        into layer bands of its cycle, for any slicer that reads painted 3MF. "dither":
        each mix cut into small patches of its filaments, scattered layer by layer
        (dither.py): walls in `segment_mm` segments (0 = 4 mm), tops and shallow
        slopes in 1 mm squares, so tops mix too and no stripes line up.

        Heights: `layer_mm` 0 is 0.2 mm for mixed (Bambu's guide) and 0.12 mm otherwise;
        `first_layer_mm` 0 is 0.2 mm. For mixed they only count the cost (the slicer
        decides its layers); for bands and dither the slicer must use exactly these. `backing` as
        export_mixed. A `-how-to-print.txt` beside the file has the slicer steps, which
        the result carries too. Changes nothing in the model.

        Filaments: `printer_id`'s tools; with none, `inks` (hex colours, or {hex, name,
        code}) as tools 1 to N, as mix_preview takes them; with neither, the filaments
        the paint was mixed from.
        """
        from engine import colour_export as CE
        from engine import filament_changes as FCH
        from engine.cmyk import bands as BANDS
        from engine.cmyk import dither as DITHER
        from engine.cmyk import export as MIXOUT
        from engine.cmyk import skins as SKINS
        from engine.cmyk import tools as TOOLS
        from engine.mesh_exporter import prepare_for_export
        from engine.version import __version__

        with self.lock:
            st = self._full_painted()
            unit = V.choice(scale_unit, "scale_unit", ("mm", "cm", "in"), "mm")
            plan = self._full_export_plan(st, printer_id, method, layer_mm, first_layer_mm, backing, inks,
                                          segment_mm)
            segment = plan["segment"]
            colour_mm = float(V.number(colour_skin_mm, "colour_skin_mm", 0.0, SKINS.MAX_MM, 0.0)) or SKINS.COLOUR_MM
            backing_mm = float(V.number(backing_skin_mm, "backing_skin_mm", 0.0, SKINS.MAX_MM, 0.0)) or SKINS.BACKING_MM
            if plan["matched"] is not None and (colour_mm < SKINS.MIN_MM or backing_mm < SKINS.MIN_MM):
                _fail(f"Choose skins from {SKINS.MIN_MM:g} to {SKINS.MAX_MM:g} mm thick, then export again.")
            skins = written = None
            p = V.output_path(path, ".3mf")
            method, layer, first, machine, tools = (plan["method"], plan["layer"], plan["first"], plan["machine"],
                                                    plan["tools"])
            palette, slots, area, recipes = plan["palette"], plan["slots"], plan["area"], plan["recipes"]
            chosen, notes, patterns = plan["chosen"], list(plan["notes"]), plan["patterns"]
            filament_list = MIXOUT.filaments(tools)
            face_recipe = np.clip(slots - 1, 0, len(palette) - 1)
            ink_patterns = [list(r["pattern"]) for r in recipes]
            parts = [r["parts"] for r in recipes]

            title = {"mixed": "the mixed filaments", "prusa": "PrusaSlicer's mixed extruders",
                     "bands": f"{layer:g} mm layer bands",
                     "dither": f"dithered patches ({segment:g} mm on walls)"}[method]
            with self._job("export", f"Writing full colour as {title}", faces=len(st.mesh.faces)):
                mesh_mm = prepare_for_export(st.mesh, unit, True)
                try:
                    layers = BANDS.layers_of(mesh_mm, layer, first)["count"]
                except BANDS.BandsError as why:
                    _fail(str(why))
                present, used, _ = FCH.colours_per_layer(st.mesh, slots, layer, mm_per_unit=UNITS.UNITS[unit][1],
                                                         first_mm=first)
                # The backing prints on its layers too, whatever the colours: counted with them.
                matched_now = plan["matched"]
                behind = TOOLS.backing_layers(
                    present, plan["numbers"], single=(chosen or {}).get("tool"), matched=matched_now,
                    light=matched_now["light"] if matched_now else None,
                    either=matched_now.get("either") if matched_now else None, shares=list(area))
                cycle_stats = TOOLS.stats(present, parts, tools["change"], used, first, patterns=ink_patterns,
                                          backing=behind)
                listed = [{"slot": number, "asked": e["hex"], "label": r["label"], "words": r["words"],
                           "parts": [list(x) for x in r["parts"]],
                           # Bands and dither print the cycle snapped to whole layers, not the free mix.
                           "hex": (r["printed_hex"] if method in MIXOUT.MIXING_METHODS
                                   else r.get("cycle_hex", r["printed_hex"])),
                           "cycle_hex": r.get("cycle_hex", r["printed_hex"]), "delta_e": r["delta_e"],
                           "tools": pattern}
                          for number, (e, r, pattern) in enumerate(zip(palette, recipes, patterns), start=1)]
                # The colour filaments with the tool each is in: a full-colour paint opened again
                # is mixed from these (_reopened_full_colour).
                meta = {"mode": "full", "method": method, "layer_mm": layer, "first_layer_mm": first,
                        "backing_tool": chosen["tool"] if chosen else None, "tools": int(tools["count"]),
                        "inks": [{"hex": i["hex"], "name": i["name"], "code": i["code"], "tool": int(n)}
                                 for i, n in zip(TOOLS.colour_inks(tools), plan["numbers"])],
                        "printer_id": machine["id"] if machine else "", "recipes": listed}
                if method in MIXOUT.MIXING_METHODS:
                    states = np.asarray(plan["states"], dtype=np.int64)
                    face_state = states[face_recipe]
                    out_mesh = mesh_mm
                    # Bambu's sublayers put every filament of a mix in every layer; PrusaSlicer
                    # prints whole layers of each in turn, as the layer bands do.
                    stats = cycle_stats if method == "prusa" else TOOLS.stats(
                        present, parts, tools["change"], used, first,
                        patterns=[[sorted({int(i) for i, _ in x})] for x in parts],
                        first=[x[0] for x in ink_patterns], backing=behind)
                    for item, state in zip(listed, plan["states"]):
                        item["state"] = int(state)
                    built = None
                    if plan["matched"] is not None:
                        light = np.asarray(plan["matched"]["light"], dtype=bool)[face_recipe]
                        either = np.asarray(plan["matched"].get("either") or [False] * len(recipes),
                                            dtype=bool)[face_recipe]
                        try:
                            built = SKINS.build(np.asarray(mesh_mm.vertices), np.asarray(mesh_mm.faces), face_state,
                                                light, plan["matched"]["white"]["tool"],
                                                plan["matched"]["black"]["tool"], colour_mm, backing_mm,
                                                face_either=either)
                        except SKINS.NotSolid:
                            # Not closed: save it with one backing rather than refuse, and say how to
                            # get white and black.
                            chosen, said = MIXOUT.choose_backing("auto", tools, [(r["printed_hex"], a)
                                                                                for r, a in zip(recipes, area)])
                            meta["backing_tool"] = chosen["tool"] if chosen else None
                            notes += ["White or black under each colour needs a closed model, and this one has gaps, "
                                      "so it was saved with Auto backing instead. To have both, run Make printable "
                                      "(or Repair) and export again."] + list(said)
                        except SKINS.SkinsError as why:
                            _fail(str(why))
                    mixes = [{"state": row["state"], "tools": row["tools"], "parts": row["parts"],
                              "label": next(i["label"] for i in listed if i["state"] == row["state"]),
                              "words": next(i["words"] for i in listed if i["state"] == row["state"]),
                              "hex": next(i["hex"] for i in listed if i["state"] == row["state"])}
                             for row in plan["rows"]]
                    meta["definitions"] = plan["definitions"]
                    # ColorMix cycles whole layers, so a model with too few layers for a cycle is
                    # said, as with layer bands; Bambu's sublayers mix inside every layer.
                    notes += MIXOUT.cannot_mix_notes(mesh_mm, face_recipe, patterns, [r["label"] for r in recipes],
                                                     layers if method == "prusa" else None, layer, first)
                    steps = MIXOUT.full_steps(method, layer, first, chosen, filament_list, len(mixes))
                    file_palette = ([{"hex": f["hex"], "name": f["name"]} for f in filament_list]
                                    + [{"hex": m["hex"], "name": f"Mix {m['label']}"} for m in mixes])
                    if method == "prusa":
                        spectrum = MIXOUT.prusa_spectrum(filament_list, mixes)
                        write = (lambda: CE.write_3mf(
                            out_mesh, face_state, file_palette, p, paint_all=True, mixed=meta,
                            prusa_spectrum=spectrum, application=f"Meshwright-{__version__}"))
                        intro = f"Before you slice, in PrusaSlicer {MIXOUT.PRUSA_MIN} or later:"
                        ending = [f"If the mixes do not appear, check that PrusaSlicer is {MIXOUT.PRUSA_MIN} or later and "
                                  "that the file", "was opened with File > Open Project, or use the Layer bands method."]
                        tools_n = len(filament_list)
                        more = (["Mixed colours (extruder number in PrusaSlicer, then the mix):", ""]
                                + [f"  {m['state']}  {m['words']}, prints as {m['hex']}" for m in mixes] + [""]
                                + [f"These numbers are for a printer with {tools_n} extruders in PrusaSlicer. With more, "
                                   "the mixed extruders come after yours,",
                                   "so each number moves up by the difference. With fewer, a mix that needs a missing "
                                   "extruder is left out.", ""])
                    elif built is not None:
                        matched = dict(plan["matched"], colour_mm=colour_mm, backing_mm=backing_mm)
                        skins = {"colour_mm": colour_mm, "backing_mm": backing_mm, "white_share": built["white_share"],
                                 "inside": built["inside"], "zone": built["zone"], "white": matched["white"],
                                 "black": matched["black"], "parts": [x["name"] for x in built["parts"]],
                                 "segment_mm": colour_mm}
                        meta["skins"] = skins
                        write = (lambda: CE.write_parts_3mf(
                            built["parts"], file_palette, p, mixed=meta,
                            project_settings=MIXOUT.project_settings(filament_list, plan["definitions"]),
                            application=f"Meshwright-{__version__}", tools=len(filament_list)))
                        # Beside the other settings to make before slicing, not after the tips.
                        steps = steps[:3] + MIXOUT.matched_steps(matched, built) + steps[3:]
                        if built["alone"] == "failed":
                            notes.append(f"{built['other'].capitalize()} could not be cut out under the colours that "
                                         f"want it, so {built['inside']} is behind every colour. Repairing the model "
                                         "(Make printable) and exporting again may let it.")
                        written = sum(len(x["faces"]) for x in built["parts"])
                        if written > HEAVY_SKINS * len(mesh_mm.faces):
                            notes.append(f"The file has {written:,} triangles, {written / len(mesh_mm.faces):.0f} times "
                                         "the model's: light and dark colours are finely mixed over it, and the edge "
                                         "between the white and the black part follows them. Bambu Studio takes "
                                         "longer to open it. Choose Auto backing to keep the file small.")
                        notes.append("The colours shown are predicted without the backing behind them. How much white "
                                     "or black shows through depends on the filament: very opaque filament (such as "
                                     "Bambu's PLA Palette) probably changes them little behind "
                                     f"{colour_mm:g} mm of colour, translucent filament more. Print the calibration card "
                                     "to see it on your printer.")
                        intro = f"Before you slice, in Bambu Studio {MIXOUT.BAMBU_MIN} or later:"
                        ending = [f"If the mixes do not appear, check that Bambu Studio is {MIXOUT.BAMBU_MIN} or later and "
                                  "that the file", "was opened on its own as a project, or use the Layer bands method."]
                        more = (["Mixed colours (filament number in Bambu Studio, then the mix):", ""]
                                + [f"  {m['state']}  {m['words']}, prints as {m['hex']}" for m in mixes] + [""])
                    else:
                        write = (lambda: CE.write_3mf(
                            out_mesh, face_state, file_palette, p, paint_all=True, mixed=meta,
                            project_settings=MIXOUT.project_settings(filament_list, plan["definitions"]),
                            application=f"Meshwright-{__version__}"))
                        intro = f"Before you slice, in Bambu Studio {MIXOUT.BAMBU_MIN} or later:"
                        ending = [f"If the mixes do not appear, check that Bambu Studio is {MIXOUT.BAMBU_MIN} or later and "
                                  "that the file", "was opened on its own as a project, or use the Layer bands method."]
                        more = (["Mixed colours (filament number in Bambu Studio, then the mix):", ""]
                                + [f"  {m['state']}  {m['words']}, prints as {m['hex']}" for m in mixes] + [""])
                elif method == "dither":
                    try:
                        out_mesh, face_state, _ = DITHER.dither(mesh_mm, face_recipe, patterns, layer, first, segment)
                    except DITHER.DitherError as why:
                        _fail(str(why))
                    # Every filament of a mix in every layer it reaches, as with sublayers.
                    stats = TOOLS.stats(present, parts, tools["change"], used, first,
                                        patterns=[[sorted({int(i) for i, _ in x})] for x in parts],
                                        first=[x[0] for x in ink_patterns], backing=behind)
                    mixes = []
                    meta["segment_mm"] = segment
                    # No "cannot mix" notes: patches mix flat tops, and every layer holds every filament.
                    steps = MIXOUT.full_steps("dither", layer, first, chosen, filament_list, 0)
                    write = lambda: MIXOUT.write(out_mesh, face_state, filament_list, p, meta)    # noqa: E731
                    intro, ending, more = ("Before you slice, in Bambu Studio, Orca Slicer or Creality Print:",
                                           None, [])
                else:
                    try:
                        out_mesh, face_state = BANDS.band(mesh_mm, face_recipe, patterns, layer, first, 1.0)
                    except BANDS.BandsError as why:
                        _fail(str(why))
                    stats = cycle_stats
                    mixes = []
                    notes += MIXOUT.cannot_mix_notes(mesh_mm, face_recipe, patterns, [r["label"] for r in recipes],
                                                     layers, layer, first)
                    steps = MIXOUT.full_steps("bands", layer, first, chosen, filament_list, 0)
                    write = lambda: MIXOUT.write(out_mesh, face_state, filament_list, p, meta)    # noqa: E731
                    intro, ending, more = ("Before you slice, in Bambu Studio, Orca Slicer or Creality Print:",
                                           None, [])
                in_use = sorted({int(t) for pattern in patterns for t in pattern})
                try:
                    write()
                except OSError as why:
                    _fail(_cannot_write(p, why))
                readme = _side_readme(p, lambda: MIXOUT.write_readme(
                    p, f"{os.path.basename(p)}: how to print it", steps, filament_list, chosen, list(notes),
                    more + ["Colours and their mixes:", ""]
                    + [f"  {r['asked']} -> {r['words']}, prints as {r['hex']} (colour difference {r['delta_e']:g})"
                       for r in listed]
                    + ["", f"Tools used: {', '.join(f'T{t}' for t in in_use)}. About {stats['changes']:,} tool "
                       f"changes over {MIXOUT.layers_words(layers, layer, first)}."]
                    + ([f"The colours are predicted with your calibration of {plan['calibration']['fitted']}."]
                       if plan["fitted"] is not None else []),
                    intro=intro, ending=ending), notes)

            mixed_colours = sum(1 for x, a in zip(parts, area) if len(x) > 1 and a > 0)
            said = {"mixed": "mixed filaments", "prusa": "PrusaSlicer mixed extruders", "bands": "layer bands",
                    "dither": "dithered patches"}[method]
            self.log(f"Full-colour 3MF saved ({said}): "
                     f"{len(palette)} colours, {mixed_colours} of them mixed, {written or len(out_mesh.faces):,} faces", "ok")
            for step_number, step in enumerate(steps, start=1):
                self.log(f"In the slicer, {step_number}: {step}", "info")
            for note in notes:
                self.log(note, "warn")
            self.history.append({"operation": "export_full_colour_3mf", "path": p, "method": method,
                                 "time": time.strftime("%H:%M:%S")})
            self._remember_save(p, "3mf")
            return {"success": True, "state_id": st.id, "path": p, "readme": readme, "method": method,
                    "filaments": filament_list, "mixes": mixes, "colours": listed, "backing": chosen,
                    "layer_mm": layer, "first_layer_mm": first, "layers": layers, "skins": skins,
                    "segment_mm": segment if method == "dither" else None,
                    "faces_before": int(len(st.mesh.faces)), "faces_after": int(written or len(out_mesh.faces)),
                    "mixed_colours": mixed_colours, "stats": stats, "stats_cycle": cycle_stats,
                    "slicer_steps": steps, "notes": notes, "printer": _printer_name(machine),
                    "calibrated": plan["fitted"] is not None, "replanned": plan["replanned"]}

    # ------------------------------------------------------------------ mixed export (CMYK, T1 + T4 + T6)
    def _mix_tools(self, printer_id) -> tuple:
        """(machine, tools) for an export: the named printer's, or with none the generic five."""
        from engine.cmyk import export as MIXOUT
        from engine.cmyk import tools as TOOLS

        named = str(printer_id or "").strip()
        machine = self._tools_machine(named) if named else None
        tools = TOOLS.answer(machine)["tools"]
        try:
            MIXOUT.check_tools(tools)
        except MIXOUT.ExportError as why:
            _fail(str(why))
        return machine, tools

    def _mix_settings(self, printer_id, layer_mm, first_layer_mm) -> tuple:
        """(layer, first layer, machine, tools) for an export or a card, refused in words.
        Part of _mixed_plan and _card_plan, which the window asks before the save dialog."""
        from engine.cmyk import export as MIXOUT

        try:
            layer, first = MIXOUT.heights(layer_mm, first_layer_mm)
        except MIXOUT.ExportError as why:
            _fail(str(why))
        machine, tools = self._mix_tools(printer_id)
        return layer, first, machine, tools

    def _mixed_plan(self, st, printer_id, layer_mm, first_layer_mm, backing) -> dict:
        """
        Everything a mixed export decides before it writes: the settings, the recipes
        and the backing, each refused in words. Cheap (no geometry), so the window asks
        it before the save dialog opens and a refusal ("No tool holds white") comes
        before a file is picked, not after.
        """
        from engine.cmyk import calibrate as CAL
        from engine.cmyk import export as MIXOUT
        from engine.cmyk import plan as MIX
        from engine.cmyk import tools as TOOLS

        if st.paint.get("mode") == "full":
            # A full-colour paint has its own mixes (what the window shows); planning them
            # again here would write other ones.
            _fail("This model is in full colour, so it is saved with Full colour's own Save, which "
                  "keeps the mixes you see. Use export_full_colour (Layer bands or Mixed filaments) instead.")
        layer, first, machine, tools = self._mix_settings(printer_id, layer_mm, first_layer_mm)
        fitted, calibration = CAL.applying(TOOLS._key(machine), [i["hex"] for i in TOOLS.colour_inks(tools)])
        palette = st.paint["palette"]
        slots = st.paint["slots"].astype(np.int64)
        if len(slots) != len(st.mesh.faces):
            _fail("The colours no longer match the model's faces. Reduce the colours again, then export.")
        area = np.bincount(np.clip(slots, 0, len(palette)), weights=np.asarray(st.mesh.area_faces),
                           minlength=len(palette) + 1)[1:]
        try:
            found = MIX.plan([e["hex"] for e in palette], TOOLS.colour_inks(tools),
                             shares=[float(a) for a in area / max(float(area.sum()), 1e-12)], model=fitted)
        except ValueError as why:
            _fail(f"{str(why).rstrip('.')}. Check What each tool holds under Full colour, then try again.")
        parts = [c["parts"] for c in found["colours"]]
        try:
            chosen, notes = MIXOUT.choose_backing(backing, tools, [(c["hex"], a) for c, a in
                                                                   zip(found["colours"], area)])
        except MIXOUT.ExportError as why:
            _fail(str(why))
        return {"layer": layer, "first": first, "machine": machine, "tools": tools, "palette": palette,
                "slots": slots, "area": area, "found": found, "parts": parts,
                "patterns": MIXOUT.patterns(parts, tools), "chosen": chosen, "notes": notes,
                "fitted": fitted, "calibration": calibration}

    def _card_plan(self, printer_id, layer_mm, first_layer_mm, backing) -> dict:
        """What a calibration card decides before it is built: the settings, the
        recipes, the backing and whether the card fits the plate, each refused in
        words. The window asks it before the save dialog opens, like _mixed_plan."""
        from engine.cmyk import calibrate as CAL
        from engine.cmyk import card as CARD
        from engine.cmyk import export as MIXOUT
        from engine.cmyk import tools as TOOLS

        layer, first, machine, tools = self._mix_settings(printer_id, layer_mm, first_layer_mm)
        try:
            chosen, notes = MIXOUT.choose_backing(backing, tools, for_card=True)
        except MIXOUT.ExportError as why:
            _fail(str(why))
        inks = TOOLS.colour_inks(tools)
        # A card made while a calibration applies predicts with it, so measuring it
        # again shows how far the calibration itself is off.
        fitted, calibration = CAL.applying(TOOLS._key(machine), [i["hex"] for i in inks])
        recipes = CARD.recipes(inks, model=fitted)
        rows, cols = CARD.layout(len(recipes))
        card_mm = CARD.size(rows, cols)
        build = (machine or {}).get("build_mm")
        if machine and not CARD.fits(card_mm, build):
            _fail(f"The card is {card_mm[0]:g} x {card_mm[1]:g} mm, larger than the plate of the "
                  f"{_printer_name(machine)} ({float(build[0]):g} x {float(build[1]):g} mm). Mark fewer tools "
                  "as Colour under What each tool holds, then make the card again.")
        return {"layer": layer, "first": first, "machine": machine, "tools": tools, "inks": inks,
                "numbers": MIXOUT.colour_tools(tools), "chosen": chosen, "notes": notes,
                "recipes": recipes, "rows": rows, "cols": cols, "card_mm": card_mm,
                "fitted": fitted, "calibration": calibration}

    def export_mixed(self, path: str, printer_id: str = "", layer_mm: float = 0.0, first_layer_mm: float = 0.0,
                     backing: str = "auto", scale_unit: str = "mm") -> dict:
        """
        Write the painted model as a 3MF whose mixed colours print by layer alternation:
        each mixed colour's triangles are cut at the layer boundaries and every band is
        painted with the tool its recipe names for that layer, the same recipes and
        layers mix_preview shows. Filament k in the file is tool k of the printer.

        `layer_mm` 0 is 0.12 mm and `first_layer_mm` 0 is 0.2 mm; the slicer must use
        exactly these. `backing` (auto, white, black, none) is the filament inside the
        walls, set in the slicer as the object's filament. A `-how-to-print.txt` beside
        the file lists the slicer steps, which the result also carries
        (`slicer_steps`). Changes nothing in the model.
        """
        from engine import filament_changes as FCH
        from engine.cmyk import bands as BANDS
        from engine.cmyk import export as MIXOUT
        from engine.cmyk import tools as TOOLS
        from engine.mesh_exporter import prepare_for_export

        with self.lock:
            st = self._painted()
            unit = V.choice(scale_unit, "scale_unit", ("mm", "cm", "in"), "mm")
            plan = self._mixed_plan(st, printer_id, layer_mm, first_layer_mm, backing)
            p = V.output_path(path, ".3mf")
            layer, first, machine, tools = plan["layer"], plan["first"], plan["machine"], plan["tools"]
            palette, slots, area, found = plan["palette"], plan["slots"], plan["area"], plan["found"]
            parts, patterns, chosen, notes = plan["parts"], plan["patterns"], plan["chosen"], plan["notes"]
            filament_list = MIXOUT.filaments(tools)

            with self._job("export", f"Cutting the mixed colours into {layer:g} mm layers",
                           faces=len(st.mesh.faces)):
                mesh_mm = prepare_for_export(st.mesh, unit, True)
                try:
                    out_mesh, face_tool = BANDS.band(mesh_mm, np.clip(slots - 1, 0, len(palette) - 1), patterns,
                                                     layer, first, 1.0)
                    layers = BANDS.layers_of(mesh_mm, layer, first)["count"]
                except BANDS.BandsError as why:
                    _fail(str(why))
                # The cost of the same layers, counted the way the preview counts them.
                present, used, _ = FCH.colours_per_layer(st.mesh, slots, layer, mm_per_unit=UNITS.UNITS[unit][1],
                                                         first_mm=first)
                stats = TOOLS.stats(present, parts, tools["change"], used, first,
                                    backing=TOOLS.backing_layers(present, MIXOUT.colour_tools(tools),
                                                                 single=(chosen or {}).get("tool")))
                recipes = [{"slot": number, "asked": c["asked"], "label": c["label"], "parts": c["parts"],
                            "hex": c["hex"], "delta_e": c["delta_e"], "tools": pattern}
                           for number, (c, pattern) in enumerate(zip(found["colours"], patterns), start=1)]
                mixed = {"layer_mm": layer, "first_layer_mm": first,
                         "backing_tool": chosen["tool"] if chosen else None, "recipes": recipes}
                notes = notes + MIXOUT.cannot_mix_notes(mesh_mm, np.clip(slots - 1, 0, len(palette) - 1), patterns,
                                                        [c["label"] for c in found["colours"]], layers, layer, first)
                steps = MIXOUT.slicer_steps(layer, first, chosen, filament_list)
                in_use = sorted({int(t) for pattern in patterns for t in pattern})
                try:
                    MIXOUT.write(out_mesh, face_tool, filament_list, p, mixed)
                except OSError as why:
                    _fail(_cannot_write(p, why))
                readme = _side_readme(p, lambda: MIXOUT.write_readme(
                    p, f"{os.path.basename(p)}: how to print it", steps, filament_list, chosen, list(notes),
                    ["Colours and their recipes (filament per layer, from the bed up):", ""]
                    + [f"  {r['asked']} -> {r['label']}, prints as {r['hex']} (colour difference {r['delta_e']:g})"
                       for r in recipes]
                    + ["", f"Tools used: {', '.join(f'T{t}' for t in in_use)}. {stats['changes']:,} tool "
                       f"changes over {MIXOUT.layers_words(layers, layer, first)}."]
                    + ([f"The colours are predicted with your calibration of {plan['calibration']['fitted']}."]
                       if plan["fitted"] is not None else [])), notes)

            mixed_colours = sum(1 for parts_, a in zip(parts, area) if len(parts_) > 1 and a > 0)
            self.log(f"Mixed 3MF saved: {len(out_mesh.faces):,} faces ({len(st.mesh.faces):,} before), "
                     f"{mixed_colours} colour{'s' if mixed_colours != 1 else ''} mixed over {layers:,} layers "
                     f"of {layer:g} mm", "ok")
            for step_number, step in enumerate(steps, start=1):
                self.log(f"In the slicer, {step_number}: {step}", "info")
            for note in notes:
                self.log(note, "warn")
            self.history.append({"operation": "export_mixed_3mf", "path": p, "time": time.strftime("%H:%M:%S")})
            self._remember_save(p, "3mf")
            return {"success": True, "state_id": st.id, "path": p, "readme": readme, "filaments": filament_list,
                    "backing": chosen, "layer_mm": layer, "first_layer_mm": first, "layers": layers,
                    "faces_before": int(len(st.mesh.faces)), "faces_after": int(len(out_mesh.faces)),
                    "mixed_colours": mixed_colours, "stats": stats, "slicer_steps": steps, "notes": notes,
                    "printer": _printer_name(machine), "calibrated": plan["fitted"] is not None}

    def mixing_card(self, path: str, printer_id: str = "", layer_mm: float = 0.0, first_layer_mm: float = 0.0,
                    backing: str = "auto") -> dict:
        """
        Write a calibration card: one 10 mm tile per recipe the printer's colour tools
        can mix, printed with the same layer bands as a mixed export, with a legend
        (HTML, to fill in the measured colours) and the predicted colours as JSON.
        Needs no model and changes nothing.
        """
        from engine.cmyk import bands as BANDS
        from engine.cmyk import card as CARD
        from engine.cmyk import export as MIXOUT

        plan = self._card_plan(printer_id, layer_mm, first_layer_mm, backing)
        p = V.output_path(path, ".3mf")
        layer, first, machine, tools = plan["layer"], plan["first"], plan["machine"], plan["tools"]
        inks, numbers, chosen, notes = plan["inks"], plan["numbers"], plan["chosen"], plan["notes"]
        recipes, rows, cols, card_mm = plan["recipes"], plan["rows"], plan["cols"], plan["card_mm"]

        with self._job("export", f"Making a calibration card of {len(recipes)} colours", faces=0):
            try:
                mesh, part = CARD.geometry(len(recipes))
            except CARD.CardError as why:
                _fail(str(why))
            # The plate is the backing; with none, the lightest colour tool, so the
            # tiles stand on something neutral. The marker is whichever ink stands out
            # most against the plate.
            lightness = [float(_lightness(i["hex"])) for i in inks]
            plate_ink = (numbers.index(chosen["tool"]) if chosen else int(np.argmax(lightness)))
            marker_ink = int(np.argmin(lightness)) if lightness[plate_ink] >= 50 else int(np.argmax(lightness))
            patterns = MIXOUT.patterns([r["parts"] for r in recipes], tools)
            patterns += [[numbers[plate_ink]], [numbers[marker_ink]]]
            face_recipe = np.where(part >= 0, part, np.where(part == -1, len(recipes), len(recipes) + 1))
            try:
                out_mesh, face_tool = BANDS.band(mesh, face_recipe, patterns, layer, first, 1.0)
            except BANDS.BandsError as why:
                _fail(str(why))
            tiles = [{"pos": CARD.position(index, cols), "parts": r["parts"], "label": r["label"],
                      "predicted_hex": r["hex"], "predicted_lab": r["lab"], "tools": pattern}
                     for index, (r, pattern) in enumerate(zip(recipes, patterns))]
            filament_list = MIXOUT.filaments(tools)
            ink_list = [{"tool": number, **ink} for number, ink in zip(numbers, inks)]
            fitted = plan["fitted"]
            extra = {"printer_id": machine["id"] if machine else "", "printer": _printer_name(machine),
                     "calibrated": fitted is not None}
            if fitted is not None:
                extra["params"] = fitted.params.to_dict()
                for ink, printed in zip(ink_list, fitted.printed):
                    ink["printed_hex"] = printed
            mixed = {"layer_mm": layer, "first_layer_mm": first, "backing_tool": chosen["tool"] if chosen else None,
                     "recipes": [{"pos": t["pos"], "label": t["label"], "parts": t["parts"],
                                  "hex": t["predicted_hex"], "tools": t["tools"]} for t in tiles],
                     "card": True}
            title = f"Meshwright mixing card: {_printer_name(machine) or 'no printer chosen'}"
            steps = MIXOUT.slicer_steps(layer, first, chosen, filament_list)
            try:
                MIXOUT.write(out_mesh, face_tool, filament_list, p, mixed)
                legend, data = CARD.write_side_files(p, title, tiles, rows, cols, layer, first, chosen, ink_list,
                                                     extra)
                readme = MIXOUT.write_readme(
                    p, f"{os.path.basename(p)}: how to print it", steps, filament_list, chosen, notes,
                    [f"{len(tiles)} tiles in {rows} rows (A, B, ...) of {cols}. Row A is the back row, beside the "
                     "small marker cube.", "Measure each tile on a side wall, not on its top: the top is one "
                     "layer and shows one filament of the recipe.",
                     f"The legend to fill in: {os.path.basename(legend)}"])
            except OSError as why:
                _fail(_cannot_write(p, why))
        self.log(f"Calibration card saved: {len(tiles)} colours in {rows} rows of {cols}, "
                 f"{card_mm[0]:g} x {card_mm[1]:g} mm, with its legend", "ok")
        for note in notes:
            self.log(note, "warn")
        self._remember_save(p, "3mf")
        return {"success": True, "path": p, "legend": legend, "data": data, "readme": readme,
                "tiles": len(tiles), "rows": rows, "cols": cols, "size_mm": card_mm,
                "tile_list": [{"pos": t["pos"], "label": t["label"], "predicted_hex": t["predicted_hex"]}
                              for t in tiles],
                "slicer_steps": steps, "filaments": filament_list, "backing": chosen, "notes": notes,
                "layer_mm": layer, "first_layer_mm": first, "faces": int(len(out_mesh.faces)),
                "printer": _printer_name(machine), "calibrated": fitted is not None}

    # ------------------------------------------------------------------ calibration (PRD M4)
    def _calibration_tools(self, printer_id) -> tuple:
        """(machine, key, colour inks now loaded) for a printer, as the export and the card
        see it: '' is no printer (the generic tools, or the person's own for it)."""
        from engine.cmyk import tools as TOOLS

        named = str(printer_id or "").strip()
        machine = self._tools_machine(named) if named else None
        return machine, TOOLS._key(machine), TOOLS.colour_inks(TOOLS.answer(machine)["tools"])

    @staticmethod
    def _card_matches(card: dict, machine, inks_now) -> tuple:
        """(matches, why): whether a card's filaments are the ones now loaded for this
        printer, and was printed for it. A card made before 2.4.13 names no printer; one
        made with no printer chosen names "", and either is judged by its filaments."""
        from engine.cmyk import calibrate as CAL

        def listed(inks):
            return ", ".join(CAL._ink_name(i) for i in inks) or "none"

        made_for = card.get("printer_id")
        if made_for and (machine is None or machine["id"] != made_for):
            chosen = f"the {_printer_name(machine)} is chosen" if machine else "no printer is chosen"
            return False, (f"This card was printed for the {card.get('printer') or made_for}, but {chosen}. Choose "
                           "that printer in Print check to calibrate it, or make and measure a card on this one.")
        if [i["hex"] for i in card["inks"]] != [i["hex"] for i in inks_now]:
            numbered = [dict(i, tool=n) for n, i in enumerate(inks_now, start=1)] if inks_now else []
            return False, (f"This card was made with other filaments ({listed(card['inks'])}) than the ones loaded now "
                           f"({listed(numbered)}). Load the card's filaments under What each tool holds, or make and "
                           "measure a new card.")
        return True, ""

    def read_mixing_card(self, path: str, printer_id: str = "") -> dict:
        """
        Read a calibration card's `-card.json` (written beside every card) to measure
        it: its tiles with their recipes and predicted colours, its filaments and
        layers. `matches` says whether the card's filaments are the ones now loaded for
        `printer_id` (the printer the panel shows; '' for none); only then can a
        calibration from it be kept, and `why` says what to do when not. Changes nothing.
        """
        from engine.cmyk import calibrate as CAL

        try:
            card = CAL.read_card(path)
        except CAL.CalibrationError as why:
            _fail(str(why))
        machine, _, inks_now = self._calibration_tools(printer_id)
        matches, why = self._card_matches(card, machine, inks_now)
        mixed = sum(1 for t in card["tiles"] if len(t["parts"]) > 1)
        self.log(f"Calibration card read: {len(card['tiles'])} tiles ({mixed} mixed) from "
                 f"{os.path.basename(card['path'])}", "ok")
        return {"success": True, "path": card["path"],
                "tiles": [{"pos": t["pos"], "label": t["label"], "predicted_hex": t["predicted_hex"],
                           "inks": len(t["parts"])} for t in card["tiles"]],
                "inks": card["inks"], "layer_mm": card["layer_mm"], "first_layer_mm": card["first_layer_mm"],
                "printer_id": card["printer_id"], "printer": card["printer"], "rows": card["rows"],
                "cols": card["cols"], "calibrated": card["calibrated"], "mixed": mixed, "min_mixed": CAL.MIN_MIXED,
                "matches": matches, "why": why}

    def fit_mixing_calibration(self, card_path: str, measured=None, printer_id: str = "",
                               save: bool = False) -> dict:
        """
        Fit the mixing model to a printed card's measured colours. `measured` is
        {position: colour} or text, one tile a line ("A1 #aabbcc", "A1 lab 52 -30 10",
        "A1 rgb 12 200 34"). Each filament's own tile sets the colour it really prints
        as; the measured mixes fit the model. `before` is how far the card's own
        predictions were off, `after` the fitted model on the same tiles, and `check`
        the fitted model on tiles left out of the fit (the honest figure). `better`
        says whether `check` beats the card. With `save` the fit is kept for
        `printer_id` and used from then on, but only when it is better and the card's
        filaments are the ones now loaded; refused in words otherwise.
        """
        from engine.cmyk import calibrate as CAL

        save = V.boolean(save, False)
        try:
            card = CAL.read_card(card_path)
            measured_lab = CAL.parse_measured(measured, [t["pos"] for t in card["tiles"]], lab=True)
            machine, key, inks_now = self._calibration_tools(printer_id)
            result = CAL.fit(card, measured_lab)
        except CAL.CalibrationError as why:
            _fail(str(why))
        matches, why = self._card_matches(card, machine, inks_now)
        saved = False
        if save:
            if not result["better"]:
                _fail("This calibration is not kept: on tiles it was not fitted to, it is no closer than the card's "
                      "own predictions. Check the measurements against the legend, then fit again.")
            if not matches:
                _fail(why)
            CAL.keep(key, card, result)
            saved = True
            self.log(f"Calibration kept for {_printer_name(machine) or 'mixing with no printer chosen'}: predictions "
                     f"now DE {result['after']['median']:g} off on the card (were {result['before']['median']:g}), "
                     f"DE {result['check']['median']:g} on tiles left out of the fit", "ok")
        else:
            self.log(f"Calibration fitted to {result['tiles']} tiles: DE {result['before']['median']:g} before, "
                     f"{result['after']['median']:g} after, {result['check']['median']:g} on tiles left out",
                     "ok" if result["better"] else "warn")
        _, status = CAL.applying(key, [i["hex"] for i in inks_now])
        return {"success": True, "before": result["before"], "after": result["after"], "check": result["check"],
                "before_mixed": result["before_mixed"], "better": result["better"], "per_tile": result["per_tile"],
                "inks": result["inks"], "params": result["params"], "notes": result["notes"], "saved": saved,
                "matches": matches, "why": why, "tiles": result["tiles"], "mixed": result["mixed"],
                "calibration": status}

    def mixing_calibration(self, printer_id: str = "") -> dict:
        """Whether a calibration is kept for `printer_id` ('' for none) and whether it
        applies to the filaments loaded now, with its figures. Changes nothing."""
        from engine.cmyk import calibrate as CAL

        _, key, inks_now = self._calibration_tools(printer_id)
        return {"success": True, "calibration": CAL.applying(key, [i["hex"] for i in inks_now])[1]}

    def forget_mixing_calibration(self, printer_id: str = "") -> dict:
        """Stop using the calibration kept for `printer_id`: predictions go back to the
        published mixing model."""
        from engine.cmyk import calibrate as CAL

        machine, key, inks_now = self._calibration_tools(printer_id)
        had = CAL.entry(key) is not None
        CAL.forget(key)
        if had:
            self.log(f"Calibration for {_printer_name(machine) or 'mixing with no printer chosen'} forgotten: "
                     "predictions use the published mixing model again", "ok")
        return {"success": True, "forgotten": had, "calibration": CAL.applying(key, [i["hex"] for i in inks_now])[1]}

    # ------------------------------------------------------------------ a full-colour 3MF opened again
    @staticmethod
    def _saved_inks(saved) -> list | None:
        """
        The colour filaments a saved full-colour 3MF was mixed from, in mixing order:
        [{hex, name, code, tool}]. Files from before 2.25.1 do not list them, so they
        are read from the mixes: each mix names its inks (by place) and its tools.
        """
        from engine.cmyk import plan as MIX

        mixed, filaments = saved["mixed"], saved["filaments"]
        listed = mixed.get("inks")
        if isinstance(listed, list) and len(listed) >= MIX.MIN_INKS:
            return [{"hex": str(i["hex"]), "name": str(i.get("name") or ""), "code": str(i.get("code") or ""),
                     "tool": int(i["tool"])} for i in listed]
        from engine.cmyk import export as MIXOUT

        by_slot = {int(f["slot"]): f for f in filaments if isinstance(f, dict) and "slot" in f}
        count = int(mixed.get("tools") or 0)
        # Every tool not named Support, Spare or Not used held a colour, in mixing order...
        others = set(MIXOUT.ROLE_NAMES.values())
        colour = [t for t in range(1, count + 1) if t in by_slot and str(by_slot[t].get("name")) not in others]
        # ...as every mix confirms: its inks, by place, are its tools in the same order.
        for r in mixed["recipes"]:
            places = sorted({int(i) for i, _ in r.get("parts") or []})
            tools = sorted({int(t) for t in r.get("tools") or []})
            if len(places) != len(tools) or any(not 0 <= i < len(colour) or colour[i] != t
                                                for i, t in zip(places, tools)):
                return None
        letters = {d["name"].lower(): d["code"] for d in MIX.DEFAULT_INKS}
        inks = [{"hex": str(by_slot[t].get("hex")), "name": str(by_slot[t].get("name") or ""),
                 "code": letters.get(str(by_slot[t].get("name") or "").lower(), ""), "tool": t} for t in colour]
        return inks if len(inks) >= MIX.MIN_INKS else None

    def _reopened_full_colour(self, st, path) -> dict | None:
        """
        Meshwright's own full-colour 3MF opened again: the paint it was saved from, put
        back on `st` (the state just loaded), so Export and Open in slicer write the mixes
        again instead of a model in one filament. Each triangle is in the colour of its
        mix; the mixes are planned again from the colours they were asked for. None,
        and nothing changed, for any other file.
        """
        from engine import threemf
        from engine.cmyk import calibrate as CAL
        from engine.cmyk import fullcolour as FULL
        from engine.cmyk import plan as MIX
        from engine.cmyk import tools as TOOLS

        if st.rgb is None or not str(path).lower().endswith(".3mf"):
            return None
        saved = threemf.full_colour_saved(path)
        if saved is None:
            return None
        inks = self._saved_inks(saved)
        recipes = [r for r in saved["mixed"]["recipes"] if isinstance(r, dict) and r.get("asked")]
        if not inks or not recipes or len(recipes) > FULL.FULL_MAX:
            self.log("This 3MF was saved by Meshwright in full colour, but its mixes could not be read back, so it "
                     "opens with its colours shown. Make full colour again to print them mixed.", "warn")
            return None
        filament = {int(f["slot"]): str(f.get("hex", "")).upper() for f in saved["filaments"]
                    if isinstance(f, dict) and "slot" in f}
        # The colour each mix shows in the file: its filament's (a mix past the inks, or one ink alone).
        shown = np.array([FC.hex_to_rgb(filament.get(int(r.get("state", 0)), r.get("hex", "#808080")))
                          for r in recipes], dtype=np.float64)
        # One number per colour: a 1-D unique takes a second on 5 M faces, rows of floats many.
        rgb = np.asarray(st.rgb, dtype=np.uint32)
        packed, back = np.unique((rgb[:, 0] << 16) | (rgb[:, 1] << 8) | rgb[:, 2], return_inverse=True)
        colours = np.stack([(packed >> 16) & 255, (packed >> 8) & 255, packed & 255], axis=1).astype(np.float64)
        nearest = np.argmin(((colours[:, None, :] - shown[None, :, :]) ** 2).sum(axis=2), axis=1)
        slots = (nearest[np.asarray(back).ravel()] + 1).astype(np.uint8)
        area = np.asarray(st.mesh.area_faces, dtype=np.float64)
        share = np.bincount(slots, weights=area, minlength=len(recipes) + 1)[1:] / (float(area.sum()) or 1.0)

        key = str(saved["mixed"].get("printer_id") or "")
        try:
            machine = TOOLS.machine(key) if key else None
        except TOOLS.ToolsError:
            machine, key = None, ""
        given = MIX._inks(inks)
        fitted, calibration = CAL.applying(TOOLS._key(machine), [i["hex"] for i in given])
        asked = [_norm_hex(r["asked"]) for r in recipes]
        found, made = FULL.recipes_for(asked, [dict(i) for i in given], shares=list(share), model=fitted)
        palette = [FULL.entry(number, {"hex": h, "recipe": r}) for number, (h, r) in enumerate(zip(asked, made), 1)]
        ink_list = [dict(i, tool=t["tool"]) for i, t in zip(found["inks"], inks)]
        swatch, table = FC.swatches(st.rgb, area)
        paint = {"slots": slots, "palette": palette, "notes": [], "mode": "full", "ratios": "fine",
                 "requested": len(palette), "min_detail_mm": 0.0, "repainted": 0, "filaments": [],
                 "source": "model", "swatch": swatch, "auto": slots, "swatches": table, "inks": ink_list,
                 "printer_id": machine["id"] if machine else "", "inks_given": machine is None,
                 "calibration": self._stamp(fitted, calibration), "clusters": len(palette), "radius_de": None,
                 "auto_de": FULL.AUTO_DE, "reached": None}
        st.paint = self._measured(st, paint)
        self.log(f"Full colour from the file: {len(palette)} colours mixed from "
                 f"{', '.join(i['name'] for i in ink_list)}, ready for Export full colour or Open in slicer.", "ok")
        return st.paint

    # ------------------------------------------------------------------ choosing by hand
    def _measured(self, st, paint, palette=None) -> dict:
        """`paint` with its palette shares and swatch table brought up to date."""
        area = np.asarray(st.mesh.area_faces, dtype=np.float64)
        paint = dict(paint, palette=FC.measure(paint["slots"], area, palette or paint["palette"]))
        if "swatches" in paint:
            paint["swatches"] = self._swatch_table(paint, area)
        return paint

    def _hsv(self, st):
        """
        Hue, saturation and brightness of every face's own colour, kept while the mesh
        and the picture stay the same (Generate PBR and reloading the texture folder
        replace the picture without a new step).
        """
        kept = getattr(self, "_hsv_cache", None)
        albedo = self.materials.albedo
        if (kept is not None and kept[0] is st.mesh and kept[1] is st.uv and kept[2] is st.rgb
                and len(kept) > 4 and kept[4] is albedo):
            return kept[3]
        face_rgb = self._face_colours(st)
        if face_rgb is None or len(face_rgb) != len(st.mesh.faces):
            _fail("The model's own colours could not be read, so a colour range cannot be used. "
                  "Use the brush without a colour limit instead.")
        hsv = FC.face_hsv(face_rgb)
        self._hsv_cache = (st.mesh, st.uv, st.rgb, hsv, albedo)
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

        def whole(value, low, high):
            return (isinstance(value, (int, float)) and not isinstance(value, bool)
                    and float(value).is_integer() and low <= value <= high)

        def span(name, low, high):
            value = only.get(name)
            if value is None:
                return None
            try:
                if isinstance(value, (str, bytes, dict)) or len(value) != 2:
                    raise TypeError
                a, b = float(value[0]), float(value[1])
            except (TypeError, ValueError, IndexError, KeyError):
                _fail(f"The {name} range needs a start and an end.")
            if not (math.isfinite(a) and math.isfinite(b)):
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
            swatches = only["swatches"]
            if not isinstance(swatches, (list, tuple)) or not all(whole(n, 1, 255) for n in swatches):
                _fail("Give the swatches as a list of numbers from the colour list.")
            wanted = np.zeros(256, dtype=bool)
            for number in swatches[:256]:
                wanted[int(number)] = True
            keep &= wanted[paint["swatch"]]
        if only.get("filament") is not None:
            if not whole(only["filament"], 1, len(paint["palette"])):
                _fail(f"Choose a filament from 1 to {len(paint['palette'])}.")
            keep &= paint["slots"] == int(only["filament"])
        return keep

    @staticmethod
    def _hand(st):
        """Which faces a person painted, as a mask, or None when there are none."""
        paint = st.paint
        if paint is None or "hand" not in paint or len(paint["hand"]) != len(st.mesh.faces):
            return None
        hand = paint["hand"].astype(bool) & (paint["slots"] >= 1) & (paint["slots"] <= len(paint["palette"]))
        return hand if hand.any() else None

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
        hand = (st.paint["hand"].copy() if "hand" in st.paint
                else np.zeros(len(slots), dtype=np.uint8))
        hand[mask] = 0 if slot == 0 else 1
        new = self._push_paint(st, self._measured(st, dict(st.paint, slots=slots, hand=hand)), operation,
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
                if not mask.any():
                    # The colour may well be on the model, just not under this stroke.
                    filament = only.get("filament") if isinstance(only, dict) else None
                    what = (f"any {st.paint['palette'][int(filament) - 1]['name']} (filament {int(filament)})"
                            if filament is not None else f"anything matching {self._describe(only)}")
                    reason = f"The stroke did not pass over {what}, so nothing changed."
                    self.log(reason, "warn")
                    return {"success": True, "unchanged": True, "reason": reason, "state_id": st.id,
                            "colours": self._colour_summary(st)}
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

    def _too_small(self, st, limit: float):
        """
        What to say when the model is too small for its walls to mean anything, or None.

        A file does not say what its numbers mean. One modelled in metres arrives a
        fraction of a millimetre tall, and every wall on it measures as thin — not
        because the walls are wrong but because the size is. Thickening would swell
        it into a blob. The honest answer is the size, and the fix is to set it.
        """
        size = float(np.asarray(st.mesh.extents, dtype=np.float64).max())
        if size <= 0 or size >= TOO_SMALL_WALLS * min(limit, 1.0):
            return None
        # The unit the numbers were most likely written in: the one that makes this a
        # size people actually print. The same guess Fix scale offers (engine/units.py).
        guesses = [(UNITS.UNITS[g["key"]][0], g["largest_mm"]) for g in UNITS.suggestions(size)
                   if g["key"] in UNITS.UNITS]
        likely = (f" If it was made in {guesses[0][0]}, it is {guesses[0][1]:g} mm." if guesses else "")
        return {
            "size_mm": round(size, 4),
            "suggested_mm": guesses[0][1] if guesses else None,
            "suggested_unit": guesses[0][0] if guesses else None,
            "suggested_fix": UNITS.suggestions(size)[0]["key"] if guesses else None,
            "reason": (f"This model measures only {size:.3g} mm across, so every wall on it is thinner than "
                       f"{limit:g} mm. The walls are not the problem — the size is: the file was probably "
                       f"made in other units.{likely} Set its real size, then check the walls again."),
        }

    def wall_check(self, min_wall_mm: float = 0.0, nozzle_mm: float = 0.0) -> dict:
        """
        Measure wall thickness against what the nozzle can print. Changes nothing.

        `min_wall_mm` of 0 means two nozzle widths; `nozzle_mm` of 0 means 0.4.
        """
        from engine import wall_thickness as W

        with self.lock:
            st = self._require()
            limit = self._wall_limit(min_wall_mm, nozzle_mm)
            small = self._too_small(st, limit)
            if small:
                self.log(small["reason"], "warn")
                return {"success": True, "state_id": st.id,
                        "walls": {"available": False, "min_wall_mm": limit, "reason": small["reason"],
                                  "too_small": small}}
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
            small = self._too_small(st, limit)
            if small:
                _fail(small["reason"])
            with self._job("walls", f"Thickening walls to {limit:g} mm", faces=len(st.mesh.faces),
                           eta=estimate_seconds("thicken", len(st.mesh.faces))):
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
