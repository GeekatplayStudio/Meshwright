"""
Colours for a multi-filament printer: reducing them, keeping them through edits,
and writing them where a slicer will find them.

The promise being tested is the one in the panel: shades of a colour stay together,
no filament is spent on something too small to print, and the file opens already
painted. The paint codes in the 3MF were checked by opening exported files in Bambu
Studio itself; here they are pinned so they cannot drift.
"""
import os
import re
import sys
import zipfile

import numpy as np
import pytest
import trimesh
from PIL import Image
from scipy.spatial import cKDTree

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import colour_export as CE
from engine import filament_colours as FC
from engine.version import __version__
from engine.preview import build_mesh_preview
from engine.service import MeshService, ServiceError

BLUE, RED, WHITE, SKIN = (30, 90, 220), (220, 30, 30), (250, 250, 250), (230, 180, 150)


def shaded_ball(subdivisions=4, radius=20.0, seed=1):
    """A ball in shaded blue with a white cap, a shaded red base and a skin patch."""
    mesh = trimesh.creation.icosphere(subdivisions=subdivisions, radius=radius)
    centre = mesh.triangles_center / radius
    rng = np.random.default_rng(seed)
    shade = rng.uniform(0.35, 1.0, len(mesh.faces))[:, None]
    rgb = (np.array(BLUE) * shade).astype(np.uint8)
    rgb[centre[:, 2] > 0.5] = WHITE
    low = centre[:, 2] < -0.8
    rgb[low] = (np.array(RED) * shade[low]).astype(np.uint8)
    rgb[centre[:, 0] > 0.9] = SKIN
    return mesh, rgb


def names(result):
    return [entry["name"] for entry in result["palette"]]


# ------------------------------------------------------------------ colour space
def test_oklab_round_trip_is_exact_for_every_colour_tried():
    rgb = np.random.default_rng(0).integers(0, 256, (5000, 3)).astype(np.uint8)
    assert np.array_equal(FC.oklab_to_srgb(FC.srgb_to_oklab(rgb)), rgb)


@pytest.mark.parametrize("colour, name", [
    ("#000080", "dark blue"), ("#1F5FD0", "blue"), ("#87CEEB", "light blue"),
    ("#FF0000", "red"), ("#8B0000", "dark red"), ("#580C0C", "dark red"),
    ("#FFFFFF", "white"), ("#101010", "black"), ("#808080", "grey"),
    ("#8B4513", "brown"), ("#FFD700", "yellow"), ("#008000", "green"),
    ("#FFA500", "orange"), ("#800080", "purple"), ("#00CED1", "cyan"), ("#FFC0CB", "light pink"),
    # Dull warm colours are chosen as greys but must not be called grey.
    ("#60453E", "dark brown"), ("#805E4A", "brown"), ("#5A5F66", "dark grey"), ("#3E4A60", "dark grey"),
])
def test_colours_are_named_the_way_a_person_would(colour, name):
    assert FC.name_of(FC.hex_to_rgb(colour)) == name


def test_hex_parsing_accepts_short_form_and_rejects_nonsense():
    assert FC.rgb_to_hex(FC.hex_to_rgb("#abc")) == "#AABBCC"
    with pytest.raises(ValueError):
        FC.hex_to_rgb("blue-ish")


# ------------------------------------------------------------------ reduction
def test_shades_of_blue_become_one_blue():
    mesh, rgb = shaded_ball()
    result = FC.reduce(rgb, mesh.area_faces, count=4, mode="families")
    assert sorted(entry["family"] for entry in result["palette"]) == ["blue", "brown", "red", "white"]
    blue = next(e for e in result["palette"] if e["family"] == "blue")
    originally_blue = (rgb[:, 2] > rgb[:, 0]) & (rgb[:, 2] > rgb[:, 1]) & (rgb.max(axis=1) < 240)
    assert (result["slots"][originally_blue] == blue["slot"]).all(), "a shade of blue was given another filament"


def test_a_dark_red_is_still_red_not_brown():
    mesh, rgb = shaded_ball()
    result = FC.reduce(rgb, mesh.area_faces, count=4)
    red = next(e for e in result["palette"] if e["family"] == "red")
    low = mesh.triangles_center[:, 2] / 20.0 < -0.8
    assert (result["slots"][low] == red["slot"]).all()


@pytest.mark.parametrize("count", [2, 3, 4, 5, 6, 7])
@pytest.mark.parametrize("mode", FC.MODES)
def test_never_more_filaments_than_asked_for(count, mode):
    mesh, rgb = shaded_ball()
    result = FC.reduce(rgb, mesh.area_faces, count=count, mode=mode)
    assert 1 <= len(result["palette"]) <= count
    assert set(np.unique(result["slots"])) == set(range(1, len(result["palette"]) + 1))
    assert abs(sum(e["share"] for e in result["palette"]) - 1.0) < 0.01
    shares = [e["share"] for e in result["palette"]]
    assert shares == sorted(shares, reverse=True), "filament 1 should cover the most surface"


def test_with_spools_to_spare_a_varied_colour_gets_a_second_one():
    mesh, rgb = shaded_ball()
    result = FC.reduce(rgb, mesh.area_faces, count=6, mode="families")
    assert sum(e["family"] == "blue" for e in result["palette"]) == 2
    assert "dark blue" in names(result)


def test_a_colour_count_is_never_invented():
    mesh, rgb = shaded_ball()
    result = FC.reduce(rgb, mesh.area_faces, count=6, mode="primary")
    assert len(result["palette"]) == 4
    assert "4 distinct colours" in result["notes"][0]


def test_primary_mode_snaps_to_standard_colours():
    mesh, rgb = shaded_ball()
    result = FC.reduce(rgb, mesh.area_faces, count=4, mode="primary")
    assert {e["hex"] for e in result["palette"]} <= set(FC.PRIMARY.values())


def test_too_few_filaments_says_what_was_merged():
    mesh, rgb = shaded_ball()
    result = FC.reduce(rgb, mesh.area_faces, count=2)
    assert len(result["palette"]) == 2
    assert any("merged into" in note for note in result["notes"])


def test_owned_filaments_are_the_only_colours_used():
    mesh, rgb = shaded_ball()
    owned = ["#0000FF", "#FFFFFF", "#FF0000", "#000000", "#FFFF00"]
    result = FC.reduce(rgb, mesh.area_faces, count=4, filaments=owned)
    used = [e["hex"] for e in result["palette"]]
    assert set(used) <= set(owned) and len(set(used)) == len(used)
    assert used[0] == "#0000FF" and "#FFFFFF" in used and "#FF0000" in used


