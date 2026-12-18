"""
Reading a 3MF: its triangles, where each one stands, and the colour of each.

trimesh reads a 3MF's geometry and drops everything else, so a model painted in
Bambu Studio, or saved with colours by a CAD program, opened here grey. A 3MF can
carry colour in several places, depending on what wrote it:

* The core specification's `<basematerials>`: a list of materials, each with a
  `displaycolor`, chosen per triangle by `pid`/`p1`, or for a whole object by the
  object's own `pid`/`pindex`.
* The Materials extension's `<m:colorgroup>`: plain colours, chosen per corner by
  `p1`/`p2`/`p3`. A corner colour is not a filament, so each triangle takes one.
* Slicer projects. Bambu Studio, Orca Slicer and Creality Print share one format,
  which inherited its painting from PrusaSlicer: a filament per triangle
  (`paint_color`, or PrusaSlicer's `slic3rpe:mmu_segmentation`), a filament per
  object or part in `Metadata/model_settings.config`, and the spool colours in
  `Metadata/project_settings.config`.

The geometry is read here too, rather than taken from trimesh and matched up
afterwards, because there is nothing to match on: trimesh reassembles the build in
an order of its own, and the only way to be sure colour i belongs to triangle i is
to have put both there. That makes this the geometry reader for every 3MF, coloured
or not, so it has to agree with what trimesh produced — the same triangles, placed
by the same build items and component transforms — and it must not be slower.
tests/test_threemf.py holds it to both.

It is quicker, by a wide margin. trimesh builds an XML element for every vertex and
every triangle; a five-million-face file is ten million Python objects. Here the
document's small structure (objects, components, materials, the build) goes through
a real XML parser with the mesh bodies cut out of it, and the bodies themselves are
read with one regular-expression pass per block straight into numpy. Each pass is
checked against a plain count of the tags it should have found, so a file written
in an unexpected way is noticed rather than misread: the slower, attribute-order-
blind pass runs instead, and if even that disagrees the caller falls back to trimesh.

One deliberate difference: trimesh reads *every* mesh in a referenced
`3D/Objects/*.model` file into whichever object referred to it, so a Bambu object
made of two parts arrives with both parts twice. Here a component gets the object it
names and nothing else, as the Production extension says.
"""
import json
import re
import zipfile
from dataclasses import dataclass

import numpy as np

from engine import filament_colours as FC

# A block of vertices or triangles is read in pieces of about this size, so the
# Python lists a regular expression returns never hold more than a few hundred
# thousand rows at once. Peak memory is then the document plus its arrays, not the
# document plus a list entry for every number in it.
CHUNK = 32 * 1024 * 1024

# Colour for a triangle the file leaves without one while others have one: a core
# 3MF triangle with no material, or a textured one (a texture is not read here). A
# plain mid grey says "no colour given" without pretending to be one of the model's.
NO_COLOUR = "#B4B4B4"

# Filament colours for a painted file that never says what its spools are — older
# Meshwright exports, or a model saved without its project settings. They are not
# anyone's real filaments; they are chosen to be told apart at a glance, so that the
# painted regions show and each keeps its own colour. Filament 1 is light, because
# it is the object's own filament and usually most of the model.
STAND_IN_FILAMENTS = (
    "#E6E6E6", FC.PRIMARY["red"], FC.PRIMARY["blue"], FC.PRIMARY["yellow"],
    FC.PRIMARY["green"], FC.PRIMARY["orange"], FC.PRIMARY["purple"], FC.PRIMARY["cyan"],
    FC.PRIMARY["black"], FC.PRIMARY["pink"], FC.PRIMARY["brown"], FC.PRIMARY["grey"],
    "#0B3D91", "#9FE2A9", "#C9A0DC", "#FFB38A",
)

_SPACE = b" \t\r\n"
_ROOT_TAG = re.compile(rb"<(?:([A-Za-z_][\w.-]*):)?model[\s>/]")
# Per-triangle attributes that can carry colour, as they are written in the file.
# `slic3rpe:` is the prefix PrusaSlicer declares for its own namespace; every file
# it writes uses it, and a regular expression cannot resolve prefixes.
_TRIANGLE_EXTRAS = (b"pid", b"p1", b"p2", b"p3", b"paint_color", b"slic3rpe:mmu_segmentation")


class Unsupported(Exception):
    """The file is laid out in a way this reader does not follow; trimesh reads it instead."""


@dataclass
class Read3mf:
    vertices: np.ndarray          # (V, 3) float64, already placed by the build
    faces: np.ndarray             # (F, 3) int64
    face_rgb: np.ndarray | None   # (F, 3) uint8, or None when the file has no colour worth the name
    note: str | None              # what the colours are and where they came from, for the log


# --------------------------------------------------------------------------- archive
def _xml_parser():
    from lxml import etree
    # A 3MF is a file from anywhere. Nothing it says is fetched or expanded.
    return etree.XMLParser(huge_tree=True, resolve_entities=False, no_network=True,
                           remove_comments=True, remove_pis=True)


