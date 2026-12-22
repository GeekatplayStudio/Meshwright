"""
Writing a painted model for a multi-filament printer.

Two files, for two kinds of slicer.

**3MF with painted triangles** is what Bambu Studio, Orca Slicer and the slicers
built on them (Creality Print among them) call "colour painting": every triangle
carries the number of the filament it is printed in. The model opens already
painted, with the filament colours set, and nothing has to be redone by hand. The
attribute is `paint_color` on each `<triangle>`, and its values are not the
filament number but Bambu's encoding of it — see `paint_code`.

**OBJ with vertex colours** is the fallback every other program can read: the
colours are there, and the slicer's own "import colours" step maps them to
filaments.

Neither holds supports, infill or anything else a slicer decides. This is the model,
its colours, and which spool each belongs to.
"""
import contextlib
import json
import os
import queue
import threading
import zipfile
import zlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from xml.sax.saxutils import quoteattr

import numpy as np

from engine import filament_colours as FC
from engine.version import __version__

# Triangles are written in blocks so a five-million-face model streams into the
# archive instead of being built as one string of several hundred megabytes.
BLOCK = 200_000

CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
    ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
    ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
    ' <Default Extension="json" ContentType="application/json"/>\n'
    '</Types>\n')

# Where write_3mf keeps the filament colours for Meshwright to read back. A file of
# Meshwright's own, which nothing in the package refers to: the slicers read the
# parts they know by name and pass over the rest, so this tells them nothing — which
# is the point, since a 3MF that names its filaments in the slicer's own settings is
# opened as a project (see write_3mf). Without it, reopening an export would know
# which filament paints each triangle but not what colour that filament was.
PALETTE_ENTRY = "Metadata/meshwright_palette.json"

RELS = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
    ' <Relationship Target="/3D/3dmodel.model" Id="rel-1" '
    'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
    '</Relationships>\n')


# The highest paint state Bambu Studio reads from 2.9.1: 32 physical filaments and 64
# mixed ones after them (Model.hpp, MAX_FILAMENT_COUNT; states are kept in a signed byte;
# before 2.9.1 the whole list stopped at 32). The code itself has no limit; an older
# Bambu Studio misreads anything past 17 or so as another filament, which is why
# ordinary exports stay at 32 (filament_colours).
MAX_PAINT_STATE = 96
# PrusaSlicer's painting from 2.9.6 (its ColorMix): states up to 255, and the model must
# then say MmPaintingVersion 2 when any state is 17 or more (TriangleSelector.cpp).
MAX_PRUSA_STATE = 255
# Where PrusaSlicer keeps its mixed filaments ("virtual extruders") in a 3MF: read by
# name, whatever wrote the file, when it is opened as a project (3mf.cpp, read, not copied).
PRUSA_SPECTRUM = "Metadata/Prusa_Slicer_full_spectrum.json"
# Where a slicer project keeps its settings. Meshwright writes it only for the
# full-colour export, with the three keys Bambu Studio reads from a 3MF it did not make
# itself (see write_3mf).
PROJECT_SETTINGS = "Metadata/project_settings.config"
# What the Application metadata says: the program that really made the file. Bambu Studio
# (1.8 to 2.9.2 at least) and Orca Slicer read paint_color and each part's filament from any
# 3MF, whoever made it; claiming "BambuStudio-<version>" only made Bambu Studio warn that the
# file came from an old Bambu Studio (bbs_3mf.cpp and Plater.cpp, read, not copied). A file
# that does claim it must not carry project settings, which would load as a whole project.
APPLICATION = f"Meshwright-{__version__}"


def paint_code(slot: int) -> str:
    """
    Bambu Studio's code for "this whole triangle is filament `slot`" (1-based).

    The painter stores a small tree per triangle so that one can be split between
    colours; a triangle that is not split is a single leaf, and the leaf's state is
    packed into hex nibbles written back to front. Filaments 1 and 2 fit in one
    nibble ("4", "8"); from 3 upward the nibble is the escape value C followed by
    the filament number less three ("0C", "1C", ... "EC" for 17). A nibble of F
    means "fifteen more, read on", so 18 is "0FC" and 32 is "EFC": Bambu Studio's
    TriangleSelector::serialize, and its CONST_FILAMENTS table in Model.cpp.
    Checked by opening files written this way in Bambu Studio and saving them back
    out: the codes survive.

    The same rule carries on past 32 to the mixed filaments (33 "0FFC", 80
    "2FFFFFC", 96 "3FFFFFFC"), up to MAX_PAINT_STATE.
    """
    slot = int(slot)
    if slot < 1 or slot > MAX_PAINT_STATE:
        raise ValueError(f"filament {slot} is outside 1..{MAX_PAINT_STATE}")
    if slot < 3:
        return "4" if slot == 1 else "8"
    more, rest = divmod(slot - 3, 15)
    return f"{rest:X}" + "F" * more + "C"


