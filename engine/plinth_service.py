"""
MeshService's plinth (roadmap 2.6.1): the model stood on a base, with a name on it
if you like (engine/plinth.py builds it).
"""
from __future__ import annotations

import numpy as np
import trimesh

from engine import validation as V


class PlinthMixin:
    """add_plinth."""

    def add_plinth(self, shape: str = "round", margin_mm=None, height_mm=None, sink_mm=None, text: str = "",
                   text_mm=None, style: str = "raised", plinth_slot: int = 0, text_slot: int = 0,
                   scale_unit: str = "mm", replace: bool = False, printer_id: str = "", name_on: str = "top") -> dict:
        """
        Stand the model on a plinth: "round", "rectangle" or "outline" (its own outline
        from above), `margin_mm` beyond it all round (default 5), `height_mm` tall
        (default 5). The model sinks `sink_mm` into it (default 0.5; deeper reaches a foot
        that stands a little higher), cut flat where it touched, so the two are one solid. `text` (up to 24 characters) is set on the top in front of the
        model, `text_mm` tall (default 6), "raised" or "engraved". With filaments chosen
        (Colour printing), `plinth_slot` and `text_slot` (1-based; 0: the colour of the
        model's foot, and the plinth's) print them in a filament of their own. `replace`:
        when the step before is a plinth, the new one is built in its place (the old one
        stays if the new one cannot be made). A plinth further back is not stacked on:
        that is refused. Parts that stand side by side share one plinth; parts at other
        heights (cut apart, or laid out on plates) are refused. One Undo takes it back;
        `plinth.warning` says when it barely stands on the plinth. `printer_id` (default:
        the one chosen in Print check) sets the smallest letters and their relief.
        `name_on` "side" sets the name on the plinth's front side (the side facing -Y)
        instead of its top, raised or engraved the same depth; the plinth does not grow
        for it, so a name too long for the front, or letters too tall for the side
        below the chamfer, are refused with what to change.
        """
        from engine import labels as LB
        from engine import plinth as PL
        from engine import printers as P
        from engine.service import ServiceError

        with self.lock:
            st = self._require()
            shape = V.choice(shape, "shape", PL.SHAPES, "round")
            style = V.choice(style, "style", PL.STYLES, "raised")
            name_on = V.choice(name_on, "name_on", PL.PLACES, "top")
            margin = float(V.number(margin_mm, "margin_mm", 1.0, 50.0, PL.MARGIN_MM))
            height = float(V.number(height_mm, "height_mm", 1.0, 50.0, PL.HEIGHT_MM))
            sink = float(V.number(sink_mm, "sink_mm", 0.0, 20.0, 0.0)) or PL.SINK_MM
            sink = max(sink, 0.2)
            mm = self._unit_mm(scale_unit)
            asked = str(printer_id or "")[:120]
            profile = P.profile(printer_id=asked or getattr(self, "_panel_printer", "") or "")
            if asked and not profile.get("id"):
                raise ServiceError("That printer is not in Meshwright's list. Choose it in Print check, or leave "
                                   "the printer empty to use the one chosen there.")
            tech = profile["technology"]
            text = " ".join(str(text or "").split())
            if text:
                from engine import text_mesh as TM

                try:
                    text = TM.clean(text, PL.MAX_TEXT)
                except TM.TextError as why:
                    raise ServiceError(PL.name_words(why))
            least = LB.MIN_HEIGHT_MM.get(tech, 5.0)
            letters = float(V.number(text_mm, "text_mm", 0.0, LB.MAX_HEIGHT_MM, 0.0)) or PL.TEXT_MM
            if text and letters < least:
                raise ServiceError(f"Choose letters at least {least:g} mm tall for the {profile['name']}: smaller "
                                   "ones do not print clearly.")
            relief = PL.RELIEF_MM.get(tech, 0.6)
            # On the top an engraving goes down into the plinth; on the side it goes in
            # sideways, where the plinth is as deep as the model's footprint and the margin.
            if text and name_on == "top" and style == "engraved" and relief >= height - 1.0:
                raise ServiceError(f"Engraved letters need a plinth at least {relief + 1.0:g} mm tall. Make it "
                                   "taller, or raise the letters instead.")
            slots = {}
            for name, value in (("plinth_slot", plinth_slot), ("text_slot", text_slot)):
                try:
                    k = int(value or 0)
                except (TypeError, ValueError):
                    k = -1
                if isinstance(value, bool) or k < 0 or (k and (st.paint is None or k > len(st.paint["palette"]))):
                    have = len(st.paint["palette"]) if st.paint is not None else 0
                    raise ServiceError(f"Choose a filament from 1 to {have}, or 0 for the model's own colour."
                                       if have else "The model has no filaments yet: choose them in Colour "
                                                    "printing first, or leave the plinth in the model's colour.")
                slots[name] = k
            replacing = bool(replace) and st.operation == "add_plinth" and len(self._states) > 1
            if not replacing:
                # Is the model on screen already on a plinth? Back through its steps to
                # where it was opened or put back as it was.
                for back, state in enumerate(reversed(self._states)):
                    if state.operation in ("load", "revert", "recover"):
                        break
                    if state.operation != "add_plinth":
                        continue
                    if back == 0 and len(self._states) > 1:
                        raise ServiceError("The model is already on a plinth. Change the settings and press Update "
                                           "plinth to swap it.")
                    if back == 0:
                        raise ServiceError("The model is already on a plinth, and the step before it is no longer "
                                           "kept, so it cannot be swapped. Open the file again to start over.")
                    raise ServiceError("The model already stands on a plinth, added a few steps back. To change it, "
                                       "Undo back to that step and press Update plinth.")
            if replacing:
                # Built on the step before the old plinth; the old one goes only once the new one is made.
                self._bring_back(self._states[-2])
                st = self._states[-2]
            parts, lows, _ = self._parts(st)
            if len(parts) > 1 and float(np.ptp(np.asarray(lows)[:, 2])) > sink / mm + 2.0 / mm:
                raise ServiceError("The model is in parts at different heights (cut apart, or laid out on plates): "
                                   "a plinth goes under parts that stand side by side. Keep only the part you want "
                                   "(Pieces), then add the plinth.")

            values = {}
            if st.rgb is not None and len(st.rgb) == len(st.mesh.faces):
                values["rgb"] = st.rgb
            layers = self._layers(st.paint)
            if layers is not None:
                values["paint"] = layers
            with self._job("add_plinth", "Adding the plinth", faces=len(st.mesh.faces)):
                try:
                    out = PL.build(st.mesh.vertices, st.mesh.faces, unit_mm=mm, shape=shape, margin_mm=margin,
                                   height_mm=height, sink_mm=sink, text=text, text_mm=letters, style=style, relief_mm=relief,
                                   corner_uv=st.uv, face_values=values or None, name_on=name_on,
                                   least_text_mm=least)
                except PL.PlinthError as why:
                    raise ServiceError(f"{why} Nothing was changed.")
                paint = None
                if "paint" in out["face_values"] and st.paint is not None:
                    paint = dict(st.paint)
                    present = [key for key in self.PAINT_LAYERS if key in st.paint]
                    columns = np.array(out["face_values"]["paint"], copy=True)
                    chosen = []
                    for which, rows in (("plinth_slot", out["rows"]["plinth"]),
                                        ("text_slot", out["rows"]["letters"])):
                        k = slots[which] or (slots["plinth_slot"] if which == "text_slot" else 0)
                        if not k or not len(rows):
                            continue
                        chosen.append(rows)
                        for column, key in enumerate(present):
                            if key in ("slots", "auto"):
                                columns[rows, column] = k
                            elif key == "swatch":
                                columns[rows, column] = 0       # none of the model's own colours
                            elif key == "hand":
                                columns[rows, column] = 1
                    for column, key in enumerate(present):
                        paint[key] = np.ascontiguousarray(columns[:, column])
                    if chosen and "hand" not in paint:
                        # Chosen by a person, so a later Reduce colours keeps it (the layer
                        # exists only once something has been painted by hand).
                        hand = np.zeros(len(out["faces"]), dtype=np.uint8)
                        hand[np.concatenate(chosen)] = 1
                        paint["hand"] = hand
                info = out["info"]
                detail = {k: info[k] for k in ("shape", "width_mm", "depth_mm", "height_mm", "margin_mm")}
                if text:
                    detail.update(text=info["text"], text_mm=info["text_mm"], style=style, name_on=info["name_on"])
                said = (f"Stood the model on a {shape} plinth {info['width_mm']:g} x {info['depth_mm']:g} mm, "
                        f"{info['height_mm']:g} mm tall; it stands on {info['contact_mm2']:,.1f} mm²")
                if text:
                    said += f", with '{info['text']}' {style} " + ("on its front side" if info["name_on"] == "side"
                                                                    else "in front")
                self.log(said, "ok")
                if info.get("warning"):
                    self.log(info["warning"], "warn")
                old = None
                if replacing:
                    # The old plinth goes now, the way Undo takes a step (so the commit
                    # below clears it with the rest of Redo), without a word: it is replaced.
                    old = self._states.pop()
                    self._redo.append(old)
                    self._use_maps(self._maps_at(self.current))
                kept = len(self._states)
                try:
                    res = self._commit(trimesh.Trimesh(out["vertices"], out["faces"], process=False), "add_plinth",
                                       detail, guard=False, uv=out["corner_uv"],
                                       rgb=out["face_values"].get("rgb"), paint=paint)
                except Exception:
                    # Put the old plinth back, whatever the commit had done with Redo.
                    if old is not None and not any(state is old for state in self._states):
                        self._redo = [state for state in self._redo if state is not old]
                        del self._states[kept:]                     # a half-made new step, if any
                        self._states.append(old)
                        self._use_maps(self._maps_at(self.current))
                    raise
            res["plinth"] = {**info, "plinth_slot": slots["plinth_slot"], "text_slot": slots["text_slot"]}
            return res
