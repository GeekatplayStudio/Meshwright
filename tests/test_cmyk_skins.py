"""
Full colour with a backing that suits each colour (engine/cmyk/skins.py): the mixes painted on
the surface, white under the light colours and black under the dark ones as parts of their own.
"""
import json
import re
import zipfile

import numpy as np
import pytest
import trimesh

from engine import colour_export as CE
from engine import colour_math as CM
from engine import printers, threemf
from engine.cmyk import export as MIXOUT
from engine.cmyk import skins as SKINS

P3C, A1_MINI = "bambu lab|p3c", "bambu lab|a1 mini"
LIGHT, DARK = "#E8B8C8", "#3A2A30"          # a pastel pink over a dark brown


@pytest.fixture(autouse=True)
def scratch_settings(tmp_path, monkeypatch):
    """Settings and save history in the test's own folder, never the real ones."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setattr(printers, "_installed", list)


@pytest.fixture
def svc():
    from engine.service import MeshService
    service = MeshService(autosave=False)
    service.remember_saves = False
    yield service
    service.close()


def _box(tmp_path, size=20.0, name="box.ply"):
    """A box standing on z = 0, light above half its height and dark below."""
    mesh = trimesh.creation.box((size, size, size))
    mesh.apply_translation((0, 0, size / 2))
    for _ in range(3):
        mesh = mesh.subdivide()
    colours = np.full((len(mesh.vertices), 4), 255, np.uint8)
    colours[:, :3] = np.round(CM.hex_to_rgb(LIGHT)).astype(np.uint8)
    colours[mesh.vertices[:, 2] <= size / 2 + 1e-9, :3] = np.round(CM.hex_to_rgb(DARK)).astype(np.uint8)
    mesh.visual.vertex_colors = colours
    path = tmp_path / name
    mesh.export(path)
    return str(path)


def _parts(path):
    """[(name, vertices, faces, states)] of the file's part objects, in order (state 0: unpainted)."""
    with zipfile.ZipFile(path) as archive:
        model = archive.read("3D/3dmodel.model").decode("utf-8")
    out = []
    for name, body in re.findall(r'<object id="\d+" name="([^"]*)" type="model">\s*<mesh>(.*?)</mesh>', model, re.S):
        v = np.array(re.findall(r'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"', body), dtype=float)
        tri = re.findall(r'<triangle v1="(\d+)" v2="(\d+)" v3="(\d+)"(?: paint_color="([0-9A-F]+)")?', body)
        f = np.array([x[:3] for x in tri], dtype=int)
        states = np.array([threemf.paint_state(x[3]) if x[3] else 0 for x in tri], dtype=int)
        out.append((name, v, f, states))
    return out


def _area(v, f):
    tri = v[f]
    return 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)


def test_white_goes_under_the_light_colour_and_black_under_the_dark_as_two_parts(svc, tmp_path):
    svc.load(_box(tmp_path))
    svc.full_colour(0, 0, P3C)
    before = (svc.current.id, len(svc._states))
    out = svc.export_full_colour(str(tmp_path / "skins.3mf"), P3C, "mixed", backing="matched")
    assert out["success"] and (svc.current.id, len(svc._states)) == before, "the model is not changed"
    skins = out["skins"]
    assert skins["colour_mm"] == SKINS.COLOUR_MM and skins["backing_mm"] == SKINS.BACKING_MM
    assert skins["white"]["tool"] == 4 and skins["black"]["tool"] == 5
    assert skins["white_share"] == pytest.approx(0.5, abs=0.15) and skins["zone"] in ("white", "black")

    parts = _parts(out["path"])
    assert len(parts) == 2
    meshes = [trimesh.Trimesh(v, f, process=True) for _, v, f, _ in parts]
    assert all(m.is_watertight for m in meshes)
    model = svc.current.mesh
    assert sum(m.volume for m in meshes) == pytest.approx(model.volume, rel=1e-3), "the parts add up to the model"

    # The model's own surface keeps its paint, triangle area for triangle area, state by state.
    plan = svc._full_export_plan(svc.current, P3C, "mixed", 0, 0, "matched")
    own = np.asarray(plan["states"])[np.clip(svc.current.paint["slots"] - 1, 0, None)]
    want = np.bincount(own, weights=model.area_faces)
    got = sum(np.bincount(s[s > 0], weights=_area(v, f)[s > 0], minlength=len(want)) for _, v, f, s in parts)
    assert np.allclose(got[:len(want)], want, rtol=1e-6)
    # The cut between the parts is unpainted and lies inside the model.
    inner = np.vstack([v[f[s == 0]].mean(axis=1) for _, v, f, s in parts])
    assert len(inner) and (trimesh.proximity.signed_distance(model, inner[::7]) > 1e-3).all()

    # 1.2 mm in from the dark lower walls is black; 1.2 mm in from the light top, and the middle, white.
    # The second part is the less used backing, reaching 1.6 mm in; the first holds the rest.
    black, white = (meshes[1], meshes[0]) if skins["zone"] == "black" else (meshes[0], meshes[1])
    assert black.contains([[0, -10 + 1.2, 4], [10 - 1.2, 0, 3]]).all()
    assert white.contains([[0, 0, 20 - 1.2], [5, 5, 20 - 0.5]]).all()
    zone = meshes[1]
    assert not zone.contains([[0, 0, 10], [0, -10 + 2.4, 4], [0, 0, 20 - 2.4]]).any(), "the zone reaches 1.6 mm in"

    with zipfile.ZipFile(out["path"]) as archive:
        config = archive.read("Metadata/model_settings.config").decode("utf-8")
        saved = json.loads(archive.read(CE.PALETTE_ENTRY))
        project = json.loads(archive.read(CE.PROJECT_SETTINGS))
    extruders = [int(x) for x in re.findall(r'key="extruder" value="(\d+)"', config)]
    assert sorted(set(extruders)) == [4, 5] and len(project["filament_colour"]) == 7
    assert saved["mixed"]["skins"]["segment_mm"] == SKINS.COLOUR_MM
    steps = " ".join(out["slicer_steps"])
    assert "'Maximum width of a segmented region' to 0.8 mm" in steps and "two parts" in steps
    assert any("predicted without the backing" in s for s in out["notes"])


