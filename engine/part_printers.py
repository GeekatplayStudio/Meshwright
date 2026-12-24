"""
A printer for each part (roadmap 3.1.x, "per-part printer bundles").

A model cut into parts need not print on one machine: the face on a resin printer for
its detail, the body on a filament printer for its size, a large base on the big one.
Here each part gets a printer, and Export writes one file per printer with that
printer's parts in it, as that kind of printer takes them:

* a filament printer gets a 3MF, each part an object of its own, with the model's
  filament colours when it is painted;
* a resin printer gets an STL (resin slicers read it everywhere, and resin prints one
  colour, so the colours are left out and the result says so).

The files are named after the model and the printer ("Robot - Bambu Lab P1S (2 parts).3mf"),
side by side where the person chose to save; two printers of the same name get a number. A part bigger than its printer's plate, even
turned, is still written, with a note saying which and what to do, so nothing is lost
by a choice that can be changed in the slicer.

The parts are the model's pieces grouped where their boxes touch (MeshService._parts),
numbered as the window lists them. `key` names that list, so an export asked for an
older list (the model changed in between) is refused rather than given to the wrong
parts.
"""
from __future__ import annotations

import hashlib
import os
import re
import time

import numpy as np
import trimesh

from engine import i18n
from engine import printers as P
from engine.colour_service import _cannot_write
from engine.mesh_exporter import export_painted, export_to_format
from engine.validation import ValidationError

MAX_PARTS = 64          # parts listed one by one; past that, a model is not "parts" any more


class PartPrinterError(ValidationError):
    """The export cannot be made as asked; the message says what to change."""


# Every message of this module is under one id prefix (ui/locales, "engine.part_printers....").
_IDS = "engine.part_printers."


def _t(_id: str, **params) -> str:
    return i18n.t(_IDS + _id, **params)


def parts_key(objects, lows=(), highs=()) -> str:
    """A short name for this list of parts: their face counts, first faces and boxes, in order."""
    raw = ",".join(f"{len(o)}:{int(o[0]) if len(o) else -1}" for o in objects)
    boxes = ";".join(" ".join(f"{float(v):.4g}" for v in np.r_[np.ravel(lo), np.ravel(hi)])
                     for lo, hi in zip(lows, highs))
    return hashlib.blake2b(f"{raw}|{boxes}".encode("ascii"), digest_size=8).hexdigest()


def fits(size_mm, build_mm) -> bool:
    """Whether a box of `size_mm` goes on a plate of `build_mm`, turned whichever way suits."""
    build = sorted(float(b) for b in build_mm or ())
    if len(build) != 3 or min(build) <= 0:
        return True                                   # plate not known: nothing to say
    return all(s <= b + 1e-6 for s, b in zip(sorted(float(v) for v in size_mm), build))


def dims(size_mm) -> str:
    return " × ".join(f"{float(v):.0f}" for v in size_mm)


MODEL_EXTS = (".3mf", ".stl", ".obj", ".glb", ".gltf", ".ply", ".off", ".fbx")


def file_stem(path: str) -> str:
    """
    The model's part of a chosen name, without the extensions of model files ("Robot.stl"
    names "Robot"), and a name this wrote before ("Robot - Bambu Lab P1S (2 parts).3mf")
    names "Robot" again.
    """
    stem = path
    while os.path.splitext(stem)[1].lower() in MODEL_EXTS:
        stem = os.path.splitext(stem)[0]
    return re.sub(r" - [^\\/]+ \(\d+ parts?\)$", "", stem) or stem


def safe(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(name)).strip(" .") or "printer"


