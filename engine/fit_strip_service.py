"""
The fit test strip for the service (engine/fit_strip.py has the geometry): build one for a printer and a
kind of joint, save it as an STL to print, and keep the clearance the person says fits best.

The strip is for the printer, not for a model: nothing here reads or changes the open model, the model's
history or its undo steps. The file goes in a temporary folder of the kind the app already uses for its
own files (engine/park.py: marked with the process that owns it, swept when that process is gone).
"""
from __future__ import annotations

import atexit
import os
import shutil

from engine import i18n
from engine.fit_strip import FitStripError, _Said  # noqa: F401 - what a caller catches
from engine.park import FIT_PREFIX                                  # swept with the app's other temporary folders

# What a joint is called in the file name: English whatever the window speaks, as a file name is not words
# on the screen and the slicer lists it as it is.
FILE_WORD = {"tab": "locking tab", "pin": "pin", "dowel": "dowel", "snap": "snap pin", "ball": "ball joint",
             "posable_hold": "posable ball joint", "posable_free": "free ball joint"}
# And in a sentence, in the person's language: as a subject (WORD), after "for the" (WORD_OF), after "try the"
# (WORD_ACC). In English all three are FILE_WORD.
WORD = _Said({k: f"engine.fit_strip_service.word_{k}" for k in FILE_WORD})
WORD_OF = _Said({k: f"engine.fit_strip_service.word_{k}_of" for k in FILE_WORD})
WORD_ACC = _Said({k: f"engine.fit_strip_service.word_{k}_acc" for k in FILE_WORD})


