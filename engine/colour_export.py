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
import os
import zipfile
from xml.sax.saxutils import quoteattr

import numpy as np

from engine import filament_colours as FC

# Triangles are written in blocks so a five-million-face model streams into the
# archive instead of being built as one string of several hundred megabytes.
BLOCK = 200_000

CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
    ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
    ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
    '</Types>\n')

RELS = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
    ' <Relationship Target="/3D/3dmodel.model" Id="rel-1" '
    'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
    '</Relationships>\n')


def paint_code(slot: int) -> str:
    """
    Bambu Studio's code for "this whole triangle is filament `slot`" (1-based).

    The painter stores a small tree per triangle so that one can be split between
    colours; a triangle that is not split is a single leaf, and the leaf's state is
    packed into hex nibbles written back to front. Filaments 1 and 2 fit in one
    nibble ("4", "8"); from 3 upward the nibble is the escape value C followed by
    the filament number less three ("0C", "1C", ...). Checked by opening files
    written this way in Bambu Studio and saving them back out: the codes survive.
    """
    slot = int(slot)
    if slot < 1 or slot > FC.MAX_FILAMENTS:
        raise ValueError(f"filament {slot} is outside 1..{FC.MAX_FILAMENTS}")
    if slot < 3:
        return "4" if slot == 1 else "8"
    return f"{slot - 3:X}C"


def _number(values) -> list:
    """Coordinates as short text: six significant decimals is a hundredth of a micron."""
    return [f"{v + 0.0:.6f}".rstrip("0").rstrip(".").replace("-0", "0", 1) if abs(v) < 5e-7
            else f"{v:.6f}".rstrip("0").rstrip(".") for v in values]


def write_3mf(mesh, slots, palette, path: str, name: str = "") -> dict:
    """
    Write `mesh` as a 3MF whose triangles are painted with their filament.

    `slots` is one filament number per face, 1-based, matching `palette`. Filament 1
    is the object's own, so its triangles are left unpainted — which is how the
    slicers themselves write it, and keeps the file small on a model that is mostly
    one colour.

    The file deliberately says nothing about the printer or the spools. A 3MF that
    names its own filaments is treated by Bambu Studio as a project: it replaces the
    printer that is set up with an unnamed "customised preset" and asks whether its
    G-code is safe — for a file that contains none. Written this way the model
    simply arrives, centred on whatever printer is selected, painted with that
    printer's filaments 1, 2, 3... in the order of the palette. Which colour goes in
    which position is for Meshwright to say and for the spools to decide: the
    slicer's own "Sync" reads the real colours off the machine anyway.
    """
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    slots = np.asarray(slots, dtype=np.int64).reshape(-1)
    if len(slots) != len(faces):
        raise ValueError("There must be one filament number for every face.")
    if not len(palette):
        raise ValueError("There are no filament colours to write.")
    if len(slots) and (slots.min() < 1 or slots.max() > len(palette)):
        raise ValueError("A face is painted with a filament that is not in the palette.")
    name = name or os.path.splitext(os.path.basename(path))[0]
    codes = [""] + [paint_code(slot) for slot in range(1, len(palette) + 1)]

    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr("[Content_Types].xml", CONTENT_TYPES)
        archive.writestr("_rels/.rels", RELS)
        with archive.open("3D/3dmodel.model", "w", force_zip64=True) as out:
            def put(text):
                out.write(text.encode("utf-8"))

            put('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<model unit="millimeter" xml:lang="en-US" '
                'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
                'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">\n'
                # The "BambuStudio-" prefix is what makes the slicer read paint_color
                # as its own painting rather than ignore an attribute it does not know.
                ' <metadata name="Application">BambuStudio-01.10.00.00</metadata>\n'
                ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
                f' <metadata name="Title">{quoteattr(name)[1:-1]}</metadata>\n'
                ' <metadata name="Designer">Meshwright</metadata>\n'
                f' <resources>\n  <object id="1" name={quoteattr(name)} type="model">\n   <mesh>\n    <vertices>\n')
            for start in range(0, len(vertices), BLOCK):
                block = vertices[start:start + BLOCK]
                x, y, z = (_number(block[:, axis]) for axis in range(3))
                put("".join(f'     <vertex x="{a}" y="{b}" z="{c}"/>\n' for a, b, c in zip(x, y, z)))
            put('    </vertices>\n    <triangles>\n')
            for start in range(0, len(faces), BLOCK):
                block = faces[start:start + BLOCK].tolist()
                paint = slots[start:start + BLOCK].tolist()
                put("".join(
                    f'     <triangle v1="{a}" v2="{b}" v3="{c}"/>\n' if slot == 1 else
                    f'     <triangle v1="{a}" v2="{b}" v3="{c}" paint_color="{codes[slot]}"/>\n'
                    for (a, b, c), slot in zip(block, paint)))
            put('    </triangles>\n   </mesh>\n  </object>\n </resources>\n'
                ' <build>\n  <item objectid="1" printable="1"/>\n </build>\n</model>\n')
    return {"filaments": len(palette), "painted_faces": int((slots != 1).sum())}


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