def prusa_code(state: int) -> str:
    """
    PrusaSlicer's code for "this whole triangle is extruder `state`" (1-based), in
    `slic3rpe:mmu_segmentation`. Up to 16 it is Bambu Studio's ("4", "8", "0C" ...
    "DC"); from 17 the escape C is followed by E, then the low and high nibbles of the
    state less 17, written back to front: 17 "00EC", 18 "01EC", 32 "0FEC", 33 "10EC",
    255 "EEEC" (TriangleSelector::serialize, read, not copied; threemf.paint_state
    reads it back).
    """
    state = int(state)
    if state < 1 or state > MAX_PRUSA_STATE:
        raise ValueError(f"extruder {state} is outside 1..{MAX_PRUSA_STATE}")
    if state <= 16:
        return paint_code(state)
    rest = state - 17
    return f"{rest >> 4:X}{rest & 15:X}EC"


def _number(values) -> list:
    """Coordinates as short text: six significant decimals is a hundredth of a micron."""
    return [f"{v + 0.0:.6f}".rstrip("0").rstrip(".").replace("-0", "0", 1) if abs(v) < 5e-7
            else f"{v:.6f}".rstrip("0").rstrip(".") for v in values]


_VERTEX = '     <vertex x="%s" y="%s" z="%s"/>\n'
# Deflate level of the model inside the 3MF. Squeezing the text is most of the time an
# export takes (measured on 2.9 million triangles, 266 MB of text: level 6 takes 6.1 s
# for 37 MB, level 3 2.5 s for 45 MB, level 1 1.4 s for 49 MB), and a slicer reads all
# three alike.
MODEL_LEVEL = 3
# The model's text is squeezed in pieces this big on SQUEEZE_THREADS threads at once.
SQUEEZE_CHUNK = 4 << 20
SQUEEZE_THREADS = max(1, min(4, (os.cpu_count() or 2) - 1))