class FitStripMixin:
    """MeshService: the fit test strip. Never touches the open model."""

    _fit_root = None
    _fit_count = 0

    # ------------------------------------------------------------------ the printer
    def _fit_printer(self, printer_id) -> tuple:
        """(the printer asked for or last chosen, its profile). An id that is not a printer is refused in words."""
        from engine import printers as P

        printer = str(printer_id or "").strip()[:120] or getattr(self, "_panel_printer", "") or ""
        try:
            machine = P.find_or_refuse(printer) if printer else None
        except ValueError as why:                                   # a my|... printer that has gone
            raise FitStripError(str(why)) from why
        if printer and machine is None:
            raise FitStripError(i18n.t("engine.fit_strip_service.no_printer"))
        return (machine["id"] if machine else ""), P.profile(printer_id=printer)

    @staticmethod
    def _fit_wall(profile: dict) -> float:
        """What a joint's walls are made for: three of the printer's finest lines, 1 mm at least (as `_joint_settings`)."""
        return round(max(1.0, float(profile["min_feature_mm"]) * 3), 3)

    @staticmethod
    def _fit_current(printer: str, kind: str, tech: str) -> float:
        """The clearance in use now for this joint on this printer: the one kept, or the usual."""
        from engine import fit_strip as FS
        from engine import my_printers

        kept = my_printers.joint_clearance(printer, kind) if printer else None
        return float(FS.usual_mm(kind, tech) if kept is None else kept)

    def _fit_folder(self) -> str:
        """A folder for this strip's file: a new one inside this run's temporary root, so a file a slicer has open is never replaced."""
        from engine import park

        if self._fit_root is None or not os.path.isdir(self._fit_root):
            self._fit_root = park.temporary_root(prefix=FIT_PREFIX)
            atexit.register(shutil.rmtree, self._fit_root, True)
        self._fit_count += 1
        folder = os.path.join(self._fit_root, str(self._fit_count))
        os.makedirs(folder, exist_ok=True)
        return folder

    @staticmethod
    def _fit_free(folder, name: str) -> str:
        """A path for `name` in the person's own folder; a file already there is never replaced."""
        folder = os.path.abspath(os.path.expanduser(str(folder).strip()))
        if not os.path.isdir(folder):
            raise FitStripError(i18n.t("engine.fit_strip_service.no_folder", folder=folder))
        stem, ext = os.path.splitext(name)
        path, n = os.path.join(folder, name), 2
        while os.path.exists(path):
            path, n = os.path.join(folder, f"{stem} ({n}){ext}"), n + 1
        return path

    @staticmethod
    def _fit_name(kind: str, values) -> str:
        """
        The file's name, which is also its tab's and what the slicer lists: with the gaps on the strip, so a
        second strip of the same joint can be told from the first. Only characters every system takes.
        """
        from engine import fit_strip as FS

        return f"Fit test - {FILE_WORD[kind]} {FS._mm(min(values), False)} to {FS._mm(max(values), False)} mm.stl"

    # ------------------------------------------------------------------ the strip
    def fit_strip(self, kind, printer_id: str = "", centre=None, folder: str = "") -> dict:
        """
        Build the fit test strip for one kind of joint (tab, pin, dowel, snap, ball, posable_hold or posable_free)
        on one printer, and save it as an STL to print. The clearances run evenly round the usual one for this
        joint and this kind of printer, or round `centre` (mm each side) for a second strip. `folder`: where to
        keep the file; empty: a temporary folder, cleared when the app that made it closes ("temporary" says so).

        Returns {"success", "kind", "printer", "technology", "steps", "current_mm", "size_mm", "volume_cm3",
        "file"}: `steps` are the clearances in order (hole 1 has the first), `current_mm` the one in use now,
        `size_mm` the whole strip's (x, y, z), `file` where it was saved. Also "message" (what to do), "notes"
        (about printing it), "warnings" (the plate), "pieces" and "estimate". The printer's size is not used
        for the joint; where the strip is bigger than the plate that is said. The open model is not touched.
        """
        from engine import fit_strip as FS
        from engine.mesh_exporter import export_to_format

        kind = FS._kind(kind)
        printer, profile = self._fit_printer(printer_id)
        tech = profile["technology"]
        values = FS.steps(kind, tech, centre)
        strip = FS.build(kind, tech, values, wall=self._fit_wall(profile))
        found = FS.summary(strip, tech, nozzle_mm=profile["unit_mm"], layer_mm=profile["layer_mm"])

        import trimesh

        mesh = trimesh.util.concatenate([trimesh.Trimesh(p["vertices"], p["faces"], process=False) for p in strip])
        path = os.path.join(self._fit_folder(), self._fit_name(kind, values)) if not folder \
            else self._fit_free(folder, self._fit_name(kind, values))
        try:
            export_to_format(mesh, path, "stl", "mm", align_origin=False)
        except OSError as why:
            raise FitStripError(i18n.t("engine.fit_strip_service.not_saved", why=why.strerror or why)) from why

        warnings = self._fit_plate(found["size_mm"], profile)
        # The pieces' names are data ("Peg", "Dowel"), not words on the screen.
        one = len([p for p in strip if p['name'].startswith(('Peg', 'Dowel'))]) == 1
        # `how` is what to do with the strip once it is printed: the message less its first sentence,
        # for a screen that says elsewhere that it is to be printed.
        how = i18n.t("engine.fit_strip_service.how_one" if one else "engine.fit_strip_service.how_numbered",
                     holes=len(values), word=WORD_ACC[kind], fits=FS.fits_best(kind))
        message = i18n.t("engine.fit_strip_service.print_on", file=os.path.basename(path),
                         printer=profile["name"]) + " " + how
        if hasattr(self, "log"):
            self.log(i18n.t("engine.fit_strip_service.saved", word=WORD_OF[kind], path=path), "ok")
        return {"success": True, "kind": kind, "printer": profile["name"], "printer_id": printer, "technology": tech,
                "steps": values, "current_mm": self._fit_current(printer, kind, tech), "size_mm": found["size_mm"],
                "volume_cm3": found["volume_cm3"], "file": path, "temporary": not folder, "pieces": [p["name"] for p in strip],
                "estimate": found["estimate"], "notes": list(strip.notes), "warnings": warnings, "message": message,
                "how": how}

    @staticmethod
    def _fit_plate(size, profile: dict) -> list:
        """Sentences about the strip against the printer's plate; none where it fits or the plate is not known."""
        plate = [float(v) for v in (profile.get("build_mm") or [0, 0, 0])]
        if len(plate) != 3 or min(plate) <= 0:
            return []
        x, y, z = (float(v) for v in size)
        fits = z <= plate[2] and ((x <= plate[0] and y <= plate[1]) or (x <= plate[1] and y <= plate[0]))
        if fits:
            return []
        from engine.cut import num

        return [i18n.t("engine.fit_strip_service.too_big", x=num(x), y=num(y), z=num(z), px=num(plate[0]),
                       py=num(plate[1]), pz=num(plate[2]))]

    def fit_strip_current(self, printer_id: str = "") -> dict:
        """
        The clearance in use now for each of the seven kinds of joint on this printer, so the screen can show it
        before any strip is made: {"success", "printer", "technology", "clearances": {kind: {"mm", "remembered"}}}.
        "remembered" is True where the person settled on it with a strip (and "mm" is that), False where "mm" is
        the usual one for this kind of printer. Builds nothing, writes nothing and does not touch the open model.
        """
        from engine import fit_strip as FS
        from engine import my_printers as MY

        printer, profile = self._fit_printer(printer_id)
        tech = profile["technology"]
        out = {}
        for k in FS.KINDS:
            kept = MY.joint_clearance(printer, k) if printer else None
            out[k] = {"mm": float(FS.usual_mm(k, tech) if kept is None else kept), "remembered": kept is not None}
        return {"success": True, "printer": profile["name"], "printer_id": printer, "technology": tech,
                "clearances": out}

    def _fit_forget(self, kind: str, printer: str, profile: dict) -> dict:
        """Back to the usual clearance for this joint on this printer: fit_strip_answer(answer="usual")."""
        from engine import fit_strip as FS
        from engine import my_printers as MY

        if not printer:
            raise FitStripError(i18n.t("engine.fit_strip_service.choose_printer_gap"))
        try:
            MY.remember_clearance(printer, kind, None)
        except MY.MyPrinterError as why:
            raise FitStripError(str(why)) from why
        mm = float(FS.usual_mm(kind, profile["technology"]))
        return {"success": True, "kind": kind, "printer": profile["name"], "printer_id": printer, "clearance_mm": mm,
                "remembered": False, "next_steps": None, "next_centre_mm": None,
                "message": i18n.t("engine.fit_strip_service.usual_again", mm=FS._mm(mm), word=WORD_OF[kind],
                                  printer=profile["name"])}

    def fit_strip_answer(self, kind, printer_id: str = "", steps=None, answer=None) -> dict:
        """
        Take the answer after trying a strip: the number (1 to N) that fits best, "all loose" or "all tight".
        Or "usual", without a strip: forget the clearance kept and use the usual one for this printer again.

        What is kept:
          - An answer by number is kept at once for this printer and this kind of joint, and the cuts use it from
            then on. That holds even where a further strip is offered because the number is at an end of the
            strip: the number's clearance is kept as the best so far and the next strip may better it.
          - "all loose" and "all tight" keep nothing and leave whatever was kept before exactly as it was; they
            only give the clearances of the next strip.
        A posable ball joint's clearance is kept only where my_printers has a place for it (JOINT_KINDS); where
        it has not, nothing is kept and the message says so.

        Returns {"success", "kind", "printer", "clearance_mm", "remembered", "next_steps", "next_centre_mm",
        "message"}: `clearance_mm` the one for the number given (None for "all loose" and "all tight"),
        `remembered` whether it was kept, `next_steps` the clearances of a further strip or None.
        """
        from engine import fit_strip as FS
        from engine import my_printers as MY

        kind = FS._kind(kind)
        printer, profile = self._fit_printer(printer_id)
        tech = profile["technology"]
        if isinstance(answer, str) and answer.strip().lower() == "usual":
            return self._fit_forget(kind, printer, profile)
        advice = FS.advice(kind, tech, steps, answer)
        mm, nxt, remembered = advice["clearance_mm"], advice["next_steps"], False
        more = ""                                        # said after both the message and its short form
        if mm is not None:
            if kind not in MY.JOINT_KINDS:
                more = i18n.t("engine.fit_strip_service.cannot_keep", word=WORD_OF[kind], mm=FS._mm(mm))
            elif not printer:
                raise FitStripError(i18n.t("engine.fit_strip_service.choose_printer"))
            else:
                try:
                    MY.remember_clearance(printer, kind, mm)
                except MY.MyPrinterError as why:
                    raise FitStripError(str(why)) from why
                remembered = True
                more = i18n.t("engine.fit_strip_service.kept_until" if nxt else "engine.fit_strip_service.kept_now",
                              mm=FS._mm(mm))
                if hasattr(self, "log"):
                    self.log(i18n.t("engine.fit_strip_service.kept_log", word=WORD[kind], mm=FS._mm(mm),
                                    printer=profile["name"]), "ok")
        elif nxt is not None or "all " in str(answer).lower():
            more = i18n.t("engine.fit_strip_service.nothing_kept")
        return {"success": True, "kind": kind, "printer": profile["name"], "printer_id": printer, "clearance_mm": mm,
                "remembered": remembered, "next_steps": nxt,
                "next_centre_mm": None if nxt is None else round((nxt[0] + nxt[-1]) / 2, 4),
                "message": advice["message"] + more, "said": advice["said"] + more}