def test_a_coarse_model_keeps_each_faces_own_colour_and_backing(tmp_path):
    # 12 triangles: a light top over dark walls. The paint follows the faces themselves.
    mesh = trimesh.creation.box((20.0, 20.0, 60.0))
    top = mesh.triangles_center[:, 2] > 29.9
    built = SKINS.build(mesh.vertices, mesh.faces, np.where(top, 9, 8), top, 4, 5)
    assert built["inside"] == "black" and built["zone"] == "white"
    _, white = (trimesh.Trimesh(p["vertices"], p["faces"]) for p in built["parts"])
    assert white.contains([[0, 0, 30 - 1.2]]).all() and not white.contains([[0, 0, 30 - 3.0]]).any()
    assert not white.contains([[10 - 1.2, 0, 20], [10 - 1.2, 0, 0]]).any(), "the walls stay black right up the side"
    for part in built["parts"]:
        s = part["states"]
        up = trimesh.Trimesh(part["vertices"], part["faces"], process=False).face_normals[:, 2] > 0.99
        assert (s[(s > 0) & up] == 9).all() and (s[(s > 0) & ~up] == 8).all()


def test_one_backing_for_every_colour_is_one_part():
    mesh = trimesh.creation.box((20.0, 20.0, 20.0))
    built = SKINS.build(mesh.vertices, mesh.faces, np.full(12, 8), np.ones(12, bool), 4, 5)
    assert len(built["parts"]) == 1 and built["parts"][0]["filament"] == 4 and built["zone"] is None


@pytest.mark.parametrize("call, says", [
    (dict(method="bands"), "mixed filaments only"),
    (dict(method="prusa"), "mixed filaments only"),
    (dict(printer_id=A1_MINI), "No tool holds"),
    (dict(colour_skin_mm=0.3), "from 0.6 to 3 mm"),
])
def test_a_matched_backing_that_cannot_be_made_is_refused_in_words(svc, tmp_path, call, says):
    from engine.service import ServiceError
    svc.load(_box(tmp_path))
    svc.full_colour(0, 0, P3C)
    args = dict(printer_id=P3C, method="mixed", backing="matched")
    args.update(call)
    with pytest.raises(ServiceError, match=says):
        svc.export_full_colour(str(tmp_path / "x.3mf"), **args)
    assert not (tmp_path / "x.3mf").exists()


def test_an_open_model_is_refused_with_what_to_do():
    mesh = trimesh.creation.box((20.0, 20.0, 20.0))
    with pytest.raises(SKINS.SkinsError, match="not a closed solid.*Repair it"):
        SKINS.build(mesh.vertices, mesh.faces[:-1], np.full(11, 8), np.arange(11) % 2 == 0, 4, 5)