def _vertex_lines(block) -> str:
    """
    A block of vertices as their <vertex> lines, every number as _number writes it, but
    all of them formatted by one % instead of an f-string each.
    """
    flat = np.asarray(block, dtype=np.float64).reshape(-1)
    flat = np.where(np.abs(flat) < 5e-7, 0.0, flat)          # as _number: never "-0"
    numbers = (("%.6f\n" * len(flat)) % tuple(flat.tolist())).split("\n")
    numbers.pop()
    return (_VERTEX * (len(flat) // 3)) % tuple([n.rstrip("0").rstrip(".") for n in numbers])


class _Squeezer:
    """
    Stands in for the compressor of a zip entry open for writing, squeezing on several
    threads at once (zlib lets go of the interpreter while it works). The text is cut
    into SQUEEZE_CHUNK pieces; each is squeezed on its own as raw deflate ended by a full
    flush, which leaves the stream byte-aligned with nothing carried over, so the pieces
    joined in order are one ordinary deflate stream (what pigz does). Every slicer reads
    it as it reads any other. The finished pieces are handed back in order; at most
    twice as many as there are threads wait, plus the pieces of the write in hand (a
    block of 10 to 20 MB of text), so a slow disk holds the writing back.
    """

    def __init__(self, level: int, threads: int = SQUEEZE_THREADS):
        self._level = level
        self._pool = ThreadPoolExecutor(threads, thread_name_prefix="3mf-squeeze")
        self._waiting, self._most, self._held = deque(), 2 * threads, bytearray()

    def _piece(self, data: bytes, last: bool) -> bytes:
        squeeze = zlib.compressobj(self._level, zlib.DEFLATED, -15)
        return squeeze.compress(data) + squeeze.flush(zlib.Z_FINISH if last else zlib.Z_FULL_FLUSH)

    def compress(self, data) -> bytes:
        self._held += data
        while len(self._held) >= SQUEEZE_CHUNK:
            with memoryview(self._held) as view:            # one copy, not two
                piece = bytes(view[:SQUEEZE_CHUNK])
            del self._held[:SQUEEZE_CHUNK]
            self._waiting.append(self._pool.submit(self._piece, piece, False))
        done = []
        while self._waiting and (self._waiting[0].done() or len(self._waiting) > self._most):
            done.append(self._waiting.popleft().result())
        return b"".join(done)

    def flush(self) -> bytes:
        try:
            done = [f.result() for f in self._waiting]
            done.append(self._piece(bytes(self._held), True))
            return b"".join(done)
        finally:
            self.close()

    def close(self):
        self._waiting.clear()
        self._held = bytearray()
        self._pool.shutdown(wait=False, cancel_futures=True)

    @classmethod
    def fit(cls, out, level: int):
        """
        Put a squeezer in place of `out`'s own compressor (`out` from ZipFile.open(...,
        "w")); None, and `out` left as it was, where zipfile is not as this was written
        for (it keeps its compressor in `_compressor`, and calls only compress and
        flush). zipfile still counts the CRC and sizes of what passes through.
        """
        own = getattr(out, "_compressor", None)
        if own is None or not hasattr(own, "compress") or not hasattr(own, "flush") or SQUEEZE_THREADS < 2:
            return None
        squeezer = cls(level)
        out._compressor = squeezer
        return squeezer


class _Writer:
    """
    Writes to `out` on a thread of its own, in order, so the text of the next block is
    made while the last one is being squeezed (zlib lets go of the interpreter while it
    works). At most two blocks wait, so a slow disk holds the writing back instead of
    filling the memory. An error on the thread is raised by the next put or by close.
    `out` (a zip entry) is squeezed on several threads (_Squeezer), shut down if the
    writing fails.
    """

    def __init__(self, out):
        self._out, self._queue, self._error = out, queue.Queue(maxsize=2), None
        self._squeezer = _Squeezer.fit(out, MODEL_LEVEL)
        self._thread = threading.Thread(target=self._run, name="3mf-writer", daemon=True)
        self._thread.start()

    def _run(self):
        while True:
            data = self._queue.get()
            if data is None:
                return
            if self._error is None:
                try:
                    self._out.write(data)
                except BaseException as error:           # noqa: BLE001 - handed to the caller
                    self._error = error

    def put(self, text: str):
        if self._error is not None:
            raise self._error
        self._queue.put(text.encode("utf-8"))

    def close(self, failed: bool = False):
        self._queue.put(None)
        self._thread.join()
        if failed and self._squeezer is not None:
            self._squeezer.close()
        if self._error is not None and not failed:
            raise self._error


def _write_model(put, name, vertices, faces, slots, lines, application=APPLICATION, objects=None,
                 prusa_version=0):
    """
    The model part's text, handed to `put` a block at a time. `objects`: optional
    lists of face numbers, each written as an object of its own ("<name> part 1", ...)
    with only the corners it uses; None writes the whole model as one object.
    `prusa_version`: PrusaSlicer's MmPaintingVersion for a file painted its way (0: not).
    """
    if objects is None:
        objects = [None]
    put('<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021"'
        + (' xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06"' if prusa_version else '') + '>\n'
        f' <metadata name="Application">{quoteattr(application)[1:-1]}</metadata>\n'
        ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
        + (f' <metadata name="slic3rpe:MmPaintingVersion">{int(prusa_version)}</metadata>\n'
           if prusa_version else '') +
        f' <metadata name="Title">{quoteattr(name)[1:-1]}</metadata>\n'
        ' <metadata name="Designer">Meshwright</metadata>\n'
        ' <resources>\n')
    for number, rows in enumerate(objects, start=1):
        if rows is None:
            v, f, s, title = vertices, faces, slots, name
        else:
            rows = np.asarray(rows, dtype=np.int64)
            used, inverse = np.unique(faces[rows], return_inverse=True)
            v, f, s = vertices[used], inverse.reshape(-1, 3), slots[rows]
            title = f"{name} part {number}"
        put(f'  <object id="{number}" name={quoteattr(title)} type="model">\n   <mesh>\n    <vertices>\n')
        for start in range(0, len(v), BLOCK):
            put(_vertex_lines(v[start:start + BLOCK]))
        put('    </vertices>\n    <triangles>\n')
        for start in range(0, len(f), BLOCK):
            block = f[start:start + BLOCK]
            paint = s[start:start + BLOCK].tolist()
            put("".join(map(lines.__getitem__, paint)) % tuple(block.reshape(-1).tolist()))
        put('    </triangles>\n   </mesh>\n  </object>\n')
    put(' </resources>\n <build>\n'
        + "".join(f'  <item objectid="{number}" printable="1"/>\n' for number in range(1, len(objects) + 1))
        + ' </build>\n</model>\n')


def write_3mf(mesh, slots, palette, path: str, name: str = "", paint_all: bool = False,
              mixed: dict | None = None, project_settings: dict | None = None,
              application: str | None = None, objects=None, prusa_spectrum: dict | None = None) -> dict:
    """
    Write `mesh` as a 3MF whose triangles are painted with their filament.

    `slots` is one filament number per face, 1-based, matching `palette`. Filament 1
    is the object's own, so its triangles are left unpainted — which is how the
    slicers themselves write it, and keeps the file small on a model that is mostly
    one colour.

    `paint_all` paints filament 1's triangles too ("4"). A mixed export needs it: there
    the object's own filament is the backing inside the walls, which the person sets
    in the slicer, and a triangle left unpainted would print in the backing instead of
    in tool 1. `mixed`, when given, is kept beside the palette in PALETTE_ENTRY (the
    layer heights, the backing tool and the recipes), so the file says what it is.

    The file deliberately says nothing about the printer or the spools. A 3MF that
    names its own filaments is treated by Bambu Studio as a project: it replaces the
    printer that is set up with an unnamed "customised preset" and asks whether its
    G-code is safe — for a file that contains none. Written this way the model
    simply arrives, centred on whatever printer is selected, painted with that
    printer's filaments 1, 2, 3... in the order of the palette. Which colour goes in
    which position is for Meshwright to say and for the spools to decide: the
    slicer's own "Sync" reads the real colours off the machine anyway.

    The colours are still kept, for Meshwright alone, in PALETTE_ENTRY — so opening
    the file here again shows each filament in the colour it was exported with.

    `project_settings` is the one exception, for the full-colour export only: written
    as PROJECT_SETTINGS (JSON). Bambu Studio (mixes from 2.9.2) reads a third-party file's
    settings for just three keys (filament_colour, filament_type, mixed_filament_definitions)
    and only when the Application is not "BambuStudio-"; a file that claimed to be
    Bambu Studio's would have them loaded as a whole project instead (bbs_3mf.cpp,
    read, not copied). So it must come with `application`, which must not claim that.
    `palette` may then run to MAX_PAINT_STATE entries (the tools, then the mixes).

    `prusa_spectrum`: PrusaSlicer's mixed filaments instead (its ColorMix, from 2.9.6),
    written as PRUSA_SPECTRUM. The triangles are then painted PrusaSlicer's way
    (`slic3rpe:mmu_segmentation`, prusa_code), which agrees with Bambu's up to 16 and
    reaches MAX_PRUSA_STATE. No printer settings go in, so PrusaSlicer keeps the
    person's own presets; the file must be opened with File > Open Project, which reads
    the mixes whoever wrote it. It cannot come with `project_settings`.

    `objects`: optional lists of face numbers, one per part, each written as an object
    of its own, so the slicer can place the parts on the plate (or plates) one by one.
    """
    application = APPLICATION if application is None else str(application)
    if (project_settings is not None or prusa_spectrum is not None) and application.startswith("BambuStudio-"):
        raise ValueError("A 3MF with project settings must not say it was made by Bambu Studio.")
    if project_settings is not None and prusa_spectrum is not None:
        raise ValueError("A 3MF is either for Bambu Studio's mixed filaments or for PrusaSlicer's, not both.")
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    slots = np.asarray(slots, dtype=np.int64).reshape(-1)
    if len(slots) != len(faces):
        raise ValueError("There must be one filament number for every face.")
    if not len(palette):
        raise ValueError("There are no filament colours to write.")
    # Past 32 the paint states are mixed filaments, which mean something only beside
    # the mixed_filament_definitions of project settings.
    limit = (MAX_PRUSA_STATE if prusa_spectrum is not None
             else MAX_PAINT_STATE if project_settings is not None else FC.MAX_FILAMENTS)
    if len(palette) > limit:
        raise ValueError(f"A 3MF can hold at most {limit} filaments here; {len(palette)} were given.")
    if len(slots) and (slots.min() < 1 or slots.max() > len(palette)):
        raise ValueError("A face is painted with a filament that is not in the palette.")
    name = name or os.path.splitext(os.path.basename(path))[0]
    # One line per filament with its paint code already in it; the corners are filled in
    # a block at a time.
    if prusa_spectrum is not None:
        lines = [""] + [f'     <triangle v1="%d" v2="%d" v3="%d" slic3rpe:mmu_segmentation="{prusa_code(slot)}"/>\n'
                        for slot in range(1, len(palette) + 1)]
        prusa_version = 2 if len(slots) and int(slots.max()) >= 17 else 1
    else:
        lines = [""] + [f'     <triangle v1="%d" v2="%d" v3="%d" paint_color="{paint_code(slot)}"/>\n'
                        for slot in range(1, len(palette) + 1)]
        prusa_version = 0
    if not paint_all:
        lines[1] = '     <triangle v1="%d" v2="%d" v3="%d"/>\n'

    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)

    # Written beside the file and moved into place when it is whole. A save that fails
    # half-way (the disk fills, the drive is unplugged) would otherwise leave a broken
    # 3MF under the name the person chose, in place of the export that was there before.
    part = f"{path}.{os.getpid()}.part"
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=MODEL_LEVEL) as archive:
            archive.writestr("[Content_Types].xml", CONTENT_TYPES)
            archive.writestr("_rels/.rels", RELS)
            with archive.open("3D/3dmodel.model", "w", force_zip64=True) as out:
                writer = _Writer(out)
                put = writer.put
                try:
                    _write_model(put, name, vertices, faces, slots, lines, application, objects, prusa_version)
                except BaseException:
                    writer.close(failed=True)
                    raise
                writer.close()
            # Filament n is palette[n - 1], whatever the entries' own slot numbers say,
            # because that is how the paint codes above were assigned.
            saved = {
                "written_by": "Meshwright",
                "about": "Filament colours of this model's painted triangles, for Meshwright to read back.",
                "filaments": [{"slot": number, "hex": FC.rgb_to_hex(FC.hex_to_rgb(entry["hex"])),
                               "name": str(entry.get("name", ""))}
                              for number, entry in enumerate(palette, start=1)],
            }
            if mixed is not None:
                saved["mixed"] = mixed
            archive.writestr(PALETTE_ENTRY, json.dumps(saved, indent=1))
            if project_settings is not None:
                archive.writestr(PROJECT_SETTINGS, json.dumps(project_settings, indent=1))
            if prusa_spectrum is not None:
                archive.writestr(PRUSA_SPECTRUM, json.dumps(prusa_spectrum, indent=4))
        os.replace(part, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(part)
        raise
    painted = len(slots) if paint_all else int((slots != 1).sum())
    return {"filaments": len(palette), "painted_faces": painted}


def write_parts_3mf(parts, palette, path: str, name: str = "", mixed: dict | None = None,
                    project_settings: dict | None = None, application: str | None = None,
                    whole: tuple | None = None, tools: int = 0) -> dict:
    """
    Write one object made of `parts`, [{vertices (mm), faces, states, name, filament}], each
    triangle painted with its state (1-based, as in write_3mf with paint_all; 0 leaves it
    unpainted), as 3MF components. Optional `fuzzy` is a boolean mask of whole triangles,
    independent of filament paint. `Metadata/model_settings.config` names each part and gives
    it its `filament` (material_areas.write_3mf's form, which Bambu Studio and Orca Slicer
    read; without one, the state most of its triangles are painted, when that is a tool). `palette`, `mixed`, `project_settings` and `application` as in write_3mf (the
    full-colour skins export: tools, then mixes; `tools` how many of the palette's entries are
    filaments, the rest being mixes, which a part cannot be given as its own). `whole` (part, faces): that part's first
    faces are the model as it was, so Meshwright opens the file as that model again.
    """
    application = APPLICATION if application is None else str(application)
    if project_settings is not None and application.startswith("BambuStudio-"):
        raise ValueError("A 3MF with project settings must not say it was made by Bambu Studio.")
    if not parts:
        raise ValueError("There are no parts to write.")
    limit = MAX_PAINT_STATE if project_settings is not None else FC.MAX_FILAMENTS
    if len(palette) > limit:
        raise ValueError(f"A 3MF can hold at most {limit} filaments here; {len(palette)} were given.")
    for part in parts:
        s = np.asarray(part["states"])
        if "fuzzy" in part:
            mask = np.asarray(part["fuzzy"])
            if mask.dtype.kind != "b" or mask.shape != (len(part["faces"]),):
                raise ValueError("Fuzzy skin needs one boolean per face.")
        if len(s) != len(part["faces"]) or (len(s) and (s.min() < 0 or s.max() > len(palette))):
            raise ValueError("A face is painted with a filament that is not in the palette.")
    name = name or os.path.splitext(os.path.basename(path))[0] or "Model"
    lines = ['     <triangle v1="%d" v2="%d" v3="%d"/>\n'] + [
        f'     <triangle v1="%d" v2="%d" v3="%d" paint_color="{paint_code(slot)}"/>\n'
        for slot in range(1, len(palette) + 1)]
    # Bambu, Orca and Creality encode a whole enforcer triangle as a single
    # selector leaf (state 1, hex 4). Use a second table for marked faces.
    ordinary = len(lines)
    if any("fuzzy" in part for part in parts):
        lines += [line.replace('/>', ' paint_fuzzy_skin="4"/>') for line in lines]
    quoted = [quoteattr(str(p["name"])) for p in parts]
    top = len(parts) + 1
    main = [int(p["filament"]) if p.get("filament") else
            int(np.bincount(np.asarray(p["states"], dtype=np.int64)).argmax()) if len(p["states"]) else 1
            for p in parts]
    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    temporary = f"{path}.{os.getpid()}.part"
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, compresslevel=MODEL_LEVEL) as archive:
            archive.writestr("[Content_Types].xml", CONTENT_TYPES)
            archive.writestr("_rels/.rels", RELS)
            with archive.open("3D/3dmodel.model", "w", force_zip64=True) as out:
                writer = _Writer(out)
                put = writer.put
                try:
                    put('<?xml version="1.0" encoding="UTF-8"?>\n'
                        '<model unit="millimeter" xml:lang="en-US" '
                        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
                        'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">\n'
                        f' <metadata name="Application">{quoteattr(application)[1:-1]}</metadata>\n'
                        ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
                        f' <metadata name="Title">{quoteattr(name)[1:-1]}</metadata>\n'
                        ' <metadata name="Designer">Meshwright</metadata>\n'
                        ' <resources>\n')
                    for number, (part, title) in enumerate(zip(parts, quoted), start=1):
                        v = np.asarray(part["vertices"], dtype=np.float64)
                        f = np.asarray(part["faces"], dtype=np.int64)
                        s = np.asarray(part["states"], dtype=np.int64)
                        put(f'  <object id="{number}" name={title} type="model">\n   <mesh>\n    <vertices>\n')
                        for start in range(0, len(v), BLOCK):
                            put(_vertex_lines(v[start:start + BLOCK]))
                        put('    </vertices>\n    <triangles>\n')
                        for start in range(0, len(f), BLOCK):
                            block = f[start:start + BLOCK]
                            codes = s[start:start + BLOCK]
                            if "fuzzy" in part:
                                codes = codes + ordinary * np.asarray(part["fuzzy"])[start:start + BLOCK]
                            put("".join(map(lines.__getitem__, codes.tolist()))
                                % tuple(block.reshape(-1).tolist()))
                        put('    </triangles>\n   </mesh>\n  </object>\n')
                    put(f'  <object id="{top}" name={quoteattr(name)} type="model">\n   <components>\n'
                        + "".join(f'    <component objectid="{n}"/>\n' for n in range(1, top))
                        + '   </components>\n  </object>\n </resources>\n <build>\n'
                        f'  <item objectid="{top}" printable="1"/>\n </build>\n</model>\n')
                except BaseException:
                    writer.close(failed=True)
                    raise
                writer.close()
            # A part's own filament: its `filament`, else the state most of its triangles are
            # painted when that is a tool (only tools are given to parts here; the mixes stay paint).
            physical = [m if m <= (int(tools) or FC.MAX_FILAMENTS) else None for m in main]
            archive.writestr("Metadata/model_settings.config", (
                '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n'
                f'  <object id="{top}">\n    <metadata key="name" value={quoteattr(name)}/>\n'
                f'    <metadata key="extruder" value="{next((m for m in physical if m), 1)}"/>\n'
                + "".join(f'    <part id="{n}" subtype="normal_part">\n      <metadata key="name" value={title}/>\n'
                          + (f'      <metadata key="extruder" value="{m}"/>\n' if m else '')
                          + '    </part>\n'
                          for n, (title, m) in enumerate(zip(quoted, physical), start=1))
                + '  </object>\n</config>\n'))
            saved = {
                "written_by": "Meshwright",
                "about": "Filament colours of this model's painted triangles, for Meshwright to read back.",
                "filaments": [{"slot": number, "hex": FC.rgb_to_hex(FC.hex_to_rgb(entry["hex"])),
                               "name": str(entry.get("name", ""))}
                              for number, entry in enumerate(palette, start=1)],
                "whole": None if whole is None else {"part": int(whole[0]), "faces": int(whole[1]), "of": len(parts)},
            }
            if mixed is not None:
                saved["mixed"] = mixed
            archive.writestr(PALETTE_ENTRY, json.dumps(saved, indent=1))
            if project_settings is not None:
                archive.writestr(PROJECT_SETTINGS, json.dumps(project_settings, indent=1))
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temporary)
        raise
    return {"filaments": len(palette), "painted_faces": int(sum(len(p["faces"]) for p in parts)),
            "parts": len(parts)}