class _Archive:
    """The zip, with names looked up the way OPC means them: no leading slash, any case."""

    def __init__(self, path):
        self.zip = zipfile.ZipFile(path)
        self.names = {}
        for info in self.zip.infolist():
            self.names.setdefault(info.filename.lstrip("/").lower(), info.filename)

    def find(self, name):
        return self.names.get(str(name).replace("\\", "/").lstrip("/").lower())

    def read(self, name):
        real = self.find(name)
        return None if real is None else self.zip.read(real)

    def close(self):
        self.zip.close()


def _root_model(archive) -> str:
    """The part the package says is its model; failing that, where every 3MF keeps it."""
    from lxml import etree
    rels = archive.read("_rels/.rels")
    if rels:
        try:
            for rel in etree.fromstring(rels, _xml_parser()).iter("{*}Relationship"):
                if rel.get("Type", "").rstrip("/").endswith("/3dmodel"):
                    found = archive.find(rel.get("Target", ""))
                    if found:
                        return found
        except etree.XMLSyntaxError:
            pass
    for low, real in archive.names.items():
        if "3d/3dmodel.model" in low:
            return real
    raise Unsupported("the package has no 3D model part")


# --------------------------------------------------------------------------- mesh bodies
def _chunks(data, start, end, size=CHUNK):
    """[start, end) cut into pieces of about `size` bytes, each one beginning at a tag."""
    while start < end:
        stop = end if end - start <= size else data.find(b"<", start + size, end)
        if stop < 0:
            stop = end
        yield start, stop
        start = stop


def _block(data, start, end, prefix, name):
    """(first, last) byte of the content of the `name` element inside [start, end), or None."""
    at = data.find(b"<" + prefix + name, start, end)
    if at < 0:
        return None
    head = data.find(b">", at, end)
    if head < 0:
        raise Unsupported(f"an unfinished <{name.decode()}> tag")
    if data[head - 1] == 0x2F:                        # <triangles/>: present and empty
        return head + 1, head + 1
    stop = data.find(b"</" + prefix + name + b">", head, end)
    if stop < 0:
        raise Unsupported(f"<{name.decode()}> is never closed")
    return head + 1, stop


def _rows(data, start, end, tag, names, dtype):
    """
    The numeric attributes `names` of every `tag` element in [start, end), as an
    (n, len(names)) array.

    Every writer seen in practice puts them in order and in double quotes, and a
    single pass that relies on it is quick. Its row count is checked against a plain
    count of the tag, chunk by chunk; on any disagreement the whole block is read
    again one attribute at a time, which does not care about order or quoting. If
    that disagrees too the file is not what it seems and is left to trimesh.
    """
    ordered = re.compile(re.escape(tag) + rb"\s+"
                         + rb"\s+".join(re.escape(n) + rb'\s*=\s*"([^"]*)"' for n in names)
                         + rb"[^>]*>")
    pieces = []
    for lo, hi in _chunks(data, start, end):
        found = ordered.findall(data, lo, hi)
        if len(found) != data.count(tag, lo, hi):
            break
        if found:
            pieces.append(np.array(found, dtype=np.bytes_).astype(dtype))
    else:
        return np.concatenate(pieces) if pieces else np.zeros((0, len(names)), dtype=dtype)

    columns = []
    for name in names:
        single = re.compile(rb"\s" + re.escape(name) + rb"""\s*=\s*["']([^"']*)["']""")
        parts = []
        for lo, hi in _chunks(data, start, end):
            found = single.findall(data, lo, hi)
            if len(found) != data.count(tag, lo, hi):
                raise Unsupported(f"some <{tag[1:].decode()}> elements lack '{name.decode()}'")
            parts.append(np.array(found, dtype=np.bytes_).astype(dtype) if found
                         else np.zeros(0, dtype=dtype))
        columns.append(np.concatenate(parts))
    return np.column_stack(columns)


def _extras(data, start, end, tag, count):
    """
    The colour-bearing attributes of every triangle, each as (code per triangle,
    distinct values). Code 0 is "not given". Kept as text here: what the values mean
    is the colour reader's business, and a nonsensical one must cost the colours,
    not the model.

    A file with no colour pays next to nothing for this. Three '=' per triangle means
    v1, v2 and v3 and nothing else, and counting one byte is the quickest question
    there is to ask of a few hundred megabytes; only when there is more does each
    attribute get looked for by name.
    """
    out = {}
    if data.count(b"=", start, end) == 3 * count:
        return out
    for name in _TRIANGLE_EXTRAS:
        if data.find(name, start, end) < 0:
            continue
        optional = re.compile(re.escape(tag) + rb"(?=[\s/>])(?:[^>]*?\s" + re.escape(name)
                              + rb"""\s*=\s*["']([^"']*)["'])?""")
        table = {b"": 0}
        codes = []
        for lo, hi in _chunks(data, start, end):
            found = optional.findall(data, lo, hi)
            codes.append(np.fromiter((table.setdefault(v, len(table)) for v in found),
                                     dtype=np.int32, count=len(found)))
        codes = np.concatenate(codes) if codes else np.zeros(0, dtype=np.int32)
        if len(codes) != count:
            raise Unsupported("the triangles could not be matched to their attributes")
        if len(table) > 1:
            out[name.decode()] = (codes, list(table))
    return out