def test_an_open_model_is_refused_in_the_same_words_when_the_solid_engine_raises(monkeypatch):
    # manifold3d 4.0 raises an error of its own, not a ValueError, where 3.5 returns a status.
    import manifold3d

    class NotManifold(Exception):
        pass

    def refuse(*_args, **_kw):
        raise NotManifold("Not manifold")

    monkeypatch.setattr(manifold3d, "Manifold", refuse)
    mesh = trimesh.creation.box((20.0, 20.0, 20.0))
    with pytest.raises(SKINS.NotSolid, match="not a closed solid.*Repair it"):
        SKINS.build(mesh.vertices, mesh.faces[:-1], np.full(11, 8), np.arange(11) % 2 == 0, 4, 5)


def test_an_open_model_is_saved_with_auto_backing_and_says_how_to_have_both(svc, tmp_path):
    mesh = trimesh.load(_box(tmp_path), process=False)
    open_box = trimesh.Trimesh(mesh.vertices, mesh.faces[:-4], vertex_colors=mesh.visual.vertex_colors,
                               process=False)
    path = tmp_path / "open.ply"
    open_box.export(path)
    svc.load(str(path))
    svc.full_colour(0, 0, P3C)
    out = svc.export_full_colour(str(tmp_path / "open.3mf"), P3C, "mixed", backing="matched")
    assert out["success"] and out["skins"] is None and out["backing"] is not None
    assert any("needs a closed model" in n and "Make printable" in n for n in out["notes"]), out["notes"]
    assert len(_parts(tmp_path / "open.3mf")) == 1


def test_the_segmented_width_step_comes_before_the_tips(svc, tmp_path):
    svc.load(_box(tmp_path))
    svc.full_colour(0, 0, P3C)
    steps = svc.export_full_colour(str(tmp_path / "s.3mf"), P3C, "mixed", backing="matched")["slicer_steps"]
    width = next(i for i, s in enumerate(steps) if "Maximum width of a segmented region" in s)
    assert width <= 3 and steps[0].startswith("Open this file"), steps


def test_a_dark_speck_too_small_to_back_says_so_rather_than_that_every_colour_wants_white():
    mesh = trimesh.creation.icosphere(4, radius=20.0)
    lit = np.ones(len(mesh.faces), dtype=bool)
    lit[0] = False
    built = SKINS.build(mesh.vertices, mesh.faces, np.full(len(mesh.faces), 8), lit, 4, 5)
    assert len(built["parts"]) == 1 and built["alone"] == "small" and built["inside"] == "white"
    steps = MIXOUT.matched_steps({"white": {"tool": 4, "name": "White"}, "black": {"tool": 5, "name": "Black"},
                                  "colour_mm": 0.8, "backing_mm": 0.8}, built)
    assert "too small or thin" in " ".join(steps) and "wants the same" not in " ".join(steps)


def test_a_side_of_two_big_triangles_is_backed_all_over():
    # 50 mm cube of 12 triangles, one side dark: the zone is the full 1.6 mm slab under it.
    mesh = trimesh.creation.box((50.0, 50.0, 50.0))
    lit = mesh.face_normals[:, 0] < 0.9
    built = SKINS.build(mesh.vertices, mesh.faces, np.full(12, 8), lit, 4, 5)
    zone = trimesh.Trimesh(built["parts"][1]["vertices"], built["parts"][1]["faces"])
    # Without holes: the slab under the side, less the edges nearer another side (3462 measured).
    assert built["zone"] == "black" and zone.volume > 3300, zone.volume


def test_the_saved_file_opens_again_as_the_model_not_its_two_parts(svc, tmp_path):
    svc.load(_box(tmp_path))
    faces, area = len(svc.current.mesh.faces), svc.current.mesh.area
    svc.full_colour(0, 0, P3C)
    path = str(tmp_path / "again.3mf")
    out = svc.export_full_colour(path, P3C, "mixed", backing="matched")
    assert out["faces_after"] > faces and len(_parts(path)) == 2
    svc.load(path)
    again = svc.current.mesh
    # The surface only (cut where white meets black, so in more triangles), no walls inside.
    assert again.area == pytest.approx(area, rel=1e-6) and again.is_watertight
    assert again.volume == pytest.approx(20.0 ** 3, rel=1e-6)


def test_the_card_and_the_old_mixed_export_say_matched_is_for_full_colour_only():
    with pytest.raises(MIXOUT.ExportError, match="only for Full colour"):
        MIXOUT.choose_backing("matched", {"count": 0, "slots": []})
    with pytest.raises(MIXOUT.ExportError, match="Auto, White, Black or None;"):
        MIXOUT.choose_backing("grey", {"count": 0, "slots": []})


