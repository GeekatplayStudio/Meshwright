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

from engine import printers as P
from engine.colour_service import _cannot_write
from engine.mesh_exporter import export_painted, export_to_format
from engine.validation import ValidationError

MAX_PARTS = 64          # parts listed one by one; past that, a model is not "parts" any more


class PartPrinterError(ValidationError):
    """The export cannot be made as asked; the message says what to change."""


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
                raise PartPrinterError("The model's parts have changed since the printers were chosen. "
                                       "Choose a printer for each part again, then save.")
            if len(objects) > MAX_PARTS:
                raise PartPrinterError(f"This model is in {len(objects)} pieces, more than {MAX_PARTS} parts to "
                                       "give printers one by one. Join the small pieces first (Separate pieces), "
                                       "or export the whole model to one printer.")
            if not isinstance(printers, (list, tuple)) or len(printers) != len(objects):
                raise PartPrinterError(f"Choose a printer for each of the {len(objects)} parts.")
            machines, chosen = {}, []                     # resolved id -> profile; each part's resolved id
            for pid in printers:
                pid = str(pid or "")
                try:
                    machine = P.find_or_refuse(pid) if pid else None
                except P.PrinterGone as why:
                    raise PartPrinterError(str(why)) from why
                if machine is None:
                    raise PartPrinterError("One of the parts has no printer chosen, or one that is no longer in "
                                           "the list. Choose a printer for every part.")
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
                raise PartPrinterError(f"This model has {colours} colours, more than the {FC.MAX_FILAMENTS} "
                                       "filaments a 3MF can hold. Reduce the colours to "
                                       f"{FC.MAX_FILAMENTS} or fewer under Colours, then save again.")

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
            with self._job("export", f"Exporting {len(plan)} files, one per printer"):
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
                        done = f" {len(written)} of the files were saved." if written else ""
                        raise PartPrinterError(_cannot_write(target, why) + done) from why
                    except ValueError as why:
                        done = f" {len(written)} of the files were saved." if written else ""
                        raise PartPrinterError(f"{os.path.basename(target)} could not be made: {why}{done}") from why
                    if existed:
                        replaced.append(res["filename"])
                    too_big = []
                    for k in parts:
                        size = (np.asarray(highs[k], float) - np.asarray(lows[k], float)) * mm
                        if not fits(size, prof["build_mm"]):
                            too_big.append(f"part {k + 1} ({dims(size)} mm)")
                    if too_big:
                        one = len(too_big) == 1
                        notes.append(f"{', '.join(too_big).capitalize()} {'is' if one else 'are'} bigger "
                                     f"than the {prof['name']}'s plate ({dims(prof['build_mm'])} mm), even turned: "
                                     f"choose a bigger printer for {'it' if one else 'them'}, scale the model down, "
                                     f"or cut {'it' if one else 'them'} smaller (Cut card).")
                    if resin and painted:
                        notes.append(f"Resin prints one colour, so {os.path.basename(target)} has the shape only: "
                                     "paint those parts after printing.")
                    written.append({"printer": prof["name"], "printer_id": mid, "technology": prof["technology"],
                                    "parts": [k + 1 for k in parts], "filename": res["filename"],
                                    "output_path": res["output_path"], "file_size_mb": res["file_size_mb"],
                                    "face_count": res["face_count"], "fits": not too_big})
                    self.log(f"{prof['name']}: saved {res['filename']} with {count}, {res['file_size_mb']} MB", "ok")
                    self.history.append({"operation": f"export_{ext[1:]}", "path": target, "printer": prof["name"],
                                         "time": time.strftime("%H:%M:%S")})
                    self._remember_save(target, ext[1:])
            asked = os.path.basename(V.output_path(path, ".3mf"))
            if asked.lower() not in {f["filename"].lower() for f in written}:
                notes.append(f"{asked} itself was not written: the files are named after it and the printer, "
                             "in the same folder.")
            if replaced:
                notes.append(f"Replaced the earlier {'file' if len(replaced) == 1 else 'files'} of the same name: "
                             f"{', '.join(replaced)}.")
            for note in notes:
                self.log(note, "warn")
            self.log(f"Saved {len(written)} file{'' if len(written) == 1 else 's'}, one per printer: open each in "
                     "that printer's slicer.", "ok")
            return {"success": True, "files": written, "notes": notes, "replaced": replaced, "parts": len(objects)}