@dataclass
class _Mesh:
    vertices: np.ndarray
    faces: np.ndarray
    extras: dict


def _read_mesh(data, start, end, prefix):
    # A commented-out triangle would be counted and matched just like a real one, and
    # an XML parser would skip it. No writer puts comments in a mesh; if one does,
    # trimesh reads that file.
    if data.find(b"<!--", start, end) >= 0:
        raise Unsupported("a mesh with comments inside it")
    vertices_at = _block(data, start, end, prefix, b"vertices")
    triangles_at = _block(data, start, end, prefix, b"triangles")
    if vertices_at is None or triangles_at is None:
        return None
    vertices = _rows(data, *vertices_at, b"<" + prefix + b"vertex", (b"x", b"y", b"z"), np.float64)
    tag = b"<" + prefix + b"triangle"
    faces = _rows(data, *triangles_at, tag, (b"v1", b"v2", b"v3"), np.int64)
    if len(faces) and (faces.min() < 0 or faces.max() >= len(vertices)):
        raise Unsupported("a triangle names a corner that is not in the file")
    return _Mesh(vertices, faces, _extras(data, *triangles_at, tag, len(faces)) if len(faces) else {})


# --------------------------------------------------------------------------- structure
@dataclass
class _Object:
    id: str
    mesh: _Mesh | None
    components: list           # [(object id, part path or None, 4x4)]
    pid: str | None
    pindex: str | None
    name: str | None = None    # what the file calls it, shown when choosing which objects to open


class _Part:
    """One model file of the package: its objects, its colour groups, its build."""

    def __init__(self):
        self.objects = {}
        self.groups = {}           # id -> (kind, (n, 3) uint8, (n,) bool usable)
        self.build = []            # [(object id, part path or None, 4x4)]


def _transform(text) -> np.ndarray:
    """A 3MF transform — twelve numbers, row-vector order — as a 4x4 matrix for column vectors."""
    matrix = np.eye(4, dtype=np.float64)
    if text is not None:
        values = np.array(str(text).split(), dtype=np.float64)
        if values.shape != (12,) or not np.isfinite(values).all():
            raise Unsupported(f"a transform that is not twelve numbers: {text!r}")
        matrix[:3, :4] = values.reshape(4, 3).T
    return matrix


def _path_of(element):
    """The Production extension's p:path on a component or item, if it has one."""
    for key, value in element.attrib.items():
        if key == "path" or key.endswith("}path"):
            return value
    return None


def _colour(text):
    """'#RRGGBB' or '#RRGGBBAA' as RGB, or None when it is neither."""
    value = str(text or "").strip().lstrip("#")
    if len(value) not in (6, 8):
        return None
    try:
        return [int(value[i:i + 2], 16) for i in (0, 2, 4)]
    except ValueError:
        return None


def _group(entries, attribute):
    colours = [_colour(e.get(attribute)) for e in entries]
    rgb = np.array([c or (0, 0, 0) for c in colours], dtype=np.uint8).reshape(-1, 3)
    return rgb, np.array([c is not None for c in colours], dtype=bool)