def write_obj(mesh, slots, palette, path: str) -> dict:
    """
    Write `mesh` as an OBJ with a colour on every vertex (`v x y z r g b`).

    Vertices on a boundary between two colours are written once per colour, so each
    triangle is one flat colour in the file rather than a blend toward its neighbour.
    """
    slots = np.asarray(slots, dtype=np.int64).reshape(-1)
    if len(slots) != len(mesh.faces):
        raise ValueError("There must be one filament number for every face.")
    vertices, faces, vertex_slots, _ = FC.split_vertices(mesh.vertices, mesh.faces, slots)
    rgb = np.zeros((len(palette) + 1, 3))
    for entry in palette:
        rgb[int(entry["slot"])] = FC.hex_to_rgb(entry["hex"]) / 255.0
    colour = rgb[vertex_slots]

    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as out:
        out.write("# Meshwright: vertex colours are the filament colours, one flat colour per face\n")
        for entry in palette:
            out.write(f"# filament {entry['slot']}: {entry['hex']} {entry['name']}\n")
        for start in range(0, len(vertices), BLOCK):
            x, y, z = (_number(vertices[start:start + BLOCK, axis]) for axis in range(3))
            r, g, b = (_number(colour[start:start + BLOCK, axis]) for axis in range(3))
            out.write("".join(f"v {a} {b_} {c} {d} {e} {f}\n"
                              for a, b_, c, d, e, f in zip(x, y, z, r, g, b)))
        for start in range(0, len(faces), BLOCK):
            out.write("".join(f"f {a} {b} {c}\n" for a, b, c in (faces[start:start + BLOCK] + 1).tolist()))
    return {"filaments": len(palette), "vertices": len(vertices)}