def test_the_parts_writer_refuses_a_state_past_the_palette(tmp_path):
    mesh = trimesh.creation.box((10.0, 10.0, 10.0))
    part = {"vertices": mesh.vertices, "faces": mesh.faces, "states": np.full(12, 3), "name": "a", "filament": 1}
    with pytest.raises(ValueError, match="not in the palette"):
        CE.write_parts_3mf([part], [{"hex": "#ffffff"}, {"hex": "#000000"}], str(tmp_path / "a.3mf"))
    assert not (tmp_path / "a.3mf").exists()


# ------------------------------------------------------------------ settled backing, lighter zone (2.26.0)
def test_mid_tones_take_the_backing_around_them_rather_than_speckling_white_and_black():
    # A dark band round a light ball, with a fringe of mid-tones either side of the line:
    # each face of the fringe asked for white or black by turns, at random.
    mesh = trimesh.creation.icosphere(5, radius=30.0)
    z = mesh.triangles_center[:, 2]
    rng = np.random.default_rng(3)
    dark = np.abs(z) < 6
    fringe = (np.abs(z) >= 6) & (np.abs(z) < 12)
    lit = ~dark
    lit[fringe] = rng.random(int(fringe.sum())) < 0.5
    states = np.full(len(z), 8)
    plain = SKINS.build(mesh.vertices, mesh.faces, states, lit, 4, 5)
    settled = SKINS.build(mesh.vertices, mesh.faces, states, lit, 4, 5, face_either=fringe)
    assert settled["inside"] == "white" and settled["zone"] == "black"
    assert settled["faces"] < plain["faces"], (settled["faces"], plain["faces"])
    # The band itself keeps its black right through.
    zone = trimesh.Trimesh(settled["parts"][1]["vertices"], settled["parts"][1]["faces"])
    assert zone.contains([[30 - 1.0, 0, 0], [-(30 - 1.0), 0, 0]]).all()
    assert not zone.contains([[0, 0, 30 - 1.0]]).any(), "the light top stays white"
    # The paint on the surface is the colours' own, untouched.
    for part in settled["parts"]:
        assert set(np.unique(part["states"])) <= {0, 8}


def test_an_island_too_small_to_back_goes_to_what_surrounds_it_and_a_patch_big_enough_keeps_its_own():
    mesh = trimesh.creation.icosphere(5, radius=30.0)
    c = mesh.triangles_center
    lit = np.ones(len(c), dtype=bool)
    speck = np.linalg.norm(c - [30, 0, 0], axis=1) < 1.0          # about 3 mm2: smaller than the reach across
    patch = np.linalg.norm(c - [0, 0, 30], axis=1) < 8.0          # about 200 mm2
    lit[speck | patch] = False
    built = SKINS.build(mesh.vertices, mesh.faces, np.full(len(c), 8), lit, 4, 5)
    zone = trimesh.Trimesh(built["parts"][1]["vertices"], built["parts"][1]["faces"])
    assert built["zone"] == "black" and zone.contains([[0, 0, 30 - 1.0]]).all()
    assert not zone.contains([[30 - 0.8, 0, 0]]).any(), "no backing of its own for the speck"
    assert built["settled"] == int(speck.sum())


def test_the_zone_is_simplified_and_still_where_it_was():
    mesh = trimesh.creation.icosphere(6, radius=60.0)
    lit = mesh.triangles_center[:, 0] > 0
    built = SKINS.build(mesh.vertices, mesh.faces, np.full(len(lit), 8), lit, 4, 5)
    zone = trimesh.Trimesh(built["parts"][1]["vertices"], built["parts"][1]["faces"])
    # The black half's backing: a 1.6 mm shell under half the ball, give or take its edge.
    shell = (2.0 / 3.0) * np.pi * (60.0 ** 3 - 58.4 ** 3)
    assert abs(zone.volume - shell) < 0.05 * shell, (zone.volume, shell)
    assert built["faces"] < 2.5 * len(mesh.faces), built["faces"]
    full = SKINS.ZONE_KEEP
    try:
        SKINS.ZONE_KEEP = 1.0
        as_traced = SKINS.build(mesh.vertices, mesh.faces, np.full(len(lit), 8), lit, 4, 5)
    finally:
        SKINS.ZONE_KEEP = full
    assert built["faces"] < 0.6 * as_traced["faces"], (built["faces"], as_traced["faces"])