def test_fewer_owned_filaments_than_colours_share_spools_and_say_so():
    mesh, rgb = shaded_ball()
    result = FC.reduce(rgb, mesh.area_faces, count=4, filaments=["#0000FF", "#FFFFFF"])
    assert len(result["palette"]) == 2
    assert any("share a spool" in note for note in result["notes"])


def test_a_boundary_face_takes_a_real_colour_not_a_blend():
    """Red and white samples must not average into a pink that needs its own spool."""
    samples = np.array([[[255, 0, 0], [255, 0, 0], [255, 255, 255], [255, 255, 255]]], dtype=np.uint8)
    picked = FC._medoid(samples)[0].tolist()
    assert picked in ([255, 0, 0], [255, 255, 255])


def test_colours_are_read_off_a_texture_through_the_uvs():
    image = Image.new("RGB", (64, 64), RED)
    image.paste(BLUE, (0, 0, 32, 64))                       # left half blue
    uv = np.array([[[0.1, 0.1], [0.2, 0.1], [0.1, 0.9]],    # wholly in the left half
                   [[0.8, 0.1], [0.9, 0.1], [0.8, 0.9]]])   # wholly in the right
    assert FC.from_texture(uv, image).tolist() == [list(BLUE), list(RED)]


def test_a_single_flat_colour_is_not_colour_information():
    mesh = trimesh.creation.box()
    mesh.visual.vertex_colors = np.tile([10, 200, 30, 255], (len(mesh.vertices), 1))
    assert FC.from_visual(mesh) is None


# ------------------------------------------------------------------ cleaning up
def test_specks_too_small_to_print_are_repainted():
    mesh, rgb = shaded_ball(subdivisions=5)
    result = FC.reduce(rgb, mesh.area_faces, count=4)
    clean = result["slots"]
    noisy = clean.copy()
    # Well inside the blue, so there is no question which colour surrounds each one.
    centre = mesh.triangles_center / 20.0
    inside = np.flatnonzero((np.abs(centre[:, 2]) < 0.3) & (centre[:, 0] < 0.5))
    specks = np.random.default_rng(3).choice(inside, 40, replace=False)
    noisy[specks] = noisy[specks] % 4 + 1
    fixed, repainted = FC.despeckle(mesh, noisy, min_detail_mm=0.8)
    assert repainted == 40 and np.array_equal(fixed, clean)


def test_real_areas_of_colour_are_left_alone():
    mesh, rgb = shaded_ball(subdivisions=5)
    slots = FC.reduce(rgb, mesh.area_faces, count=4)["slots"]
    fixed, repainted = FC.despeckle(mesh, slots, min_detail_mm=0.8)
    assert repainted == 0 and np.array_equal(fixed, slots)
    assert FC.despeckle(mesh, slots, min_detail_mm=0)[1] == 0


def test_splitting_gives_every_face_one_flat_colour_and_moves_nothing():
    mesh, rgb = shaded_ball()
    slots = FC.reduce(rgb, mesh.area_faces, count=4)["slots"]
    vertices, faces, vertex_slots, origin = FC.split_vertices(mesh.vertices, mesh.faces, slots)
    assert (vertex_slots[faces] == slots[:, None]).all()
    assert np.array_equal(vertices[faces], mesh.vertices[mesh.faces])
    assert np.array_equal(vertices[:len(mesh.vertices)], mesh.vertices), "existing indices must stay valid"
    assert np.array_equal(vertices, np.asarray(mesh.vertices)[origin])


def test_values_follow_the_surface_onto_a_simplified_mesh():
    mesh, _ = shaded_ball(subdivisions=5)
    values = (mesh.triangles_center[:, 2] > 0).astype(np.uint8) + 1
    coarse = trimesh.creation.icosphere(subdivisions=3, radius=20.0)
    carried = FC.carry(mesh, values, coarse)
    expected = (coarse.triangles_center[:, 2] > 0).astype(np.uint8) + 1
    assert (carried == expected).mean() > 0.97


# ------------------------------------------------------------------ export
@pytest.mark.parametrize("slot, code", [(1, "4"), (2, "8"), (3, "0C"), (4, "1C"), (5, "2C"),
                                        (6, "3C"), (7, "4C"), (8, "5C"), (16, "DC")])
def test_paint_codes_are_the_ones_bambu_studio_reads(slot, code):
    assert CE.paint_code(slot) == code