def point_colours(faces, count: int, corner_rgb) -> np.ndarray:
    """
    One colour per point, from a colour at each corner of each face ((F, 3, 3), 0 to 255).

    Of the colours its corners have, a point takes the one nearest their average: a colour
    the model really has, where a plain average would put a grey rim between two colours.
    """
    corner = np.asarray(faces, dtype=np.int64).reshape(-1)
    rgb = np.asarray(corner_rgb, dtype=np.float64).reshape(-1, 3)
    uses = np.maximum(np.bincount(corner, minlength=count), 1)
    mean = np.column_stack([np.bincount(corner, weights=rgb[:, k], minlength=count) / uses for k in range(3)])
    gap = ((rgb - mean[corner]) ** 2).sum(axis=1)
    least = np.full(count, np.inf)
    np.minimum.at(least, corner, gap)
    nearest = np.flatnonzero(gap <= least[corner])[::-1]        # reversed, so the first of equals is kept
    out = np.full((count, 3), 255, dtype=np.uint8)
    out[corner[nearest]] = rgb[nearest].astype(np.uint8)
    return out


def write_obj_points(mesh, point_rgb, path: str) -> dict:
    """
    Write `mesh` as one OBJ with a colour on every point (`v x y z r g b`), as Tripo's and
    Blender's are: no material file and no picture beside it to lose. Points are shared as in
    the model, so a closed model is closed in the file.
    """
    vertices, faces = np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces, dtype=np.int64) + 1
    rgb = np.asarray(point_rgb, dtype=np.float64) / 255.0
    if len(rgb) != len(vertices):
        raise ValueError("There must be one colour for every point.")
    # Six decimals of a millimetre; more for a model saved in metres, 0.15 units tall.
    size = float(np.ptp(vertices, axis=0).max()) if len(vertices) else 1.0
    places = 6 if size >= 1.0 or size <= 0 else min(12, 6 + int(np.ceil(-np.log10(size))))
    line = f"v %.{places}f %.{places}f %.{places}f %.4f %.4f %.4f\n"
    with open(path, "w", encoding="ascii", newline="\n") as out:
        out.write("# Meshwright: each point carries its colour (x y z red green blue)\n")
        for start in range(0, len(vertices), BLOCK):
            rows = np.column_stack([vertices[start:start + BLOCK], rgb[start:start + BLOCK]])
            out.write(line * len(rows) % tuple(rows.reshape(-1).tolist()))
        for start in range(0, len(faces), BLOCK):
            rows = faces[start:start + BLOCK]
            out.write("f %d %d %d\n" * len(rows) % tuple(rows.reshape(-1).tolist()))
    return {"vertices": len(vertices), "colours": int(len(np.unique(np.asarray(point_rgb), axis=0)))}


