"""
Opening a 3MF with its colours.

Every file here is built by hand, so the right answer is known before it is read: a
triangle given blue must come back blue, in the same place in the face list as the
triangle it was given to, and a file with no colour at all must come back exactly
as trimesh read it — same triangles, same transforms, same build items — because
this reader replaced trimesh for every 3MF, not only the coloured ones.
"""
import json
import os
import sys
import zipfile

import numpy as np
import pytest
import trimesh

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import colour_export as CE
from engine import filament_colours as FC
from engine import threemf
from engine.model_loader import load_model
from engine.service import MeshService

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
MATERIAL = "http://schemas.microsoft.com/3dmanufacturing/material/2015/02"
PRODUCTION = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"

CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
    '<Default Extension="config" ContentType="application/xml"/></Types>')
RELS = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
    'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')

RED, GREEN, BLUE, YELLOW = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)
GREY = tuple(int(v) for v in FC.hex_to_rgb(threemf.NO_COLOUR))


# --------------------------------------------------------------------------- building files
def package(path, model, **parts):
    """A 3MF at `path` whose root model is `model`; keyword parts are other entries."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", CONTENT_TYPES)
        archive.writestr("_rels/.rels", RELS)
        archive.writestr("3D/3dmodel.model", model)
        for name, text in parts.items():
            archive.writestr(name, text)
    return str(path)


def mesh_xml(mesh, attrs=None, prefix=""):
    """A <mesh> element; `attrs[i]` is extra attribute text for triangle i."""
    p = prefix
    vertices = "".join(f'<{p}vertex x="{x!r}" y="{y!r}" z="{z!r}"/>' for x, y, z in mesh.vertices.tolist())
    triangles = "".join(
        f'<{p}triangle v1="{a}" v2="{b}" v3="{c}"{(" " + attrs[i]) if attrs and attrs[i] else ""}/>'
        for i, (a, b, c) in enumerate(mesh.faces.tolist()))
    return f"<{p}mesh><{p}vertices>{vertices}</{p}vertices><{p}triangles>{triangles}</{p}triangles></{p}mesh>"


def model_xml(resources, build, extra_ns=""):
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xmlns="{CORE}" '
            f'xmlns:m="{MATERIAL}" xmlns:p="{PRODUCTION}" {extra_ns}>'
            f"<resources>{resources}</resources><build>{build}</build></model>")


def box(size=10.0, at=(0, 0, 0)):
    return trimesh.creation.box(extents=[size] * 3).apply_translation(at)


def matrix_text(matrix):
    """A 4x4 column-vector matrix as a 3MF transform attribute."""
    return " ".join(repr(float(v)) for v in np.asarray(matrix)[:3, :4].T.reshape(-1))


def oriented(vertices, faces):
    """
    Triangles as a sorted array that ignores where each starts but not which way it
    winds: two files that hold the same surfaces, facing the same way, compare equal
    whatever order they list them in.
    """
    tri = np.round(np.asarray(vertices)[np.asarray(faces)], 6)
    keys = [tuple(map(tuple, t)) for t in tri]
    rolled = []
    for t in keys:
        start = min(range(3), key=lambda i: t[i])
        rolled.append(t[start:] + t[:start])
    return sorted(rolled)


def same_as_trimesh(path):
    ours = threemf.read(path)
    theirs = trimesh.load(path, force="mesh", process=False)
    assert len(ours.faces) == len(theirs.faces)
    assert oriented(ours.vertices, ours.faces) == oriented(theirs.vertices, theirs.faces)
    return ours


def colours_of(read):
    return [tuple(int(v) for v in c) for c in read.face_rgb]


# --------------------------------------------------------------------------- paint codes
def encode(node):
    """
    A paint tree as Bambu Studio writes it, built independently of the reader: a
    leaf is a filament number, a split is ("split", sides, [children as stored]).
    """
    nibbles = []

    def put(item):
        if isinstance(item, tuple):
            _, sides, children = item
            nibbles.append(sides)                       # special side 0
            for child in children:
                put(child)
        elif item < 3:
            nibbles.append(item << 2)
        else:
            # TriangleSelector::serialize: escape, then F for every fifteen, then the rest.
            n = item - 3
            nibbles.append(0b1100)
            while n >= 15:
                nibbles.append(0xF)
                n -= 15
            nibbles.append(n)
    put(node)
    return "".join(f"{n:X}" for n in reversed(nibbles))


# Bambu Studio's own table (CONST_FILAMENTS in src/libslic3r/Model.cpp).
@pytest.mark.parametrize("slot, code", [(17, "EC"), (18, "0FC"), (19, "1FC"), (20, "2FC"), (31, "DFC"), (32, "EFC")])
def test_high_filaments_use_bambu_studios_codes(slot, code):
    assert CE.paint_code(slot) == code and threemf.paint_state(code) == slot


def test_a_split_triangle_with_a_high_filament_keeps_its_place_in_the_code():
    # The F nibble of filament 19 must not be read as the next child.
    assert threemf.paint_state(encode(("split", 1, [19, 19]))) == 19
    assert threemf.paint_state(encode(("split", 3, [2, 25, 25, 25]))) == 25


@pytest.mark.parametrize("slot", range(1, FC.MAX_FILAMENTS + 1))
def test_reading_a_paint_code_gives_back_the_filament_it_was_written_for(slot):
    assert threemf.paint_state(CE.paint_code(slot)) == slot
    assert encode(slot) == CE.paint_code(slot), "the test's encoder agrees with the exporter"


def test_an_unpainted_code_means_the_objects_own_filament():
    assert threemf.paint_state("") == 0
    assert threemf.paint_state("0") == 0


def test_a_split_triangle_takes_the_filament_covering_most_of_it():
    # Four quarters, three of them filament 2.
    assert threemf.paint_state(encode(("split", 3, [1, 2, 2, 2]))) == 2
    # Two sides split: the first child stored is the half, so filament 5 on that half
    # beats filament 1 on both quarters only when they do not add up past it.
    assert threemf.paint_state(encode(("split", 2, [5, 1, 4]))) == 5
    assert threemf.paint_state(encode(("split", 2, [5, 1, 1]))) in (5, 1)
    # A split inside a split: 3/4 of one half is filament 7, the other half filament 2.
    assert threemf.paint_state(encode(("split", 1, [("split", 3, [7, 7, 7, 2]), 2]))) == 2
    assert threemf.paint_state(encode(("split", 1, [("split", 3, [7, 7, 7, 7]), 2]))) == 7


def test_on_an_even_split_the_first_stored_filament_wins():
    assert threemf.paint_state(encode(("split", 1, [3, 4]))) == 3
    assert threemf.paint_state(encode(("split", 1, [4, 3]))) == 4


def test_a_paint_code_that_ends_too_soon_is_refused():
    with pytest.raises(ValueError):
        threemf.paint_state("1")                       # a split with no children


# --------------------------------------------------------------------------- core materials
def test_basematerials_colour_their_triangles_and_the_object_default_colours_the_rest(tmp_path):
    shape = box()
    attrs = [""] * 12
    attrs[0] = attrs[1] = 'pid="1" p1="1"'             # blue, by the triangle
    attrs[2] = 'pid="1" p1="2"'                        # yellow
    model = model_xml(
        '<basematerials id="1"><base name="red" displaycolor="#FF0000"/>'
        '<base name="blue" displaycolor="#0000FFFF"/><base name="yellow" displaycolor="#FFFF00"/></basematerials>'
        f'<object id="2" type="model" pid="1" pindex="0">{mesh_xml(shape, attrs)}</object>',
        '<item objectid="2"/>')
    path = package(tmp_path / "materials.3mf", model)

    read = same_as_trimesh(path)
    assert colours_of(read) == [BLUE, BLUE, YELLOW] + [RED] * 9

    mesh, _ = load_model(path)
    assert np.array_equal(mesh.metadata["face_rgb"], read.face_rgb), "nothing was lost or reordered in cleanup"


def test_a_colour_group_gives_each_triangle_the_colour_most_of_its_corners_have(tmp_path):
    shape = box()
    attrs = ['pid="7" p1="0" p2="0" p3="1"',            # red, red, green  -> red
             'pid="7" p1="1" p2="2" p3="2"',            # green, blue, blue -> blue
             'pid="7" p1="1"',                          # green throughout
             'pid="9" p1="0" p2="0" p3="0"']            # a texture: no colour to read
    attrs += ['pid="7" p1="0"'] * 8
    model = model_xml(
        '<m:colorgroup id="7"><m:color color="#FF0000"/><m:color color="#00FF00"/>'
        '<m:color color="#0000FF"/></m:colorgroup>'
        '<m:texture2d id="8" path="/3D/Texture/a.png" contenttype="image/png"/>'
        '<m:texture2dgroup id="9" texid="8"><m:tex2coord u="0" v="0"/></m:texture2dgroup>'
        f'<object id="1" type="model">{mesh_xml(shape, attrs)}</object>',
        '<item objectid="1"/>')
    path = package(tmp_path / "colours.3mf", model)

    logged = []
    read = threemf.read(path, lambda message, level="info": logged.append(message))
    assert colours_of(read) == [RED, BLUE, GREEN, GREY] + [RED] * 8
    assert "shown grey" in read.note


def test_a_file_coloured_only_by_a_texture_opens_without_colours(tmp_path):
    attrs = ['pid="9" p1="0" p2="0" p3="0"'] * 12
    model = model_xml(
        '<m:texture2d id="8" path="/3D/Texture/a.png" contenttype="image/png"/>'
        '<m:texture2dgroup id="9" texid="8"><m:tex2coord u="0" v="0"/></m:texture2dgroup>'
        f'<object id="1" type="model">{mesh_xml(box(), attrs)}</object>', '<item objectid="1"/>')
    read = same_as_trimesh(package(tmp_path / "textured.3mf", model))
    assert read.face_rgb is None


# --------------------------------------------------------------------------- slicer projects
def bambu_project(tmp_path, palette=("#FF0000", "#00FF00", "#0000FF", "#FFFF00")):
    """
    Two objects as Bambu Studio saves them: the geometry in 3D/Objects/*.model, the
    root holding only components and the build, filaments in Metadata/.

    Object 2 has two parts (ids 1 and 3 in object_1.model), the second lifted 20 mm by
    its component; object 5's single part is also id 1, in its own file — legal, since
    an id only has to be unique within its file, and a trap for a reader that forgets.
    The parts do not touch, so cleanup has no shared face to merge.
    """
    part_a, part_b, part_c = box(), box(), box()
    a_attrs = [""] * 12
    a_attrs[0] = a_attrs[1] = f'paint_color="{CE.paint_code(4)}"'
    a_attrs[2] = f'paint_color="{encode(("split", 3, [3, 3, 3, 1]))}"'
    b_attrs = [""] * 12
    b_attrs[0] = f'paint_color="{CE.paint_code(1)}"'    # painted 1 on a part set to 2
    object_1 = model_xml(f'<object id="1" type="model">{mesh_xml(part_a, a_attrs)}</object>'
                         f'<object id="3" type="model">{mesh_xml(part_b, b_attrs)}</object>', "")
    object_2 = model_xml(f'<object id="1" type="model">{mesh_xml(part_c)}</object>', "")
    lift = np.eye(4)
    lift[2, 3] = 20.0
    root = model_xml(
        '<object id="2" type="model"><components>'
        '<component p:path="/3D/Objects/object_1.model" objectid="1"/>'
        f'<component p:path="/3D/Objects/object_1.model" objectid="3" transform="{matrix_text(lift)}"/>'
        '</components></object>'
        '<object id="5" type="model"><components>'
        '<component p:path="/3D/Objects/object_2.model" objectid="1"/></components></object>',
        '<item objectid="2" transform="1 0 0 0 1 0 0 0 1 100 100 0" printable="1"/>'
        '<item objectid="5" transform="1 0 0 0 1 0 0 0 1 150 100 0" printable="1"/>',
        extra_ns='xmlns:BambuStudio="http://schemas.bambulab.com/package/2021"')
    settings = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<config>'
        '<object id="2"><metadata key="name" value="two parts"/><metadata key="extruder" value="1"/>'
        '<part id="1" subtype="normal_part"><metadata key="name" value="base"/></part>'
        '<part id="3" subtype="normal_part"><metadata key="extruder" value="2"/></part></object>'
        '<object id="5"><metadata key="extruder" value="3"/><part id="1" subtype="normal_part"/></object>'
        '</config>')
    extra = {"3D/Objects/object_1.model": object_1, "3D/Objects/object_2.model": object_2,
             "Metadata/model_settings.config": settings}
    if palette is not None:
        extra["Metadata/project_settings.config"] = json.dumps(
            {"filament_colour": list(palette), "printer_model": "Bambu Lab X1 Carbon"})
    return package(tmp_path / "project.3mf", root, **extra)


def test_a_bambu_project_shows_every_part_in_its_filament_colour(tmp_path):
    read = threemf.read(bambu_project(tmp_path))
    assert len(read.faces) == 36, "three boxes: each part once, not once per mention"

    colours = colours_of(read)
    part_a, part_b, part_c = colours[:12], colours[12:24], colours[24:]
    # Painted 4, 4, then a triangle three-quarters filament 3; the rest is the
    # object's filament 1.
    assert part_a == [YELLOW, YELLOW, BLUE] + [RED] * 9
    # The part is set to filament 2; one triangle painted 1 on top of it.
    assert part_b == [RED] + [GREEN] * 11
    # Object 5 is filament 3 throughout, although its part shares an id with part a.
    assert part_c == [BLUE] * 12

    # Every part where its build item and component put it.
    centres = [read.vertices[read.faces[i * 12:(i + 1) * 12]].reshape(-1, 3).mean(axis=0) for i in range(3)]
    assert np.allclose(centres, [[100, 100, 0], [100, 100, 20], [150, 100, 0]])
    assert "slicer project" in read.note


def test_a_bambu_project_opens_with_its_colours_through_load_model(tmp_path):
    mesh, _ = load_model(bambu_project(tmp_path))
    rgb = mesh.metadata["face_rgb"]
    assert rgb is not None and len(rgb) == len(mesh.faces) == 36
    found = {tuple(int(v) for v in c): int(n) for c, n in zip(*np.unique(rgb, axis=0, return_counts=True))}
    assert found == {RED: 10, GREEN: 11, BLUE: 13, YELLOW: 2}


def test_the_object_list_counts_each_part_once_and_uses_the_projects_names(tmp_path):
    from engine.scene_parts import list_parts
    path = bambu_project(tmp_path)
    objects = threemf.list_objects(path)
    # Object 2's name is in model_settings.config; object 5 has none, so it is numbered.
    assert [(o["name"], o["faces"]) for o in objects] == [("two parts", 24), ("object 5", 12)]
    assert sum(o["faces"] for o in objects) == len(threemf.read(path).faces) == 36
    assert objects[0]["size"] == pytest.approx([10, 10, 30])       # two boxes, one 20 mm above
    listed = list_parts(path)
    assert [(p["name"], p["faces"]) for p in listed["parts"]] == [("two parts", 24), ("object 5", 12)]


def test_opening_only_chosen_objects_keeps_their_colours_and_places(tmp_path):
    path = bambu_project(tmp_path)
    mesh, _ = load_model(path, keep=["two parts"])
    found = {tuple(int(v) for v in c): int(n) for c, n in
             zip(*np.unique(mesh.metadata["face_rgb"], axis=0, return_counts=True))}
    assert len(mesh.faces) == 24 and found == {RED: 10, GREEN: 11, BLUE: 1, YELLOW: 2}
    assert np.allclose(mesh.bounds.mean(axis=0), [100, 100, 10])     # where the build put it

    # One object in one flat colour is no colour information, as for a whole file.
    mesh, _ = load_model(path, keep=["object 5"])
    assert len(mesh.faces) == 12 and mesh.metadata["face_rgb"] is None
    assert np.allclose(mesh.bounds.mean(axis=0), [150, 100, 0])

    mesh, _ = load_model(path, keep=["two parts", "object 5"])
    found = {tuple(int(v) for v in c): int(n) for c, n in
             zip(*np.unique(mesh.metadata["face_rgb"], axis=0, return_counts=True))}
    assert len(mesh.faces) == 36 and found == {RED: 10, GREEN: 11, BLUE: 13, YELLOW: 2}


def test_a_choice_that_matches_nothing_fails_rather_than_opening_everything(tmp_path):
    with pytest.raises(ValueError, match="None of the chosen objects"):
        load_model(bambu_project(tmp_path), keep=["the studio floor"])


def test_chosen_objects_the_reader_cannot_open_get_a_way_forward(tmp_path, monkeypatch):
    """
    The names in the list are Meshwright's reader's. If that reader then fails, the
    standard reader does not know them; the person is told what to do, not that the
    objects they can see in the list are "not in this file".
    """
    path = bambu_project(tmp_path)

    def broken(*a, **k):
        raise RuntimeError("an unexpected structure")

    monkeypatch.setattr(threemf, "read", broken)
    with pytest.raises(ValueError, match="Open the whole file instead") as caught:
        load_model(path, keep=["two parts"])
    assert "an unexpected structure" in str(caught.value)


def test_a_painted_file_that_names_no_colours_gets_a_distinct_stand_in_for_each_filament(tmp_path):
    read = threemf.read(bambu_project(tmp_path, palette=None))
    shown = {tuple(c) for c in colours_of(read)}
    assert len(shown) == 4, "four filaments, four colours"
    expected = {tuple(int(v) for v in FC.hex_to_rgb(threemf.STAND_IN_FILAMENTS[n - 1])) for n in (1, 2, 3, 4)}
    assert shown == expected
    assert "stand-in" in read.note


def test_stand_in_colours_are_far_enough_apart_to_stay_separate_swatches():
    rgb = np.array([FC.hex_to_rgb(h) for h in threemf.STAND_IN_FILAMENTS], dtype=np.uint8)
    numbers, table = FC.swatches(rgb, np.ones(len(rgb)), limit=64)
    assert len(table) == len(threemf.STAND_IN_FILAMENTS)


def test_a_filament_missing_from_the_project_palette_gets_a_stand_in(tmp_path):
    read = threemf.read(bambu_project(tmp_path, palette=("#FF0000", "#00FF00")))
    colours = colours_of(read)
    assert colours[12 + 1] == GREEN and colours[0] == tuple(int(v) for v in FC.hex_to_rgb(
        threemf.STAND_IN_FILAMENTS[3]))
    assert "Filament 3, 4 is not listed" in read.note


def test_prusaslicer_painting_and_volumes_are_read_too(tmp_path):
    shape = box()
    attrs = [""] * 12
    attrs[11] = f'slic3rpe:mmu_segmentation="{CE.paint_code(1)}"'
    model = model_xml(f'<object id="1" type="model">{mesh_xml(shape, attrs)}</object>', '<item objectid="1"/>',
                      extra_ns='xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06"')
    config = ('<?xml version="1.0" encoding="UTF-8"?>\n<config><object id="1" instances_count="1">'
              '<metadata type="object" key="extruder" value="2"/>'
              '<volume firstid="0" lastid="3"><metadata type="volume" key="extruder" value="3"/></volume>'
              '<volume firstid="4" lastid="11"><metadata type="volume" key="extruder" value="0"/></volume>'
              '</object></config>')
    print_config = "; filament_colour = #FF0000;#00FF00;#0000FF\n; extruder_colour = \"\";\"\";#FFFF00\n"
    path = package(tmp_path / "prusa.3mf", model, **{"Metadata/Slic3r_PE_model.config": config,
                                                     "Metadata/Slic3r_PE.config": print_config})
    read = same_as_trimesh(path)
    assert colours_of(read) == [YELLOW] * 4 + [GREEN] * 7 + [RED]


# --------------------------------------------------------------------------- our own export
def banded_box():
    mesh = trimesh.creation.box(extents=[20, 20, 40]).subdivide().subdivide()
    slots = np.clip((mesh.triangles_center[:, 2] + 20) // 10 + 1, 1, 4).astype(np.uint8)
    palette = [{"slot": i + 1, "hex": colour, "name": name} for i, (colour, name) in enumerate(
        [("#1643A4", "blue"), ("#FAFAFA", "white"), ("#DC1E1E", "red"), ("#111111", "black")])]
    return mesh, slots, palette


def test_a_meshwright_3mf_opens_again_in_the_exact_colours_it_was_saved_with(tmp_path):
    mesh, slots, palette = banded_box()
    path = str(tmp_path / "bands.3mf")
    CE.write_3mf(mesh, slots, palette, path)

    loaded, _ = load_model(path)
    rgb = loaded.metadata["face_rgb"]
    wanted = np.array([FC.hex_to_rgb(palette[s - 1]["hex"]) for s in slots], dtype=np.uint8)
    assert rgb is not None and np.array_equal(rgb, wanted)


def test_the_saved_palette_is_hidden_from_the_slicer(tmp_path):
    mesh, slots, palette = banded_box()
    path = str(tmp_path / "bands.3mf")
    CE.write_3mf(mesh, slots, palette, path)
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        assert CE.PALETTE_ENTRY in names
        # Nothing the slicer reads as a project, and nothing pointing at the palette.
        assert not any(n.endswith((".config",)) for n in names)
        assert not any(CE.PALETTE_ENTRY.split("/")[-1] in archive.read(n).decode("utf-8", "replace")
                       for n in names if n.endswith(".rels"))
        saved = json.loads(archive.read(CE.PALETTE_ENTRY))
    assert [e["hex"] for e in saved["filaments"]] == [e["hex"] for e in palette]


def test_the_viewport_shows_a_reopened_export_in_its_filament_colours(tmp_path):
    mesh, slots, palette = banded_box()
    path = str(tmp_path / "bands.3mf")
    CE.write_3mf(mesh, slots, palette, path)
    service = MeshService(autosave=False)
    try:
        colours = service.load(path)["colours"]
    finally:
        service.close()
    assert colours["source"] == "model"
    assert sorted(e["hex"] for e in colours["own"]) == sorted(e["hex"] for e in palette)


def test_an_older_export_without_its_palette_still_shows_its_filaments_apart(tmp_path):
    mesh, slots, palette = banded_box()
    whole = str(tmp_path / "whole.3mf")
    CE.write_3mf(mesh, slots, palette, whole)
    older = str(tmp_path / "older.3mf")
    with zipfile.ZipFile(whole) as source, zipfile.ZipFile(older, "w") as target:
        for name in source.namelist():
            if name != CE.PALETTE_ENTRY:
                target.writestr(name, source.read(name))
    loaded, _ = load_model(older)
    rgb = loaded.metadata["face_rgb"]
    assert rgb is not None and len(np.unique(rgb, axis=0)) == 4
    # Each filament is still one colour, and a different one from every other.
    for slot in range(1, 5):
        assert len(np.unique(rgb[slots == slot], axis=0)) == 1


def test_an_unpainted_export_opens_without_colours(tmp_path):
    mesh, _, palette = banded_box()
    path = str(tmp_path / "plain.3mf")
    CE.write_3mf(mesh, np.ones(len(mesh.faces), dtype=int), palette, path)
    loaded, _ = load_model(path)
    assert loaded.metadata["face_rgb"] is None


# --------------------------------------------------------------------------- geometry as before
def test_an_uncoloured_multi_object_file_reads_exactly_as_trimesh_read_it(tmp_path):
    a, b = box(10), trimesh.creation.cylinder(radius=4, height=12, sections=24)
    turn = trimesh.transformations.rotation_matrix(0.7, [0.3, 0.2, 0.9])
    turn[:3, 3] = [5, -3, 2]
    mirror = np.diag([-1.0, 1.0, 1.0, 1.0])
    mirror[:3, 3] = [-40, 0, 0]
    shift = np.eye(4)
    shift[:3, 3] = [0, 30, 0]
    scale = np.diag([2.0, 1.0, 0.5, 1.0])
    model = model_xml(
        f'<object id="1" type="model">{mesh_xml(a)}</object>'
        f'<object id="2" type="model">{mesh_xml(b)}</object>'
        '<object id="3" type="model"><components>'
        f'<component objectid="1" transform="{matrix_text(turn)}"/>'
        f'<component objectid="2" transform="{matrix_text(scale)}"/></components></object>',
        f'<item objectid="3" transform="{matrix_text(shift)}"/>'
        f'<item objectid="1" transform="{matrix_text(mirror)}"/>'
        '<item objectid="1"/>'
        '<item objectid="2"/>')
    path = package(tmp_path / "scene.3mf", model)
    read = same_as_trimesh(path)
    assert read.face_rgb is None
    assert len(read.faces) == 3 * len(a.faces) + 2 * len(b.faces), "every build item, every instance"

    # And through the whole loader: the same cleaned mesh either way.
    ours, _ = load_model(path)
    reference = trimesh.load(path, force="mesh", process=False)
    reference.merge_vertices()
    assert len(ours.faces) == len(reference.faces)
    assert np.allclose(ours.bounds, reference.bounds)
    assert np.isclose(ours.volume, reference.volume)


def test_a_scene_trimesh_wrote_itself_reads_back_the_same(tmp_path):
    scene = trimesh.Scene()
    scene.add_geometry(box(8), node_name="a", transform=trimesh.transformations.translation_matrix([20, 0, 0]))
    scene.add_geometry(trimesh.creation.icosphere(2, radius=5), node_name="b")
    scene.add_geometry(box(4), node_name="c",
                       transform=trimesh.transformations.rotation_matrix(1.0, [0, 0, 1], [0, 10, 0]))
    path = str(tmp_path / "written-by-trimesh.3mf")
    scene.export(path)
    same_as_trimesh(path)


def test_a_part_file_with_two_parts_gives_each_part_once(tmp_path):
    """
    trimesh reads every mesh of a referenced file into each object that refers to
    it, so this file came out of it with both parts twice. Here each comes once.
    """
    parts = model_xml(f'<object id="1" type="model">{mesh_xml(box(10))}</object>'
                      f'<object id="2" type="model">{mesh_xml(box(4, (0, 0, 20)))}</object>', "")
    root = model_xml('<object id="3" type="model"><components>'
                     '<component p:path="/3D/Objects/object_1.model" objectid="1"/>'
                     '<component p:path="/3D/Objects/object_1.model" objectid="2"/></components></object>',
                     '<item objectid="3"/>')
    path = package(tmp_path / "parts.3mf", root, **{"3D/Objects/object_1.model": parts})
    read = threemf.read(path)
    assert len(read.faces) == 24
    assert oriented(read.vertices, read.faces) == oriented(
        *trimesh.util.append_faces([box(10).vertices, box(4, (0, 0, 20)).vertices],
                                   [box(10).faces, box(4).faces]))


def test_a_single_part_project_file_reads_as_trimesh_read_it(tmp_path):
    parts = model_xml(f'<object id="1" type="model">{mesh_xml(box(10))}</object>', "")
    root = model_xml('<object id="2" type="model"><components>'
                     '<component p:path="/3D/Objects/object_1.model" objectid="1" '
                     'transform="1 0 0 0 1 0 0 0 1 0 0 5"/></components></object>',
                     '<item objectid="2" transform="0 1 0 -1 0 0 0 0 1 50 60 0"/>')
    same_as_trimesh(package(tmp_path / "one-part.3mf", root, **{"3D/Objects/object_1.model": parts}))


def test_attributes_in_any_order_quoting_or_prefix_are_read_alike(tmp_path):
    shape = trimesh.creation.icosphere(1, radius=6)
    vertices = "".join(f"<c:vertex z='{z!r}' y=\"{y!r}\"  x = '{x!r}' />" for x, y, z in shape.vertices.tolist())
    triangles = "".join(f"<c:triangle v3='{c}' v1=\"{a}\" v2='{b}'/>" for a, b, c in shape.faces.tolist())
    model = (f'<?xml version="1.0"?>\n<c:model xmlns:c="{CORE}" unit="millimeter"><c:resources>'
             f'<c:object id="4" type="model"><c:mesh><c:vertices>{vertices}</c:vertices>'
             f'<c:triangles>{triangles}</c:triangles></c:mesh></c:object></c:resources>'
             '<c:build><c:item objectid="4"/></c:build></c:model>')
    read = same_as_trimesh(package(tmp_path / "odd.3mf", model))
    assert np.array_equal(read.faces, shape.faces)


def test_a_3mf_is_not_turned_upright(tmp_path):
    tall = trimesh.creation.box(extents=[10, 20, 60])
    path = package(tmp_path / "tall.3mf", model_xml(f'<object id="1" type="model">{mesh_xml(tall)}</object>',
                                                    '<item objectid="1"/>'))
    mesh, _ = load_model(path)
    assert np.allclose(mesh.extents, [10, 20, 60]), "3MF is Z-up already; see engine/axes.py"


# --------------------------------------------------------------------------- when it goes wrong
def test_nonsense_in_the_colours_costs_the_colours_and_not_the_model(tmp_path):
    attrs = ['pid="1" p1="one"'] + ['pid="1" p1="0"'] * 11
    model = model_xml('<basematerials id="1"><base name="red" displaycolor="#FF0000"/>'
                      '<base name="blue" displaycolor="#0000FF"/></basematerials>'
                      f'<object id="2" type="model">{mesh_xml(box(), attrs)}</object>', '<item objectid="2"/>')
    path = package(tmp_path / "bad-index.3mf", model)
    logged = []
    mesh, _ = load_model(path, log=lambda message, level="info": logged.append((level, message)))
    assert len(mesh.faces) == 12 and mesh.metadata["face_rgb"] is None
    assert any(level == "warn" and "colours in this 3MF could not be read" in message for level, message in logged)


def test_a_colour_that_cannot_be_read_or_an_index_past_the_end_is_shown_grey(tmp_path):
    attrs = ['pid="1" p1="1"', 'pid="1" p1="5"'] + ['pid="1" p1="0"'] * 10
    model = model_xml('<basematerials id="1"><base name="red" displaycolor="#FF0000"/>'
                      '<base name="odd" displaycolor="#GG0000"/></basematerials>'
                      f'<object id="2" type="model">{mesh_xml(box(), attrs)}</object>', '<item objectid="2"/>')
    read = threemf.read(package(tmp_path / "bad-colour.3mf", model))
    assert colours_of(read) == [GREY, GREY] + [RED] * 10


def test_a_broken_paint_code_costs_the_colours_and_not_the_model(tmp_path):
    attrs = ['paint_color="ZZ"'] + [""] * 11
    path = package(tmp_path / "bad-paint.3mf",
                   model_xml(f'<object id="1" type="model">{mesh_xml(box(), attrs)}</object>', '<item objectid="1"/>'))
    read = threemf.read(path)
    assert len(read.faces) == 12 and read.face_rgb is None


def test_a_file_this_reader_cannot_follow_is_opened_by_trimesh_instead(tmp_path):
    # A component naming a part file that is not in the package. trimesh skips it and
    # opens the rest; this reader refuses, and the loader says so and lets trimesh.
    model = model_xml(f'<object id="1" type="model">{mesh_xml(box())}</object>'
                      '<object id="2" type="model"><components>'
                      '<component p:path="/3D/Objects/missing.model" objectid="1"/></components></object>',
                      '<item objectid="1"/><item objectid="2"/>')
    path = package(tmp_path / "missing-part.3mf", model)
    with pytest.raises(threemf.Unsupported):
        threemf.read(path)
    logged = []
    mesh, _ = load_model(path, log=lambda message, level="info": logged.append((level, message)))
    assert len(mesh.faces) == 12
    assert any(level == "warn" and "Reading it the standard way" in message for level, message in logged)


def test_any_failure_inside_the_reader_falls_back_to_trimesh(tmp_path, monkeypatch):
    path = package(tmp_path / "plain.3mf", model_xml(f'<object id="1" type="model">{mesh_xml(box())}</object>',
                                                     '<item objectid="1"/>'))

    def broken(*_args, **_kwargs):
        raise MemoryError("pretend")
    monkeypatch.setattr(threemf, "read", broken)
    logged = []
    mesh, _ = load_model(path, log=lambda message, level="info": logged.append((level, message)))
    assert len(mesh.faces) == 12 and mesh.metadata["face_rgb"] is None
    assert any(level == "warn" and "pretend" in message for level, message in logged)


def test_a_commented_out_triangle_is_not_read_as_a_real_one(tmp_path):
    xml = mesh_xml(box()).replace("<triangles>", '<triangles><!-- <triangle v1="0" v2="1" v3="2"/> -->')
    path = package(tmp_path / "commented.3mf", model_xml(f'<object id="1" type="model">{xml}</object>',
                                                         '<item objectid="1"/>'))
    with pytest.raises(threemf.Unsupported):
        threemf.read(path)
    mesh, _ = load_model(path)
    assert len(mesh.faces) == 12


def test_a_triangle_pointing_past_the_last_vertex_is_not_believed(tmp_path):
    model = model_xml('<object id="1" type="model"><mesh><vertices><vertex x="0" y="0" z="0"/>'
                      '<vertex x="1" y="0" z="0"/><vertex x="0" y="1" z="0"/></vertices>'
                      '<triangles><triangle v1="0" v2="1" v3="3"/></triangles></mesh></object>',
                      '<item objectid="1"/>')
    with pytest.raises(threemf.Unsupported):
        threemf.read(package(tmp_path / "past-the-end.3mf", model))


@pytest.mark.parametrize("code, state", [("4", 1), ("8", 2), ("0C", 3), ("DC", 16), ("00EC", 17), ("01EC", 18),
                                         ("0FEC", 32), ("10EC", 33), ("EEEC", 255)])
def test_prusaslicer_codes_past_16_are_read_as_prusaslicer_writes_them(code, state):
    assert threemf.paint_state(code, prusa=True) == state


def test_bambu_codes_are_read_as_before():
    assert threemf.paint_state("EC") == 17 and threemf.paint_state("0FC") == 18


# ---------------------------------------------------------------------------- squeezed on several threads
def test_the_model_squeezed_on_several_threads_is_the_same_file_inside(tmp_path, monkeypatch):
    """Pieces squeezed apart and joined (each ended by a full flush) are one deflate stream:
    the model reads back byte for byte as the one squeezed in one go, and the CRC holds."""
    ball = trimesh.creation.icosphere(subdivisions=5)
    slots = (np.arange(len(ball.faces)) % 3 + 1).astype(np.int64)
    palette = [{"hex": h, "name": h} for h in ("#ff0000", "#00ff00", "#0000ff")]
    monkeypatch.setattr(CE, "SQUEEZE_THREADS", 1)                          # one go: the squeezer is not fitted
    CE.write_3mf(ball, slots, palette, str(tmp_path / "one.3mf"), name="m")
    monkeypatch.setattr(CE, "SQUEEZE_THREADS", 3)
    monkeypatch.setattr(CE, "SQUEEZE_CHUNK", 4096)                         # many pieces from a small model
    CE.write_3mf(ball, slots, palette, str(tmp_path / "many.3mf"), name="m")
    with zipfile.ZipFile(tmp_path / "one.3mf") as one, zipfile.ZipFile(tmp_path / "many.3mf") as many:
        assert many.testzip() is None
        assert many.read("3D/3dmodel.model") == one.read("3D/3dmodel.model")
        assert len(many.read("3D/3dmodel.model")) > 50 * 4096
    assert len(threemf.read(str(tmp_path / "many.3mf")).faces) == len(ball.faces)
    # On this Python the squeezer is really fitted: a zipfile change that turned it off would show here.
    import zipfile as Z
    with Z.ZipFile(tmp_path / "probe.zip", "w", Z.ZIP_DEFLATED) as probe, probe.open("x", "w") as out:
        squeezer = CE._Squeezer.fit(out, 3)
        assert squeezer is not None
        out.write(b"probe")


def test_a_failed_write_leaves_no_file_and_no_squeezing_threads(tmp_path, monkeypatch):
    import threading
    ball = trimesh.creation.icosphere(subdivisions=4)
    monkeypatch.setattr(CE, "SQUEEZE_THREADS", 3)
    monkeypatch.setattr(CE, "SQUEEZE_CHUNK", 4096)

    def broken(*args, **kwargs):
        args[0]("x" * 100_000)
        raise OSError("the disk is full")
    monkeypatch.setattr(CE, "_write_model", broken)
    with pytest.raises(OSError):
        CE.write_3mf(ball, np.ones(len(ball.faces), np.int64), [{"hex": "#ffffff", "name": "w"}],
                     str(tmp_path / "x.3mf"), name="m")
    assert not list(tmp_path.iterdir())
    for t in threading.enumerate():
        if t.name.startswith("3mf-squeeze"):
            t.join(timeout=5)
    assert not [t for t in threading.enumerate() if t.name.startswith("3mf-squeeze") and t.is_alive()]