def _read_part(data: bytes) -> _Part:
    from lxml import etree

    head = _ROOT_TAG.search(data, 0, min(len(data), 1 << 20))
    if head is None:
        raise Unsupported("no <model> element at the top of the file")
    prefix = (head.group(1) + b":") if head.group(1) else b""

    # Cut every mesh body out, keeping its opening and closing tags, so that what
    # the XML parser sees is the document's structure and nothing else.
    opening, closing = b"<" + prefix + b"mesh", b"</" + prefix + b"mesh>"
    pieces, spans, pos = [], [], 0
    while True:
        at = data.find(opening, pos)
        if at < 0:
            break
        after = data[at + len(opening):at + len(opening) + 1]
        if after not in (b">", b"/") and after not in _SPACE:
            pieces.append(data[pos:at + len(opening)])        # some other element, <meshfoo
            pos = at + len(opening)
            continue
        head_end = data.find(b">", at)
        if head_end < 0:
            raise Unsupported("an unfinished <mesh> tag")
        if data[head_end - 1] == 0x2F:
            pieces.append(data[pos:head_end + 1])
            spans.append((head_end + 1, head_end + 1))
            pos = head_end + 1
            continue
        stop = data.find(closing, head_end)
        if stop < 0:
            raise Unsupported("a <mesh> that is never closed")
        pieces.append(data[pos:head_end + 1])
        spans.append((head_end + 1, stop))
        pos = stop
    pieces.append(data[pos:])

    try:
        root = etree.fromstring(b"".join(pieces), _xml_parser())
    except etree.XMLSyntaxError as why:
        raise Unsupported(f"the model description is not well-formed XML ({why})") from None
    core = etree.QName(root).namespace
    if etree.QName(root).localname != "model" or (root.prefix or "") != prefix.decode().rstrip(":"):
        raise Unsupported("the top element is not the model it appeared to be")

    def q(name):
        return f"{{{core}}}{name}" if core else name

    meshes = list(root.iter(q("mesh")))
    if len(meshes) != len(spans) or any(len(m) for m in meshes):
        raise Unsupported("the meshes could not be told apart from the rest of the document")
    body = {element: span for element, span in zip(meshes, spans)}

    part = _Part()
    resources = root.find(q("resources"))
    for element in (resources if resources is not None else ()):
        if not isinstance(element.tag, str):
            continue
        kind = etree.QName(element).localname
        key = element.get("id")
        if kind == "object":
            if key is None:
                continue
            mesh_element = element.find(q("mesh"))
            mesh = None
            if mesh_element is not None:
                mesh = _read_mesh(data, *body[mesh_element], prefix)
            components = []
            holder = element.find(q("components"))
            for component in (holder if holder is not None else ()):
                if isinstance(component.tag, str) and etree.QName(component).localname == "component":
                    components.append((component.get("objectid"), _path_of(component),
                                       _transform(component.get("transform"))))
            part.objects[key] = _Object(key, mesh, components, element.get("pid"), element.get("pindex"),
                                        element.get("name"))
        elif key is not None and kind == "basematerials":
            part.groups[key] = ("base",) + _group([e for e in element if isinstance(e.tag, str)], "displaycolor")
        elif key is not None and kind == "colorgroup":
            part.groups[key] = ("colour",) + _group([e for e in element if isinstance(e.tag, str)], "color")
        elif key is not None:
            # Textures, composites, multi-properties: a triangle that points at one of
            # these has a property, but not a colour that can be read off directly.
            part.groups[key] = ("other", None, None)

    build = root.find(q("build"))
    for item in (build if build is not None else ()):
        if isinstance(item.tag, str) and etree.QName(item).localname == "item":
            part.build.append((item.get("objectid"), _path_of(item), _transform(item.get("transform"))))
    return part


# --------------------------------------------------------------------------- painting
# How a split triangle's children divide its area, in the order they are stored.
# PrusaSlicer's TriangleSelector::split_triangle cuts one side (two halves), two
# sides (a corner quarter, a quarter and a half) or three (four quarters), and
# serialize() writes the children last first; Bambu Studio and Orca Slicer inherited
# both unchanged.
_CHILD_SHARES = {1: (0.5, 0.5), 2: (0.5, 0.25, 0.25), 3: (0.25, 0.25, 0.25, 0.25)}


def paint_state(code, prusa: bool = False) -> int:
    """
    The filament a painted triangle is printed in: 0 for "not painted" (it takes its
    object's filament), otherwise the 1-based filament number. The inverse of
    colour_export.paint_code for a triangle painted whole.

    The code is a little tree written as hex nibbles, back to front. Each node's
    first nibble holds, in its low two bits, how many sides were split (0 for a leaf);
    a leaf keeps its state in the high two bits, with 3 meaning "the next nibble plus
    three" (each F before it adding fifteen), and a split node is followed by its
    children.

    `prusa`: the code is PrusaSlicer's (`slic3rpe:mmu_segmentation`), which agrees with
    Bambu's up to filament 16 and then goes its own way: after the escape C, a nibble
    of E is followed by the low and high nibbles of the filament less 17 ("00EC" is 17,
    "01EC" 18, "0FEC" 32), where Bambu counts on with F nibbles (17 "EC", 18 "0FC").

    A triangle split between colours is still one face here, so it takes the colour
    covering most of its area, the children's shares following the split. On a tie
    the first one stored wins. What is lost is where the boundary ran inside that one
    triangle: here it follows the triangle's edges instead of the brush stroke.
    """
    text = code.decode("ascii") if isinstance(code, (bytes, bytearray)) else str(code)
    nibbles = [int(ch, 16) for ch in reversed(text.strip())]
    if not nibbles:
        return 0
    at = 0
    weight = {}

    def take():
        nonlocal at
        if at >= len(nibbles):
            raise ValueError(f"paint code {text!r} ends too soon")
        at += 1
        return nibbles[at - 1]

    def node(share, depth):
        if depth > 32:
            raise ValueError(f"paint code {text!r} is nested too deeply")
        first = take()
        split = first & 0b11
        if split:
            for part in _CHILD_SHARES[split]:
                node(share * part, depth + 1)
            return
        state = first >> 2
        if state == 3:
            # The next nibble plus three; a nibble of F means fifteen more and read on
            # (filament 18 is "0FC", 32 is "EFC").
            more = take()
            if prusa and more == 0xE:
                low = take()
                state = 17 + low + 16 * take()
                weight[state] = weight.get(state, 0.0) + share
                return
            while more == 0xF:
                state += 15
                more = take()
            state += more
        weight[state] = weight.get(state, 0.0) + share

    node(1.0, 0)
    return max(weight, key=weight.get)


def _column(extras, name, decode):
    """One of _extras' columns as one integer per triangle, or None if absent."""
    if name not in extras:
        return None
    codes, table = extras[name]
    values = np.array([-1 if not v else decode(v) for v in table], dtype=np.int64)
    return values[codes]