# --------------------------------------------------------------------------- STL
# STL has no colour in its specification. What it does have is two spare bytes after
# every triangle, and a convention (VisCAM, SolidView, MeshLab) for putting a 15-bit
# colour in them: bit 15 says "this is a colour", then five bits each of red, green
# and blue. Slicers ignore it, so this is not how a printer learns its filaments —
# 3MF is — but the file is a perfectly ordinary STL that still remembers its colours.
#
# Five bits a channel cannot hold a colour exactly, so the filament colours are also
# written, in full, into the 80-byte header nobody reads. Opening the file here snaps
# each triangle back to the exact colour it was saved with.
STL_MARK = "MESHWRIGHT COLOUR STL 1 "
_STL_RECORD = np.dtype([("normal", "<f4", 3), ("corners", "<f4", (3, 3)), ("colour", "<u2")])


def _stl_header(palette_rgb) -> bytes:
    text = STL_MARK
    if palette_rgb is not None and 0 < len(palette_rgb) <= FC.MAX_FILAMENTS:
        # Only whole colours: the header holds seven, and a colour cut to "ABC" would
        # read back as #AABBCC and pull other triangles to it. The rest keep their
        # five-bit colours, at most 7 of 255 off a channel.
        room = (80 - len(text) - len("pal=") + 1) // 7
        text += "pal=" + ",".join(FC.rgb_to_hex(c)[1:] for c in list(palette_rgb)[:room])
    return text.encode("ascii")[:80].ljust(80, b" ")