class PartPrinterMixin:
    """MeshService: the parts as the window lists them, and one file per printer."""

    def parts_overview(self, scale_unit: str = "mm") -> dict:
        """
        The model's parts, in order: each one's size in mm and the corners of its box
        (model space, for the window to show where it is). `key` names the list for
        export_by_printer. One part: the list has one entry.
        """
        with self.lock:
            st = self._require()
            mm = self._unit_mm(scale_unit)
            objects, lows, highs = self._parts(st)
            rows = []
            for k, (low, high) in enumerate(zip(lows, highs)):
                low, high = np.asarray(low, float), np.asarray(high, float)
                corners = [[float(x), float(y), float(z)] for x in (low[0], high[0])
                           for y in (low[1], high[1]) for z in (low[2], high[2])]
                rows.append({"index": k, "faces": int(len(objects[k])),
                             "size_mm": [round(float(v) * mm, 1) for v in (high - low)],
                             "corners": corners})
            return {"success": True, "parts": rows[:MAX_PARTS], "count": len(rows),
                    "too_many": len(rows) > MAX_PARTS, "key": parts_key(objects, lows, highs)}

    def export_by_printer(self, path: str, printers, key: str = "", scale_unit: str = "mm",
                          align_origin: bool = True, check: bool = False) -> dict:
        """
        One file per printer beside `path`, named after the model and the printer, each
        with the parts given that printer: `printers` is one printer id per part, in the
        order parts_overview lists them. Pass `key` from there, so a changed model is
        caught rather than given to the wrong parts. `check`: write nothing, only refuse
        what would be refused (before asking where to save) and say the file names.
        A file already there is replaced, and the result names it in `replaced`.
        """
        from engine import filament_colours as FC
        from engine import validation as V

        with self.lock:
            st = self._require()
            unit = V.choice(scale_unit, "scale_unit", ("mm", "cm", "in"), "mm")
            mm = self._unit_mm(unit)
            align = V.boolean(align_origin, True)
            objects, lows, highs = self._parts(st)
            if key and key != parts_key(objects, lows, highs):
                raise PartPrinterError(_t("changed"))
            if len(objects) > MAX_PARTS:
                raise PartPrinterError(_t("too_many", count=len(objects), most=MAX_PARTS))
            if not isinstance(printers, (list, tuple)) or len(printers) != len(objects):
                raise PartPrinterError(_t("each", count=len(objects)))
            machines, chosen = {}, []                     # resolved id -> profile; each part's resolved id
            for pid in printers:
                pid = str(pid or "")
                try:
                    machine = P.find_or_refuse(pid) if pid else None
                except P.PrinterGone as why:
                    raise PartPrinterError(str(why)) from why
                if machine is None:
                    raise PartPrinterError(_t("one_missing"))
                mid = str(machine.get("id") or pid).lower()
                if mid not in machines:
                    machines[mid] = P.profile(printer_id=mid)
                chosen.append(mid)
            groups = {}                                   # printer id -> part numbers, in order
            for k, mid in enumerate(chosen):
                groups.setdefault(mid, []).append(k)
            painted = st.paint is not None
            colours = len(st.paint["palette"]) if painted else 0
            if colours > FC.MAX_FILAMENTS and any(machines[m]["technology"] != "resin" for m in groups):
                raise PartPrinterError(_t("colours", count=colours, most=FC.MAX_FILAMENTS))

            stem = file_stem(V.output_path(path, ".3mf")) if not check else "model"
            plan, taken = [], set()
            for mid, parts in groups.items():
                prof = machines[mid]
                ext = ".stl" if prof["technology"] == "resin" else ".3mf"
                count = f"{len(parts)} part{'' if len(parts) == 1 else 's'}"
                name, n = safe(prof["name"]), 1
                while f"{name} ({count}){ext}".lower() in taken:
                    n += 1
                    name = f"{safe(prof['name'])} {n}"     # two printers of the same name
                taken.add(f"{name} ({count}){ext}".lower())
                plan.append((mid, parts, prof, ext, count, f"{stem} - {name} ({count}){ext}"))
            if check:
                return {"success": True, "check": True, "files": [os.path.basename(t) for *_, t in plan]}

            faces = np.asarray(st.mesh.faces, dtype=np.int64)
            vertices = np.asarray(st.mesh.vertices, dtype=np.float64)
            written, notes, replaced = [], [], []
            with self._job("export", _t("job", count=len(plan))):
                for mid, parts, prof, ext, count, target in plan:
                    resin = ext == ".stl"
                    mine = [np.asarray(objects[k], dtype=np.int64) for k in parts]
                    rows = np.concatenate(mine)
                    used, inverse = np.unique(faces[rows], return_inverse=True)
                    mesh = trimesh.Trimesh(vertices[used], inverse.reshape(-1, 3), process=False)
                    ends = np.cumsum([len(r) for r in mine])
                    local = [np.arange(end - len(r), end) for r, end in zip(mine, ends)] if len(mine) > 1 else None
                    existed = os.path.exists(target)
                    try:
                        if resin:
                            res = export_to_format(mesh, target, "stl", scale_unit=unit, align_origin=align)
                        elif painted:
                            res = export_painted(mesh, st.paint["slots"][rows], st.paint["palette"], target, "3mf",
                                                 scale_unit=unit, align_origin=align, objects=local)
                        else:
                            res = export_to_format(mesh, target, "3mf", scale_unit=unit, align_origin=align,
                                                   objects=local)
                    except OSError as why:
                        done = _t("saved_some", count=len(written)) if written else ""
                        raise PartPrinterError(_cannot_write(target, why) + done) from why
                    except ValueError as why:
                        done = _t("saved_some", count=len(written)) if written else ""
                        raise PartPrinterError(_t("not_made", name=os.path.basename(target), why=why, done=done)) from why
                    if existed:
                        replaced.append(res["filename"])
                    too_big = []
                    for k in parts:
                        size = (np.asarray(highs[k], float) - np.asarray(lows[k], float)) * mm
                        if not fits(size, prof["build_mm"]):
                            too_big.append(_t("part", n=k + 1, size=dims(size)))
                    if too_big:
                        listed = ", ".join(too_big)
                        notes.append(_t("too_big", count=len(too_big), parts=listed[:1].upper() + listed[1:],
                                        printer=prof["name"], plate=dims(prof["build_mm"])))
                    if resin and painted:
                        notes.append(_t("resin_shape", name=os.path.basename(target)))
                    written.append({"printer": prof["name"], "printer_id": mid, "technology": prof["technology"],
                                    "parts": [k + 1 for k in parts], "filename": res["filename"],
                                    "output_path": res["output_path"], "file_size_mb": res["file_size_mb"],
                                    "face_count": res["face_count"], "fits": not too_big})
                    self.log(_t("log.saved", printer=prof["name"], name=res["filename"], count=len(parts),
                                mb=str(res["file_size_mb"]) if i18n.language() == "en"
                                else str(res["file_size_mb"]).replace(".", ",")), "ok")
                    self.history.append({"operation": f"export_{ext[1:]}", "path": target, "printer": prof["name"],
                                         "time": time.strftime("%H:%M:%S")})
                    self._remember_save(target, ext[1:])
            asked = os.path.basename(V.output_path(path, ".3mf"))
            if asked.lower() not in {f["filename"].lower() for f in written}:
                notes.append(_t("asked_not_written", name=asked))
            if replaced:
                notes.append(_t("replaced", count=len(replaced), names=", ".join(replaced)))
            for note in notes:
                self.log(note, "warn")
            self.log(_t("log.done", count=len(written)), "ok")
            return {"success": True, "files": written, "notes": notes, "replaced": replaced, "parts": len(objects)}