def _index(value):
    number = int(value)
    if number < 0:
        raise ValueError(f"a negative property index: {number}")
    return number


# --------------------------------------------------------------------------- slicer settings
def _int_or_none(value):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None       # 0 means "the object's own"


def _project_names(archive) -> dict:
    """{object id: name} from a slicer project, which keeps the names out of the model."""
    from lxml import etree
    text = archive.read("Metadata/model_settings.config")
    if not text:
        return {}
    names = {}
    try:
        for obj in etree.fromstring(text, _xml_parser()).iter("object"):
            for meta in obj.findall("metadata"):
                if meta.get("key") == "name" and (meta.get("value") or "").strip():
                    names[obj.get("id")] = meta.get("value").strip()
                    break
    except etree.XMLSyntaxError:
        pass
    return names


def _slicer_settings(archive):
    """
    What a slicer project says about filaments: ({object id: filament},
    {(object id, part id): filament}, {object id: [(first, last, filament)]},
    [spool colours]). Everything is optional, and an unreadable file is skipped.
    """
    from lxml import etree
    objects, parts, ranges, palette = {}, {}, {}, []

    def extruder(element):
        for meta in element.findall("metadata"):
            if meta.get("key") == "extruder":
                return _int_or_none(meta.get("value"))
        return None

    # Bambu Studio, Orca Slicer, Creality Print: objects hold parts, and a part is a
    # component of the object in the model, named by the component's object id.
    text = archive.read("Metadata/model_settings.config")
    if text:
        try:
            for obj in etree.fromstring(text, _xml_parser()).iter("object"):
                key = obj.get("id")
                if extruder(obj):
                    objects[key] = extruder(obj)
                for piece in obj.findall("part"):
                    if extruder(piece):
                        parts[(key, piece.get("id"))] = extruder(piece)
        except etree.XMLSyntaxError:
            pass

    # PrusaSlicer: one mesh per object, its volumes being ranges of its triangles.
    text = archive.read("Metadata/Slic3r_PE_model.config")
    if text:
        try:
            for obj in etree.fromstring(text, _xml_parser()).iter("object"):
                key = obj.get("id")
                if extruder(obj):
                    objects[key] = extruder(obj)
                for volume in obj.findall("volume"):
                    try:
                        first, last = int(volume.get("firstid")), int(volume.get("lastid"))
                    except (TypeError, ValueError):
                        continue
                    if extruder(volume):
                        ranges.setdefault(key, []).append((first, last, extruder(volume)))
        except etree.XMLSyntaxError:
            pass

    text = archive.read("Metadata/project_settings.config")
    if text:
        try:
            settings = json.loads(text.decode("utf-8", "replace"))
            listed = settings.get("filament_colour") if isinstance(settings, dict) else None
            if isinstance(listed, str):
                listed = listed.split(";")
            palette = [_colour(c) for c in (listed or [])]
        except ValueError:
            palette = []
    if not any(palette):
        text = archive.read("Metadata/Slic3r_PE.config")
        if text:
            found = {}
            for line in text.decode("utf-8", "replace").splitlines():
                match = re.match(r"\s*;\s*(extruder_colour|filament_colour)\s*=\s*(.*)$", line)
                if match:
                    # Entries are quoted one by one where they need it: `"";#FFFF00`.
                    found[match.group(1)] = [_colour(c.strip().strip('"'))
                                             for c in match.group(2).strip().split(";")]
            # PrusaSlicer shows the extruder's colour where one is set, else the filament's.
            own, spool = found.get("extruder_colour", []), found.get("filament_colour", [])
            palette = [(own[i] if i < len(own) else None) or (spool[i] if i < len(spool) else None)
                       for i in range(max(len(own), len(spool)))]
    origin = "project"
    if not any(palette):
        # Meshwright's own export: the palette is in a file no slicer reads, because
        # one that names its filaments is opened as a project. See colour_export.
        palette, origin = _meshwright_palette(archive), "meshwright"
    elif archive.read(_palette_entry()):
        # Meshwright's full-colour export names its physical filaments in the project
        # settings (Bambu Studio needs them there) and paints mixes as the states after
        # them, which only its own palette file gives a colour.
        own = _meshwright_palette(archive)
        palette = list(palette) + [None] * max(0, len(own) - len(palette))
        palette = [mine if mine is not None else (own[i] if i < len(own) else None)
                   for i, mine in enumerate(palette)]
    return objects, parts, ranges, palette, (origin if any(palette) else None)


def _palette_entry() -> str:
    from engine.colour_export import PALETTE_ENTRY
    return PALETTE_ENTRY


def _whole_model(archive, count: int):
    """In skins Meshwright saved (material_areas.write_3mf), `count` meshes in all: (the part
    whose first triangles are the model's own, how many). None for any other file."""
    try:
        said = json.loads((archive.read(_palette_entry()) or b"{}").decode("utf-8", "replace")).get("whole")
        part, faces = int(said["part"]), int(said["faces"])
        return (part, faces) if int(said["of"]) == count and 0 <= part < count else None
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError):
        return None