def lost_in_stl(triangles) -> np.ndarray:
    """
    Which triangles have no width left once an STL's shorter numbers have rounded them: two
    corners land on one place. Left in, the two either side of such an edge close up into a speck of
    their own, which other programs count as a separate body. Left out, the rest still meets.
    """
    t = np.asarray(triangles, dtype=np.float32)
    lost = np.zeros(len(t), dtype=bool)
    for i, j in ((0, 1), (1, 2), (2, 0)):
        lost |= (t[:, i] == t[:, j]).all(axis=1)
    return lost if not lost.all() else np.zeros(len(t), dtype=bool)


def write_stl(mesh, face_rgb, path: str, palette_rgb=None) -> dict:
    """
    Write `mesh` as a binary STL with one colour per triangle (`face_rgb`, (F, 3) uint8).

    `palette_rgb`, when the colours are a handful of filaments, is written into the
    header so that reading the file back gives those exact colours.
    """
    rgb = np.asarray(face_rgb, dtype=np.uint16).reshape(-1, 3)
    if len(rgb) != len(mesh.faces):
        raise ValueError("There must be one colour for every face.")
    records = np.zeros(len(rgb), dtype=_STL_RECORD)
    records["corners"] = np.asarray(mesh.triangles, dtype=np.float32)
    records["normal"] = np.asarray(mesh.face_normals, dtype=np.float32)
    records["colour"] = 0x8000 | ((rgb[:, 0] >> 3) << 10) | ((rgb[:, 1] >> 3) << 5) | (rgb[:, 2] >> 3)

    records = records[~lost_in_stl(records["corners"])]

    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    with open(path, "wb") as out:
        out.write(_stl_header(palette_rgb))
        out.write(np.uint32(len(records)).tobytes())
        for start in range(0, len(records), BLOCK):
            out.write(records[start:start + BLOCK].tobytes())
    return {"colours": int(len(np.unique(records["colour"])))}