def banded_box():
    mesh = trimesh.creation.box(extents=[20, 20, 40]).subdivide().subdivide()
    slots = np.clip((mesh.triangles_center[:, 2] + 20) // 10 + 1, 1, 4).astype(np.uint8)
    palette = [{"slot": i + 1, "hex": colour, "name": name} for i, (colour, name) in enumerate(
        [("#1643A4", "blue"), ("#FAFAFA", "white"), ("#DC1E1E", "red"), ("#111111", "black")])]
    return mesh, slots, palette


def test_the_3mf_paints_every_triangle_with_its_filament(tmp_path):
    mesh, slots, palette = banded_box()
    path = str(tmp_path / "Tom & Jerry.3mf")
    CE.write_3mf(mesh, slots, palette, path)

    with zipfile.ZipFile(path) as archive:
        # No printer or filament settings on purpose: a file carrying them makes
        # Bambu Studio swap the user's printer for a "customised preset". The one
        # extra entry is Meshwright's own palette, which no slicer reads.
        assert sorted(archive.namelist()) == ["3D/3dmodel.model", CE.PALETTE_ENTRY,
                                              "[Content_Types].xml", "_rels/.rels"]
        xml = archive.read("3D/3dmodel.model").decode("utf-8")
    # Says who made it: claiming Bambu Studio only made it warn of an "old Bambu Studio" file.
    assert f'<metadata name="Application">Meshwright-{__version__}</metadata>' in xml
    assert "BambuStudio-" not in xml
    assert 'name="Tom &amp; Jerry"' in xml
    painted = re.findall(r'<triangle v1="\d+" v2="\d+" v3="\d+"(?: paint_color="(\w+)")?/>', xml)
    assert len(painted) == len(mesh.faces)
    expected = ["" if s == 1 else CE.paint_code(s) for s in slots]
    assert painted == expected, "filament 1 is left unpainted; every other face carries its code"

    back = trimesh.load(path, force="mesh")
    assert len(back.faces) == len(mesh.faces) and back.is_watertight
    assert np.allclose(back.bounds, mesh.bounds, atol=1e-5)


def test_every_painted_3mf_says_meshwright_made_it_and_still_names_each_part_filament(tmp_path):
    # Bambu Studio reads paint_color and model_settings.config whoever wrote the file; the
    # label only decides which notice it shows, and "old Bambu Studio" was the wrong one.
    from engine import material_areas as MA
    mesh = trimesh.creation.box((10.0, 10.0, 10.0))
    part = {"vertices": mesh.vertices, "faces": mesh.faces, "states": np.full(12, 2), "name": "Shell",
            "filament": 2, "hex": "#C9378C"}
    paths = [tmp_path / "plain.3mf", tmp_path / "parts.3mf", tmp_path / "skins.3mf"]
    CE.write_3mf(mesh, np.full(12, 2), [{"hex": "#009BC3"}, {"hex": "#C9378C"}], str(paths[0]))
    CE.write_parts_3mf([part], [{"hex": "#009BC3"}, {"hex": "#C9378C"}], str(paths[1]))
    MA.write_3mf([part], str(paths[2]))
    for path in paths:
        with zipfile.ZipFile(path) as archive:
            model = archive.read("3D/3dmodel.model").decode("utf-8")
            settings = archive.read("Metadata/model_settings.config").decode("utf-8") \
                if "Metadata/model_settings.config" in archive.namelist() else ""
        assert re.search(r'name="Application">([^<]*)<', model).group(1) == f"Meshwright-{__version__}", path.name
        assert "BambuStudio-" not in model and CE.PROJECT_SETTINGS not in str(archive.namelist())
        if path is not paths[0]:
            assert 'key="extruder" value="2"' in settings, path.name


def test_up_to_32_filaments_reduce_export_and_read_back(tmp_path):
    from engine import threemf
    mesh = trimesh.creation.box(extents=[20, 20, 60]).subdivide().subdivide().subdivide()
    band = np.arange(len(mesh.faces)) % 27                          # 27 clearly different colours, evenly
    table = np.array([[r, g, b] for r in (0, 128, 255) for g in (0, 128, 255) for b in (0, 128, 255)], dtype=np.uint8)
    out = FC.reduce(table[band], mesh.area_faces, count=24, mode="closest")
    assert len(out["palette"]) == 24 and int(out["slots"].max()) == 24
    path = str(tmp_path / "many.3mf")
    CE.write_3mf(mesh, out["slots"], out["palette"], path)
    back = threemf.read(path)
    assert back.face_rgb is not None and len(np.unique(back.face_rgb, axis=0)) == 24
    assert FC.MAX_FILAMENTS == 32 and FC.reduce(table[band], mesh.area_faces, count=40, mode="closest")["slots"].max() <= 32


def test_the_3mf_refuses_paint_that_does_not_fit_the_palette(tmp_path):
    mesh, slots, palette = banded_box()
    with pytest.raises(ValueError):
        CE.write_3mf(mesh, slots, palette[:2], str(tmp_path / "x.3mf"))
    with pytest.raises(ValueError):
        CE.write_3mf(mesh, slots[:-1], palette, str(tmp_path / "x.3mf"))


def test_the_obj_carries_flat_vertex_colours(tmp_path):
    mesh, slots, palette = banded_box()
    path = str(tmp_path / "bands.obj")
    CE.write_obj(mesh, slots, palette, path)
    back = trimesh.load(path, force="mesh", process=False)
    assert len(back.faces) == len(mesh.faces) and back.visual.kind == "vertex"
    face_colours = np.asarray(back.visual.vertex_colors)[back.faces][:, :, :3]
    assert (face_colours == face_colours[:, :1]).all(), "each face should be one flat colour"
    wanted = np.array([FC.hex_to_rgb(palette[s - 1]["hex"]) for s in slots])
    assert np.abs(face_colours[:, 0].astype(int) - wanted).max() <= 1


# ------------------------------------------------------------------ preview
def test_the_preview_sends_one_filament_per_vertex():
    import base64

    mesh, slots, _ = banded_box()
    preview = build_mesh_preview(mesh, face_slots=slots)
    vertex_slots = np.frombuffer(base64.b64decode(preview["paint_slots"]), dtype=np.uint8)
    vertices = np.frombuffer(base64.b64decode(preview["vertices"]), dtype=np.float32).reshape(-1, 3)
    faces = np.frombuffer(base64.b64decode(preview["faces"]), dtype=np.uint32).reshape(-1, 3)
    assert len(vertex_slots) == len(vertices)
    assert (vertex_slots[faces] == slots[:, None]).all()
    assert "paint_slots" not in build_mesh_preview(mesh)


# ------------------------------------------------------------------ the service
@pytest.fixture
def service():
    svc = MeshService(autosave=False)
    yield svc
    svc.close()


@pytest.fixture
def ball_file(tmp_path):
    mesh, rgb = shaded_ball(subdivisions=4)
    # Per-vertex colours in the file: each vertex takes the colour of a face using it.
    colours = np.zeros((len(mesh.vertices), 4), dtype=np.uint8)
    colours[:, 3] = 255
    z = mesh.vertices[:, 2] / 20.0
    colours[:, :3] = BLUE
    colours[z > 0.5, :3] = WHITE
    colours[z < -0.7, :3] = RED
    mesh.visual.vertex_colors = colours
    path = str(tmp_path / "ball.ply")
    mesh.export(path)
    return path


def test_a_vertex_coloured_file_keeps_its_colours_on_opening(service, ball_file):
    result = service.load(ball_file)
    own = result["colours"].pop("own")
    assert own and result["colours"] == {"available": True, "source": "model", "paint": None}
    assert service.current.rgb.shape == (len(service.mesh.faces), 3)


def test_a_model_without_colour_says_what_to_do(service):
    service.load_demo()
    assert service.colour_info()["colours"]["available"] is False
    with pytest.raises(ServiceError) as why:
        service.reduce_colours(4)
    assert "texture or vertex colours" in str(why.value)


def test_reducing_is_one_undoable_step_that_leaves_the_mesh_alone(service, ball_file):
    service.load(ball_file)
    before = service.mesh
    result = service.reduce_colours(4, "families")
    paint = result["colours"]["paint"]
    assert [e["family"] for e in paint["palette"]] == ["blue", "white", "red"]
    assert "paint_slots" in result["preview"] and result["can_undo"]
    assert service.mesh is before, "painting must not copy or change the geometry"
    assert "slots" not in paint, "the per-face array stays in the engine"

    assert service.undo()["colours"]["paint"] is None
    assert service.redo()["colours"]["paint"]["count"] == 3


def test_changing_a_spool_colour_sends_no_geometry(service, ball_file):
    service.load(ball_file)
    service.reduce_colours(4)
    result = service.set_filament_colour(1, "#00f")
    assert "preview" not in result
    assert result["colours"]["paint"]["palette"][0]["hex"] == "#0000FF"
    assert result["colours"]["paint"]["palette"][0]["name"] == "blue"
    with pytest.raises(ServiceError):
        service.set_filament_colour(1, "not a colour")


def test_merging_two_filaments_leaves_one_fewer(service, ball_file):
    service.load(ball_file)
    service.reduce_colours(4)
    palette = service.merge_colours(3, 1)["colours"]["paint"]["palette"]
    assert [e["slot"] for e in palette] == [1, 2]
    assert abs(sum(e["share"] for e in palette) - 1.0) < 0.01
    assert set(np.unique(service.current.paint["slots"])) == {1, 2}
    with pytest.raises(ServiceError):
        service.merge_colours(1, 1)


def test_paint_survives_simplifying_and_stays_where_it_was(service, ball_file):
    service.load(ball_file)
    service.reduce_colours(4)
    before = {e["name"]: e["share"] for e in service.current.paint["palette"]}
    result = service.simplify(0.4)
    assert result["success"]
    paint = service.current.paint
    assert len(paint["slots"]) == len(service.mesh.faces)
    after = {e["name"]: e["share"] for e in paint["palette"]}
    assert after.keys() == before.keys()
    assert all(abs(after[name] - before[name]) < 0.03 for name in before)
    # White was the top cap: it should still be on top.
    white = next(e["slot"] for e in paint["palette"] if e["name"] == "white")
    top = service.mesh.triangles_center[:, 2] > service.mesh.bounds[1][2] * 0.5 + service.mesh.bounds[0][2] * 0.5 + 12
    assert (paint["slots"][top] == white).all()


def test_paint_follows_a_rotation_and_goes_with_a_revert(service, ball_file):
    service.load(ball_file)
    service.reduce_colours(4)
    slots = service.current.paint["slots"]
    service.rotate([[1, 0, 0], [0, 0, -1], [0, 1, 0]])
    assert service.current.paint["slots"] is slots
    reverted = service.revert()["colours"]
    assert reverted["paint"] is None and reverted["source"] == "model" and reverted["own"]


def test_export_writes_paint_to_3mf_and_warns_for_stl(service, ball_file, tmp_path):
    logged = []
    service.log = lambda message, level="info": logged.append((level, message))
    service.load(ball_file)
    service.reduce_colours(4)

    out = str(tmp_path / "ball.3mf")
    result = service.export_model(out, "3mf")["result"]
    assert result["filaments"] == 3 and [e["name"] for e in result["palette"]] == ["blue", "white", "red"]
    with zipfile.ZipFile(out) as archive:
        xml = archive.read("3D/3dmodel.model").decode("utf-8")
    assert set(re.findall(r'paint_color="(\w+)"', xml)) == {"8", "0C"}

    service.export_model(str(tmp_path / "ball.stl"), "stl")
    assert any(level == "warn" and "Slicers do not read colour from an STL" in message for level, message in logged)

    service.clear_colours()
    service.export_model(out, "3mf")
    with zipfile.ZipFile(out) as archive:
        assert not any(name == "3D/3dmodel.model" and b"paint_color" in archive.read(name)
                       for name in archive.namelist())


def test_a_textured_model_is_reduced_from_its_texture(service, tmp_path):
    box = trimesh.creation.box(extents=[30, 30, 30])
    image = Image.new("RGB", (64, 64), RED)
    image.paste(BLUE, (0, 0, 32, 64))
    uv = np.column_stack([(box.vertices[:, 0] > 0) * 0.5 + 0.25, np.full(len(box.vertices), 0.5)])
    box.visual = trimesh.visual.TextureVisuals(uv=uv, image=image)
    path = str(tmp_path / "box.glb")
    box.export(path)

    assert service.load(path)["colours"]["source"] == "texture"
    palette = service.reduce_colours(3, "primary", min_detail_mm=0)["colours"]["paint"]["palette"]
    assert {e["hex"] for e in palette} == {FC.PRIMARY["red"], FC.PRIMARY["blue"]}


def test_the_p3c_is_on_the_printer_list_with_its_seven_heads():
    from engine import printers

    p3c = next(m for m in printers.catalogue()["machines"] if m["model"] == "P3C")
    assert p3c["maker"] == "Bambu Lab" and p3c["build_mm"] == [256, 256, 260] and p3c["filaments"] == 7


def test_a_stray_image_in_the_folder_does_not_replace_the_models_own_colours(service, ball_file):
    """Vertex colours are the file's own; a picture lying beside it is not."""
    Image.new("RGB", (32, 32), (90, 90, 90)).save(os.path.join(os.path.dirname(ball_file), "ball_albedo.png"))
    assert service.load(ball_file)["colours"]["source"] == "model"
    palette = service.reduce_colours(4)["colours"]["paint"]["palette"]
    assert [e["family"] for e in palette] == ["blue", "white", "red"]


# ------------------------------------------------------------------ what gives way
def two_blues_and_a_little_red():
    """Two large shades of blue and a red covering half a percent of the surface."""
    rgb = np.zeros((2000, 3), dtype=np.uint8)
    rgb[:1000] = (40, 90, 200)
    rgb[1000:1990] = (30, 60, 140)
    rgb[1990:] = (205, 35, 35)
    return rgb, np.ones(2000)


@pytest.mark.parametrize("mode", ["closest", "families"])
def test_by_difference_a_small_red_is_kept_ahead_of_a_second_blue(mode):
    rgb, area = two_blues_and_a_little_red()
    result = FC.reduce(rgb, area, count=2, mode=mode, priority="difference")
    families = sorted(e["family"] for e in result["palette"])
    assert families == ["blue", "red"], families
    red = next(e["slot"] for e in result["palette"] if e["family"] == "red")
    assert (result["slots"][1990:] == red).all() and (result["slots"][:1990] != red).all()


def test_by_area_the_closest_match_spends_both_filaments_on_the_blues():
    rgb, area = two_blues_and_a_little_red()
    result = FC.reduce(rgb, area, count=2, mode="closest", priority="area")
    assert [e["family"] for e in result["palette"]] == ["blue", "blue"]


def test_by_difference_noise_is_still_not_a_colour():
    rgb, area = two_blues_and_a_little_red()
    rgb[1990:] = (40, 90, 200)
    rgb[0] = (205, 35, 35)                                # one face in two thousand
    result = FC.reduce(rgb, area, count=2, mode="closest", priority="difference")
    assert [e["family"] for e in result["palette"]] == ["blue", "blue"]


def test_what_was_painted_by_hand_is_the_colour_when_reducing_again(service, ball_file):
    service.load(ball_file)
    service.reduce_colours(3, min_detail_mm=0)
    green = service.add_filament("#20a040")["colours"]["paint"]["count"]
    centre = service.mesh.triangles_center
    spot = centre[np.argmax(centre[:, 0])]
    service.brush_colours([spot.tolist()], 3.0, green)
    painted = service.current.paint["slots"] == green
    assert 0 < painted.sum() < len(painted) * 0.05

    again = service.reduce_colours(4, min_detail_mm=0.8, priority="difference")
    palette = again["colours"]["paint"]["palette"]
    slot = next(e["slot"] for e in palette if e["family"] == "green")
    assert (service.current.paint["slots"][painted] == slot).all(), "the brushed patch is still green"
    assert any("by hand" in note for note in again["colours"]["paint"]["notes"])


# ------------------------------------------------------------------ walls
@pytest.fixture
def thin_plate_file(tmp_path):
    plate = trimesh.creation.box(extents=[30, 30, 0.4])
    for _ in range(3):
        plate = plate.subdivide()
    colours = np.tile(np.array([*BLUE, 255], dtype=np.uint8), (len(plate.vertices), 1))
    colours[plate.vertices[:, 0] > 0] = [*RED, 255]
    plate.visual.vertex_colors = colours
    path = str(tmp_path / "plate.ply")
    plate.export(path)
    return path


def test_walls_are_checked_against_two_nozzle_widths_by_default(service, thin_plate_file):
    import json

    service.load(thin_plate_file)
    walls = service.wall_check()["walls"]
    json.dumps(walls)                                     # crosses the bridge as it is
    assert walls["available"] and walls["min_wall_mm"] == 0.8
    assert walls["thinnest_mm"] == pytest.approx(0.4, abs=0.01) and walls["thin_share"] > 0.9
    assert service.wall_check(nozzle_mm=0.2)["walls"]["thin_share"] == 0, "0.4 mm is two lines of a 0.2 nozzle"


def test_thickening_keeps_every_face_and_its_colour(service, thin_plate_file):
    service.load(thin_plate_file)
    service.reduce_colours(3, min_detail_mm=0)
    slots, faces = service.current.paint["slots"].copy(), service.mesh.faces.copy()

    result = service.thicken_walls()
    assert result["success"] and result["walls"]["changed"]
    assert result["walls"]["after"]["thinnest_mm"] >= 0.8
    assert np.array_equal(service.mesh.faces, faces) and service.mesh.is_watertight
    assert np.array_equal(service.current.paint["slots"], slots)
    assert service.thicken_walls().get("unchanged") is True
    service.undo()
    assert service.mesh.extents[2] == pytest.approx(0.4)


@pytest.fixture
def metres_file(tmp_path):
    """A 150 mm box with 2 mm walls, written the way a metres file arrives: 0.15 across."""
    outer = trimesh.creation.box(extents=[0.15, 0.08, 0.002])
    for _ in range(3):
        outer = outer.subdivide()
    colours = np.tile(np.array([*BLUE, 255], dtype=np.uint8), (len(outer.vertices), 1))
    colours[outer.vertices[:, 0] > 0] = [*RED, 255]
    outer.visual.vertex_colors = colours
    path = str(tmp_path / "metres.ply")
    outer.export(path)
    return path


def test_a_model_in_metres_is_told_its_size_is_wrong_not_its_walls(service, metres_file):
    import json

    service.load(metres_file)
    walls = service.wall_check()["walls"]
    json.dumps(walls)
    assert walls["available"] is False
    small = walls["too_small"]
    assert small["size_mm"] == pytest.approx(0.15) and small["suggested_mm"] == 150.0
    assert small["suggested_unit"] == "metres" and "Set its real size" in walls["reason"]
    with pytest.raises(ServiceError) as why:
        service.thicken_walls()                      # swelling 0.15 mm into a blob is not a fix
    assert "size" in str(why.value)


def test_setting_the_size_keeps_faces_and_colours_and_makes_walls_measurable(service, metres_file):
    service.load(metres_file)
    service.reduce_colours(3, min_detail_mm=0)
    slots, faces = service.current.paint["slots"].copy(), service.mesh.faces.copy()

    result = service.set_size(150)
    assert result["success"] and service.mesh.extents.max() == pytest.approx(150.0)
    assert np.array_equal(service.mesh.faces, faces)
    assert np.array_equal(service.current.paint["slots"], slots)
    walls = service.wall_check()["walls"]
    assert walls["available"] and walls["thinnest_mm"] == pytest.approx(2.0, abs=0.02)
    assert walls["thin_share"] == 0
    assert service.set_size(150).get("unchanged") is True
    with pytest.raises(ServiceError):
        service.set_size(0)
    service.undo()
    assert service.mesh.extents.max() == pytest.approx(0.15)


def test_a_small_but_real_model_is_still_measured(service, tmp_path):
    cube = trimesh.creation.box(extents=[12, 12, 12])
    path = str(tmp_path / "cube.stl")
    cube.export(path)
    service.load(path)
    assert service.wall_check()["walls"]["available"] is True


def test_an_open_model_is_told_to_repair_first(service):
    service.load_demo()
    walls = service.wall_check()["walls"]
    assert walls["available"] is False and "Run Repair first" in walls["reason"]
    with pytest.raises(ServiceError) as why:
        service.thicken_walls()
    assert "Run Repair first" in str(why.value)


def test_a_sawtooth_edge_is_straightened_and_a_straight_one_is_left():
    mesh = trimesh.creation.icosphere(subdivisions=5, radius=20.0)
    z = mesh.triangles_center[:, 2]
    straight = (z > 0).astype(np.uint8) + 1
    assert FC.smooth_boundaries(mesh, straight)[1] <= len(mesh.faces) * 0.01

    # Teeth: faces just below the line whose neighbours are mostly above it, flipped.
    toothed = straight.copy()
    rng = np.random.default_rng(5)
    near = np.flatnonzero((z > 0.6) & (z < 2.5))
    flipped = rng.choice(near, len(near) // 6, replace=False)
    toothed[flipped] = 1
    fixed, repainted = FC.smooth_boundaries(mesh, toothed)
    assert repainted > 0
    assert (fixed != straight).sum() < (toothed != straight).sum() * 0.35


def test_the_note_names_everything_that_was_merged_with_the_right_grammar():
    mesh, rgb = shaded_ball()
    notes = " ".join(FC.reduce(rgb, mesh.area_faces, count=2)["notes"])
    assert " was merged into " in notes or " were merged into " in notes
    assert "), " not in notes or " were merged into " in notes


# ------------------------------------------------------------------ coarse meshes
def logo_box(tmp_path):
    """A twelve-triangle box wearing a texture with a red disc on white: far more
    detail in the picture than there are triangles to hold it."""
    from PIL import ImageDraw

    box = trimesh.creation.box(extents=[40, 40, 40])
    image = Image.new("RGB", (256, 256), WHITE)
    ImageDraw.Draw(image).ellipse((64, 64, 192, 192), fill=RED)
    uv = (box.vertices[:, :2] / 40.0) + 0.5
    box.visual = trimesh.visual.TextureVisuals(uv=uv, image=image)
    path = str(tmp_path / "logo.glb")
    box.export(path)
    return path


def test_refining_changes_no_shape_and_opens_no_crack():
    box = trimesh.creation.box(extents=[40, 40, 40])
    uv = np.random.default_rng(0).uniform(0, 1, (12, 3, 2))
    fine, fine_uv, levels = FC.refine(box, uv, edge_mm=4.0)
    assert levels >= 3 and len(fine.faces) == 12 * 4 ** levels == len(fine_uv)
    assert fine.is_watertight and fine.volume == pytest.approx(box.volume)
    # Each of the four children's UVs lie inside the parent's UV triangle: its centroid is theirs.
    assert np.allclose(fine_uv.reshape(12, -1, 2).mean(axis=1), uv.mean(axis=1), atol=1e-6)
    same, same_uv, none = FC.refine(fine, fine_uv, edge_mm=1000.0)
    assert none == 0 and same is fine and same_uv is fine_uv


def test_a_logo_on_a_coarse_box_keeps_its_outline(service, tmp_path):
    result = service.load(logo_box(tmp_path))
    assert result["stats"]["face_count"] == 12
    result = service.reduce_colours(2)
    paint = result["colours"]["paint"]
    assert len(service.mesh.faces) > 10_000 and service.mesh.is_watertight
    assert service.mesh.volume == pytest.approx(40 ** 3, rel=1e-6)
    assert any("split" in note and "shape is unchanged" in note for note in paint["notes"])
    assert [e["family"] for e in paint["palette"]] == ["white", "red"]
    # The disc is a quarter of the texture's width in radius, on the top and bottom faces.
    centres = service.mesh.triangles_center
    # (A GLB is Y-up and Meshwright stands it up, so the file's Z faces are now the Y ones.)
    top = np.abs(centres[:, 1]) > 19.99
    inside = np.hypot(centres[top, 0], centres[top, 2]) < 9.0
    outside = np.hypot(centres[top, 0], centres[top, 2]) > 11.0
    assert inside.sum() > 50 and outside.sum() > 50
    red = next(e["slot"] for e in paint["palette"] if e["family"] == "red")
    slots = service.current.paint["slots"][top]
    assert (slots[inside] == red).all() and (slots[outside] != red).all()
    # One undo takes the paint off, a second puts the twelve triangles back.
    service.undo()
    assert len(service.undo()["stats"]) and len(service.mesh.faces) == 12


def test_a_dense_model_is_not_split(service, ball_file):
    service.load(ball_file)
    faces = len(service.mesh.faces)
    service.reduce_colours(4)
    assert len(service.mesh.faces) == faces


# ------------------------------------------------------------------ choosing by hand
def test_a_slate_grey_is_a_grey_and_merges_with_black_before_blue():
    lab = FC.srgb_to_oklab(np.array([(74, 98, 123), (61, 79, 100), (84, 175, 236), (31, 58, 95)]))
    assert [FC.FAMILIES[i] for i in FC.family_of(lab)] == ["grey", "grey", "blue", "blue"]
    # A black creature with a slate hide and a blue glow, down to two filaments:
    rgb = np.array([(22, 25, 29)] * 45 + [(82, 97, 114)] * 23 + [(72, 141, 192)] * 22 + [(144, 234, 250)] * 10,
                   dtype=np.uint8)
    palette = FC.reduce(rgb, np.ones(len(rgb)), count=2)["palette"]
    assert [e["family"] for e in palette] == ["black", "blue"]


def test_hue_ranges_read_like_a_colour_picker_and_wrap_through_red():
    hsv = FC.face_hsv(np.array([(255, 0, 0), (255, 255, 0), (0, 0, 255), (128, 128, 128), (255, 0, 40)]))
    assert np.allclose(hsv[:3, 0], [0, 60, 240]) and hsv[3, 1] == 0
    assert FC.in_range(hsv, hue=(330, 30)).tolist() == [True, False, False, False, True]
    assert FC.in_range(hsv, hue=(200, 260)).tolist() == [False, False, True, False, False]
    assert FC.in_range(hsv, hue=(0, 360)).tolist() == [True, True, True, False, True], "grey has no hue"
    assert FC.in_range(hsv, brightness=(0, 60)).tolist() == [False, False, False, True, False]


def test_swatches_cover_every_face_and_are_few():
    mesh, rgb = shaded_ball()
    swatch, table = FC.swatches(rgb, mesh.area_faces)
    assert 2 <= len(table) <= FC.SWATCHES and swatch.min() >= 1 and swatch.max() == len(table)
    assert abs(sum(e["share"] for e in table) - 1.0) < 0.01
    assert {"id", "hex", "name", "hue", "saturation", "brightness", "share"} <= set(table[0])


@pytest.fixture
def painted(service, ball_file):
    service.load(ball_file)
    result = service.reduce_colours(4)
    return service, result["colours"]["paint"]


def shares(result):
    return {e["slot"]: e["share"] for e in result["colours"]["paint"]["palette"]}


def test_the_colour_list_says_where_each_colour_goes_and_can_be_reassigned(painted):
    service, paint = painted
    assert all(1 <= s["slot"] <= 3 for s in paint["swatches"])
    assert "swatch" not in paint and "auto" not in paint, "per-face arrays stay in the engine"
    red = next(e["slot"] for e in paint["palette"] if e["family"] == "red")
    reds = [s["id"] for s in paint["swatches"] if s["slot"] == red]
    result = service.assign_swatch(reds[0], 1)
    assert "paint_slots" in result["preview"]
    assert next(s for s in result["colours"]["paint"]["swatches"] if s["id"] == reds[0])["slot"] == 1
    assert shares(result)[red] < next(e["share"] for e in paint["palette"] if e["slot"] == red)
    assert service.undo()["colours"]["paint"]["palette"][red - 1]["share"] > 0


def test_a_hue_range_sends_those_colours_to_one_filament(painted):
    service, paint = painted
    red = next(e["slot"] for e in paint["palette"] if e["family"] == "red")
    blue = next(e["slot"] for e in paint["palette"] if e["family"] == "blue")
    result = service.recolour(red, {"hue": [200, 260]})
    assert shares(result)[blue] == 0 and result["repainted"] > 0
    assert len(result["colours"]["paint"]["palette"]) == 3, "an emptied filament is kept until merged away"
    again = service.recolour(red, {"hue": [200, 260]})
    assert again["unchanged"] and "already" in again["reason"]
    nothing = service.recolour(red, {"hue": [100, 140]})
    assert nothing["unchanged"] and "Nothing on the model matches" in nothing["reason"]
    with pytest.raises(ServiceError):
        service.recolour(red, None)


def test_a_filament_can_be_added_and_brushed_on(painted):
    service, paint = painted
    added = service.add_filament("#00C000")
    assert "preview" not in added
    green = added["colours"]["paint"]["palette"][-1]
    assert green["slot"] == 4 and green["name"] == "green" and green["share"] == 0

    top = [0.0, 0.0, 20.0]
    result = service.brush_colours([top], 5.0, 4)
    assert 0 < shares(result)[4] < 0.1
    slots = service.current.paint["slots"]
    centres = service.mesh.triangles_center
    assert (np.linalg.norm(centres[slots == 4] - top, axis=1) <= 5.0 + 1e-6).all()

    # Limited to the blues, a stroke over the white cap changes nothing...
    assert service.brush_colours([top], 5.0, 1, {"hue": [200, 260]}).get("unchanged")
    # ...and "put back" returns the cap to what was first chosen.
    back = service.brush_colours([top], 6.0, 0)
    assert shares(back)[4] == 0
    assert (service.current.paint["slots"] == service.current.paint["auto"]).all()


def test_replace_colour_changes_only_that_colour_under_the_brush(painted):
    """Brushing across where white meets blue, replacing white with green: every white face the
    brush covers turns green; the blue under the very same stroke, and everything else, stays."""
    service, paint = painted
    white = next(e["slot"] for e in paint["palette"] if e["family"] == "white")
    blue = next(e["slot"] for e in paint["palette"] if e["family"] == "blue")
    green = service.add_filament("#00C000")["colours"]["paint"]["palette"][-1]["slot"]
    before = service.current.paint["slots"].copy()
    centres = np.asarray(service.mesh.triangles_center)

    # A white face that touches the blue: the stroke covers some of both.
    blue_tree = cKDTree(centres[before == blue])
    whites = np.flatnonzero(before == white)
    edge = centres[whites[np.argmin(blue_tree.query(centres[whites])[0])]]
    radius = 6.0
    under = np.linalg.norm(centres - edge, axis=1) <= radius
    assert (before[under] == white).any() and (before[under] == blue).any(), "the stroke must cross the edge"

    result = service.brush_colours([edge.tolist()], radius, green, {"filament": white})
    after = service.current.paint["slots"]
    changed = after != before
    assert changed.any() and result["repainted"] == int(changed.sum())
    assert (before[changed] == white).all() and (after[changed] == green).all(), "only white became green"
    assert (after[before == blue] == blue).all(), "not one blue face changed, even under the brush"
    assert not changed[~under].any(), "nothing outside the brush changed"
    assert not (after[under] == white).any(), "no white is left inside the brush"
    service.undo()
    assert (service.current.paint["slots"] == before).all(), "one stroke, one undo"


def test_a_replace_stroke_that_misses_the_colour_says_so(painted):
    service, paint = painted
    white = next(e["slot"] for e in paint["palette"] if e["family"] == "white")
    blue = next(e["slot"] for e in paint["palette"] if e["family"] == "blue")
    centres = np.asarray(service.mesh.triangles_center)
    slots = service.current.paint["slots"]
    # The middle of the blue, well away from any white.
    blues = np.flatnonzero(slots == blue)
    far = centres[blues[np.argmax(cKDTree(centres[slots == white]).query(centres[blues])[0])]]
    result = service.brush_colours([far.tolist()], 1.0, blue, {"filament": white})
    name = paint["palette"][white - 1]["name"]
    assert result["unchanged"] and f"did not pass over any {name} (filament {white})" in result["reason"]
    assert (service.current.paint["slots"] == slots).all()


def test_a_tiny_brush_still_paints_the_face_under_it(painted):
    service, _ = painted
    service.add_filament("#00C000")
    assert service.brush_colours([[0, 0, 20.0]], 1e-6, 4)["repainted"] >= 1
    with pytest.raises(ServiceError):
        service.brush_colours([], 1.0, 4)


def test_fill_claims_one_patch_up_to_its_edge(painted):
    service, paint = painted
    white = next(e["slot"] for e in paint["palette"] if e["family"] == "white")
    cap = int((service.current.paint["slots"] == white).sum())
    service.add_filament("#00C000")
    result = service.fill_colours([0, 0, 20.0], 4)
    assert result["repainted"] == cap and shares(result)[white] == 0


def test_merging_renumbers_what_put_back_restores(painted):
    service, paint = painted
    service.merge_colours(1, 2)
    now = service.current.paint
    assert len(now["palette"]) == 2 and now["slots"].max() == 2 and now["auto"].max() == 2
    assert (now["slots"] == now["auto"]).all()


def test_hand_painting_survives_a_repair_style_change(painted):
    service, _ = painted
    service.add_filament("#00C000")
    service.brush_colours([[0, 0, 20.0]], 5.0, 4)
    before = shares(service.colour_info())[4]
    result = service.simplify(0.5) if hasattr(service, "simplify") else None
    if result is None or not result.get("success"):
        pytest.skip("no simplify on this build")
    paint = service.current.paint
    assert len(paint["slots"]) == len(paint["swatch"]) == len(paint["auto"]) == len(service.mesh.faces)
    assert abs(shares(result)[4] - before) < 0.02
    assert len(result["colours"]["paint"]["palette"]) == 4


def test_tidy_removes_a_speck_painted_by_hand(painted):
    service, _ = painted
    service.brush_colours([[20.0, 0, 0]], 1e-6, 2)          # one stray face in the middle of the blue
    result = service.tidy_colours(0.8)
    assert result["repainted"] >= 1
    assert service.tidy_colours(0.8).get("unchanged")


def test_a_model_in_metres_does_not_lose_its_colours_to_the_speck_filter(service, tmp_path):
    mesh, _ = shaded_ball(subdivisions=4)
    colours = np.zeros((len(mesh.vertices), 4), dtype=np.uint8)
    colours[:, 3] = 255
    colours[:, :3] = BLUE
    colours[mesh.vertices[:, 2] > 10, :3] = WHITE
    mesh.visual.vertex_colors = colours
    mesh.apply_scale(0.001)
    path = str(tmp_path / "small.ply")
    mesh.export(path)
    service.load(path)
    paint = service.reduce_colours(4)["colours"]["paint"]
    assert [e["family"] for e in paint["palette"]] == ["blue", "white"]
    assert any("metres or inches" in note for note in paint["notes"])


def test_a_small_model_in_millimetres_is_not_called_metres_or_inches(service, tmp_path):
    box = trimesh.creation.box(extents=(40, 40, 30)).subdivide().subdivide()
    colours = np.zeros((len(box.vertices), 4), dtype=np.uint8)
    colours[:, 3] = 255
    colours[:, :3] = BLUE
    colours[box.vertices[:, 0] > 0, :3] = WHITE
    box.visual.vertex_colors = colours
    path = str(tmp_path / "box40.ply")
    box.export(path)
    logged = []
    service.log = lambda message, level="info": logged.append(message)
    service.load(path)
    notes = service.reduce_colours(4)["colours"]["paint"]["notes"]
    service.tidy_colours(0.8)
    said = notes + logged
    assert not any("metres or inches" in line for line in said)
    # The limit still follows the model's size, and the note says so and what to do.
    assert any("40 mm across" in line and "0.4 mm" in line and "Scale" in line for line in said)


def test_painting_reuses_the_display_copy_between_strokes(painted):
    service, _ = painted
    service.brush_colours([[0, 0, 20.0]], 5.0, 1)
    base = service._preview_cache["base"]
    service.brush_colours([[0, 0, -20.0]], 5.0, 1)
    assert service._preview_cache["base"] is base


# ------------------------------------------------------------------ colour in an STL
def test_an_stl_remembers_the_filament_colours_exactly(service, ball_file, tmp_path):
    service.load(ball_file)
    service.reduce_colours(3, min_detail_mm=0)
    service.set_filament_colour(2, "#F3E9D7")                      # not a colour five bits can hold
    palette = [e["hex"] for e in service.current.paint["palette"]]
    shares = [e["share"] for e in service.current.paint["palette"]]
    faces = len(service.mesh.faces)
    path = str(tmp_path / "ball.stl")
    result = service.export_model(path, "stl", align_origin=False)["result"]
    assert result["stl_colours"] == 3
    assert os.path.getsize(path) == 84 + 50 * faces, "an ordinary binary STL to everything else"
    assert len(trimesh.load(path).faces) == faces

    back = MeshService(autosave=False)
    try:
        loaded = back.load(path)
        assert loaded["colours"]["source"] == "model"
        found = {FC.rgb_to_hex(c) for c in np.unique(back.current.rgb, axis=0)}
        assert found == set(palette)
        again = back.reduce_colours(3, min_detail_mm=0)["colours"]["paint"]["palette"]
        assert sorted(e["hex"] for e in again) == sorted(palette)
        assert sorted(e["share"] for e in again) == pytest.approx(sorted(shares), abs=0.002)
    finally:
        back.close()


def test_an_stl_keeps_a_models_own_colours_without_any_reduction(service, ball_file, tmp_path):
    service.load(ball_file)
    path = str(tmp_path / "own.stl")
    service.export_model(path, "stl")
    saved = CE.read_stl_colours(path)
    assert saved is not None and len(saved) == len(service.mesh.faces)
    assert np.abs(saved.astype(int) - service.current.rgb.astype(int)).max() <= 8      # five bits a channel


def test_a_plain_stl_has_no_colours_to_read(tmp_path):
    path = str(tmp_path / "plain.stl")
    trimesh.creation.box().export(path)
    assert CE.read_stl_colours(path) is None
    ascii_path = str(tmp_path / "ascii.stl")
    trimesh.creation.box().export(ascii_path, file_type="stl_ascii")
    assert CE.read_stl_colours(ascii_path) is None


def test_a_model_with_its_own_colours_is_shown_in_them_before_any_reduction(service, ball_file):
    import base64

    loaded = service.load(ball_file)
    own = loaded["colours"]["own"]
    assert {FC.name_of(FC.hex_to_rgb(e["hex"])) for e in own} >= {"blue", "white", "red"}
    slots = np.frombuffer(base64.b64decode(loaded["preview"]["paint_slots"]), dtype=np.uint8)
    assert set(np.unique(slots)) <= {e["slot"] for e in own}
    reduced = service.reduce_colours(3)
    assert "own" not in reduced["colours"], "once painted, the filaments are what is shown"
    assert "own" in service.clear_colours()["colours"]


def test_by_difference_a_muted_accent_beats_another_shade_of_grey():
    """A grey robot with a little muted brown: four greys is not 'the most different colours'."""
    rgb = np.zeros((4000, 3), dtype=np.uint8)
    rgb[:1000] = (22, 23, 25)
    rgb[1000:2000] = (64, 64, 69)
    rgb[2000:3000] = (108, 110, 116)
    rgb[3000:3900] = (164, 167, 173)
    rgb[3900:] = (128, 94, 74)
    result = FC.reduce(rgb, np.ones(4000), count=4, mode="closest", priority="difference")
    brown = np.unique(result["slots"][3900:])
    assert len(brown) == 1 and not (result["slots"][:3900] == brown[0]).any(), "the brown has a filament of its own"