def _matched_backing(archive) -> bool:
    """Whether this is Full colour Meshwright saved with white or black under each colour
    (colour_export.write_parts_3mf): the model's surface is its painted triangles, and the
    unpainted ones are the cut between the white and the black part, inside it."""
    try:
        said = json.loads((archive.read(_palette_entry()) or b"{}").decode("utf-8", "replace"))
        return bool((said.get("mixed") or {}).get("skins"))
    except (ValueError, TypeError, AttributeError, RecursionError):
        return False


def full_colour_saved(path: str) -> dict | None:
    """
    What Meshwright's own full-colour 3MF says of its mixes ({"mixed", "filaments"} from
    its palette file), when it was saved as mixed filaments or PrusaSlicer's mixed
    extruders: every triangle painted whole in one mix, so the paint can be had back.
    None for any other file (layer bands and patches cut the model up).
    """
    try:
        archive = _Archive(path)
    except (OSError, zipfile.BadZipFile):
        return None
    try:
        said = json.loads((archive.read(_palette_entry()) or b"{}").decode("utf-8", "replace"))
        mixed = said.get("mixed") if isinstance(said, dict) else None
        if not isinstance(mixed, dict) or mixed.get("mode") != "full" or mixed.get("method") not in ("mixed", "prusa"):
            return None
        if not isinstance(mixed.get("recipes"), list) or not isinstance(said.get("filaments"), list):
            return None
        return {"mixed": mixed, "filaments": said["filaments"]}
    except (ValueError, TypeError, AttributeError, RecursionError):
        return None
    finally:
        archive.close()


def _meshwright_palette(archive) -> list:
    """The filament colours Meshwright kept in its own palette file, by number, or []."""
    text = archive.read(_palette_entry())
    if not text:
        return []
    try:
        saved = json.loads(text.decode("utf-8", "replace"))
        entries = sorted(saved.get("filaments", []), key=lambda e: int(e.get("slot", 0)))
        palette = [None] * max([int(e.get("slot", 0)) for e in entries] + [0])
        for entry in entries:
            if int(entry.get("slot", 0)) >= 1:
                palette[int(entry["slot"]) - 1] = _colour(entry.get("hex"))
        return palette
    except (ValueError, TypeError, AttributeError, OverflowError, RecursionError):
        return []


# --------------------------------------------------------------------------- reading
def _instances(archive, root_name, items=None):
    """
    Every placed mesh in build order: (part name, object, 4x4 placement, build object id).

    A build item places an object; an object with components places those, each with
    its own transform on top, and a component may live in another model file of the
    package. Parts are read once each, however often they are used.

    `items`, when given a list, receives one (label, first, end) per build item: the
    name it is chosen by and the slice of the placed meshes it put there.
    """
    parts = {}

    def part(name):
        if name not in parts:
            data = archive.read(name)
            if data is None:
                raise Unsupported(f"the model refers to '{name}', which is not in the file")
            parts[name] = _read_part(data)
        return parts[name]

    placed = []

    def visit(name, key, matrix, build_id, depth):
        if depth > 32:
            raise Unsupported("components refer to each other in a loop")
        obj = part(name).objects.get(key)
        if obj is None:
            return                                  # trimesh skips an undefined object too
        if obj.mesh is not None and len(obj.mesh.faces):
            placed.append((name, obj, matrix, build_id))
        for child, path, transform in obj.components:
            child_part = archive.find(path) if path else name
            if child_part is None:
                raise Unsupported(f"a component refers to '{path}', which is not in the file")
            visit(child_part, child, matrix @ transform, build_id, depth + 1)

    seen_labels = {}
    project_names = _project_names(archive) if items is not None else {}
    for key, path, transform in part(root_name).build:
        start = archive.find(path) if path else root_name
        if start is None:
            raise Unsupported(f"a build item refers to '{path}', which is not in the file")
        first = len(placed)
        visit(start, key, transform, key, 0)
        if items is not None:
            obj = part(start).objects.get(key)
            label = ((obj.name if obj is not None and obj.name else None)
                     or project_names.get(key) or f"object {key}")
            # Two build items may place the same object, or two objects share a name;
            # each still has to be choosable on its own.
            seen_labels[label] = seen_labels.get(label, 0) + 1
            if seen_labels[label] > 1:
                label = f"{label} ({seen_labels[label]})"
            items.append((label, first, len(placed)))
    return placed, parts


def list_objects(path: str) -> list[dict]:
    """
    The objects a 3MF's build places, as the "choose what to open" list shows them:
    one per build item, with its name, triangle count and size in millimetres.

    Counted from what `read` would put there, so the numbers match the model that
    opens. Raises like `read` when the file cannot be followed here.
    """
    archive = _Archive(path)
    try:
        items = []
        placed, _ = _instances(archive, _root_model(archive), items)
        out = []
        for label, first, end in items:
            here = placed[first:end]
            faces = sum(len(obj.mesh.faces) for _, obj, _, _ in here)
            if not faces:
                continue
            points = np.concatenate([obj.mesh.vertices @ m[:3, :3].T + m[:3, 3] for _, obj, m, _ in here])
            size = points.max(axis=0) - points.min(axis=0)
            out.append({"name": label, "faces": int(faces), "size": [round(float(v), 4) for v in size]})
        return out
    finally:
        archive.close()