def read_stl_colours(path: str):
    """
    The colour of every triangle of a binary STL, (F, 3) uint8 in file order, or None
    when the file carries none (most do not), is ASCII, or is not what it claims.
    """
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as source:
            header = source.read(80)
            count = int(np.frombuffer(source.read(4), dtype="<u4")[0])
            if count <= 0 or size != 84 + 50 * count:
                return None
            packed = np.fromfile(source, dtype=_STL_RECORD, count=count)["colour"]
    except (OSError, ValueError, IndexError):
        return None
    marked = (packed & 0x8000) != 0
    if not marked.all():
        return None                                   # some other program's use of the bytes
    five = np.column_stack([(packed >> 10) & 31, (packed >> 5) & 31, packed & 31]).astype(np.uint16)
    rgb = ((five << 3) | (five >> 2)).astype(np.uint8)          # 5 bits spread over 8

    text = header.decode("ascii", "ignore")
    if text.startswith(STL_MARK) and "pal=" in text:
        exact = []
        for h in text.split("pal=", 1)[1].split()[0].split(","):
            if len(h) == 6:                           # a cut-off entry (older files) is not a colour
                try:
                    exact.append(FC.hex_to_rgb("#" + h))
                except ValueError:
                    pass
        if exact:
            # A triangle snaps to a listed colour only when it was saved in that very
            # colour (same five bits); any other keeps its own. The first listed wins.
            exact = np.array(exact, dtype=np.uint8)
            e5 = exact.astype(np.int64) >> 3
            table = {int(c): e for c, e in zip(((e5[:, 0] << 10) | (e5[:, 1] << 5) | e5[:, 2])[::-1], exact[::-1])}
            face_code = (five[:, 0].astype(np.int64) << 10) | (five[:, 1].astype(np.int64) << 5) | five[:, 2]
            for c in np.unique(face_code):
                if int(c) in table:
                    rgb[face_code == c] = table[int(c)]
    if (rgb == rgb[0]).all():
        return None                                   # one flat colour is no colour information
    return rgb