def _material_colours(part, obj):
    """(F, 3) colours and (F,) known mask from the core and Materials extension properties."""
    faces = len(obj.mesh.faces)
    extras = obj.mesh.extras
    rgb = np.zeros((faces, 3), dtype=np.uint8)
    known = np.zeros(faces, dtype=bool)
    pid = _column(extras, "pid", lambda v: int(v))
    p1 = _column(extras, "p1", _index)
    p2 = _column(extras, "p2", _index)
    p3 = _column(extras, "p3", _index)

    default_pid = int(obj.pid) if obj.pid not in (None, "") else -1
    default_index = _index(obj.pindex) if obj.pindex not in (None, "") else 0
    group_of = np.full(faces, default_pid, dtype=np.int64) if pid is None else \
        np.where(pid >= 0, pid, default_pid)
    first = np.full(faces, default_index, dtype=np.int64) if p1 is None else \
        np.where(p1 >= 0, p1, default_index)
    second = first if p2 is None else np.where(p2 >= 0, p2, first)
    third = first if p3 is None else np.where(p3 >= 0, p3, first)

    for group_id in np.unique(group_of):
        if group_id < 0:
            continue
        kind, table, usable = part.groups.get(str(int(group_id)), (None, None, None))
        if table is None or not len(table):
            continue
        here = np.flatnonzero(group_of == group_id)
        if kind == "base":
            # A material is one thing for the whole triangle; p2 and p3 mean nothing to it.
            pick = first[here]
            fine = (pick < len(table))
            fine[fine] &= usable[pick[fine]]
            rgb[here[fine]] = table[pick[fine]]
            known[here[fine]] = True
        else:
            corners = np.stack([first[here], second[here], third[here]], axis=1)
            fine = (corners < len(table)).all(axis=1)
            fine[fine] &= usable[corners[fine]].all(axis=1)
            if fine.any():
                # One colour per triangle, the corner most like the other two, never
                # a blend: a blend is a colour that appears nowhere on the model.
                rgb[here[fine]] = FC._medoid(table[corners[fine]])
                known[here[fine]] = True
    return rgb, known


def _filaments(obj, build_id, settings):
    """(F,) filament number of every triangle of one placed object in a slicer project."""
    objects, parts, ranges, *_ = settings
    faces = len(obj.mesh.faces)
    # A part's own filament, else its object's, else the first. The object is the one
    # the build placed: a part's id is only unique inside the file the part lives in,
    # so looking the part up as an object could find some other object entirely.
    own = parts.get((build_id, obj.id)) or objects.get(build_id) or 1
    filament = np.full(faces, own, dtype=np.int64)
    for first, last, number in ranges.get(build_id, ()):
        if number:
            filament[max(first, 0):min(last + 1, faces)] = number
    for name in ("paint_color", "slic3rpe:mmu_segmentation"):
        if name in obj.mesh.extras:
            codes, table = obj.mesh.extras[name]
            prusa = name == "slic3rpe:mmu_segmentation"
            states = np.array([0] + [paint_state(v, prusa) for v in table[1:]], dtype=np.int64)[codes]
            painted = states > 0
            filament[painted] = states[painted]
            break
    return filament


def _colours(placed, parts, archive):
    """
    One colour per placed triangle, or (None, note). Raises on nonsense, which the
    caller turns into "the model, without its colours".
    """
    settings = _slicer_settings(archive)
    objects, parts_cfg, ranges, palette, origin = settings
    painted = any(name in obj.mesh.extras for _, obj, _, _ in placed
                  for name in ("paint_color", "slic3rpe:mmu_segmentation"))
    assigned = bool(objects or parts_cfg or ranges)

    if painted or assigned:
        # A slicer project: every triangle is printed in some filament, and the
        # filament's spool colour is the triangle's colour. Material colours a file
        # may also carry are not what that slicer prints, so they give way.
        numbers = np.concatenate([_filaments(obj, build_id, settings) for _, obj, _, build_id in placed])
        used = np.unique(numbers)
        table = np.zeros((int(used.max()) + 1, 3), dtype=np.uint8)
        stand_in = []
        for number in used:
            colour = palette[number - 1] if 0 < number <= len(palette) else None
            if colour is None:
                stand_in.append(int(number))
                colour = FC.hex_to_rgb(STAND_IN_FILAMENTS[(number - 1) % len(STAND_IN_FILAMENTS)])
            table[number] = colour
        rgb = table[numbers]
        where = {"project": "the colours of the slicer project's filaments",
                 "meshwright": "the filament colours Meshwright saved with it"}.get(origin)
        count = f"{len(used)} filament{'s' if len(used) != 1 else ''}"
        if stand_in and not where:
            note = (f"This 3MF says which of {count} prints each triangle, but not what colour "
                    "the filaments are, so each is shown in a stand-in colour of its own. Pick "
                    "the real colours when you set up the filaments.")
        elif stand_in:
            listed = ", ".join(str(n) for n in stand_in)
            note = (f"{count} from the 3MF, shown in {where}. Filament {listed} is not listed "
                    "there, so it is shown in a stand-in colour.")
        else:
            note = f"{count} from the 3MF, shown in {where}."
        return rgb, note

    pieces, knowns = [], []
    for name, obj, _, _ in placed:
        rgb, known = _material_colours(parts[name], obj)
        pieces.append(rgb)
        knowns.append(known)
    rgb, known = np.concatenate(pieces), np.concatenate(knowns)
    if not known.any():
        return None, None
    note = "Colours from the 3MF's own materials."
    if not known.all():
        rgb[~known] = FC.hex_to_rgb(NO_COLOUR)
        note += (f" {int((~known).sum()):,} triangles have no colour of their own in the file "
                 "(or only a texture, which is not read), so they are shown grey.")
    return rgb, note


class NotInFile(ValueError):
    """None of the objects chosen to open are in the file. Not a reason to open all of it."""


def read(path: str, log=None, keep=None) -> Read3mf:
    """
    The geometry of a 3MF, with one colour per triangle where the file has them.

    Raises Unsupported, or whatever a damaged file raises, when the geometry cannot
    be read here; the caller then reads it with trimesh, without colours. Trouble
    with the colours alone never costs the geometry: the model comes back with
    face_rgb None and a note saying why.

    `keep` is the names chosen from `list_objects`: only those build items are read,
    each where the file put it, with their colours. A choice that matches nothing
    raises NotInFile rather than quietly opening everything.
    """
    log = log or (lambda *a, **k: None)
    archive = _Archive(path)
    try:
        items = [] if keep is not None else None
        placed, parts = _instances(archive, _root_model(archive), items)
        if keep is not None:
            wanted = {str(name) for name in keep}
            chosen = [placed[i] for label, first, end in items if label in wanted for i in range(first, end)]
            if not chosen:
                raise NotInFile("None of the chosen objects are in this file.")
            placed = chosen
        if not placed:
            raise Unsupported("the build places no geometry")

        vertices, faces, offset = [], [], 0
        for _, obj, matrix, _ in placed:
            local = obj.mesh.vertices
            rotate = matrix[:3, :3]
            here = local if np.array_equal(matrix, np.eye(4)) else local @ rotate.T + matrix[:3, 3]
            # A mirroring placement turns the surface inside out unless the triangles
            # are turned round with it — as trimesh does when it applies one.
            corners = obj.mesh.faces if np.linalg.det(rotate) >= 0 else obj.mesh.faces[:, ::-1]
            vertices.append(here)
            faces.append(corners + offset)
            offset += len(here)
        own = _whole_model(archive, len(placed))
        if own is not None and 0 < own[1] <= len(faces[own[0]]):
            # Meshwright's own skins and inside: parts that share their surfaces. Opened as the
            # model they came from, or each surface would be read once and the parts lost.
            before = sum(len(x) for x in vertices[:own[0]])
            return Read3mf(np.ascontiguousarray(vertices[own[0]], dtype=np.float64),
                           np.ascontiguousarray(faces[own[0]][:own[1]] - before, dtype=np.int64), None,
                           "This 3MF holds a model in skins for several filaments. It is opened as the one whole "
                           "model they were made from; Skins and inside makes them again.")
        vertices = np.ascontiguousarray(np.concatenate(vertices), dtype=np.float64)
        faces = np.ascontiguousarray(np.concatenate(faces), dtype=np.int64)
        surface = None
        if _matched_backing(archive):
            # Only the painted triangles are the model; the rest are the white and black parts'
            # shared cut, which would leave walls inside it.
            surface = np.concatenate([
                (np.array([0] + [paint_state(v) for v in obj.mesh.extras["paint_color"][1][1:]],
                          dtype=np.int64)[obj.mesh.extras["paint_color"][0]] > 0)
                if "paint_color" in obj.mesh.extras else np.zeros(len(obj.mesh.faces), dtype=bool)
                for _, obj, _, _ in placed])
            if not surface.any() or len(surface) != len(faces):
                surface = None

        try:
            rgb, note = _colours(placed, parts, archive)
        except Exception as why:
            log(f"The colours in this 3MF could not be read ({why}). The model opens without them.", "warn")
            rgb, note = None, None
        if surface is not None:
            faces = faces[surface]
            rgb = rgb[surface] if rgb is not None and len(rgb) == len(surface) else None
            used = np.unique(faces)
            remap = np.full(len(vertices), -1, dtype=np.int64)
            remap[used] = np.arange(len(used))
            vertices, faces = np.ascontiguousarray(vertices[used]), remap[faces]
        if rgb is not None and (len(rgb) != len(faces) or (rgb == rgb[0]).all()):
            rgb = None            # one flat colour is no colour information
        return Read3mf(vertices, faces, rgb, note if rgb is not None else None)
    finally:
        archive.close()
