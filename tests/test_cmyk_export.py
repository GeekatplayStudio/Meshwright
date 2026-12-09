"""
The mixed export (2.4.10, PRD milestone M3): the surface cut at the slicer's layer
boundaries, every band painted with its recipe's tool for that layer, the backing,
the steps for the slicer, fewer swaps (T6), and the calibration card. Checked on
shapes whose answer can be counted by hand.
"""
import json
import os
import re
import time
import zipfile

import numpy as np
import pytest
import trimesh

from engine import colour_export as CE
from engine import filament_changes as FCH
from engine import printers
from engine.cmyk import bands as BANDS
from engine.cmyk import card as CARD
from engine.cmyk import palette as PALETTE
from engine.cmyk import plan as MIX

P3C, A1_MINI, ENDER = "bambu lab|p3c", "bambu lab|a1 mini", "creality|ender 3 v3"
CYAN_TO_YELLOW = [1, 3, 3, 3]                    # C1 : Y3 on tools 1 and 3


@pytest.fixture(autouse=True)
def scratch_settings(tmp_path, monkeypatch):
    """Settings and save history in the test's own folder, never the real ones."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(printers, "_installed", list)


@pytest.fixture
def svc():
    from engine.service import MeshService
    service = MeshService(autosave=False)
    yield service
    service.close()


def _layer(z_mm, layer=0.12, first=0.2):
    """The layer a height above the bed is in, by the slicer's model."""
    return np.floor(FCH.layer_coordinate(np.asarray(z_mm), layer, first)).astype(np.int64)


def _half_mixed_ball(subdivisions=3):
    ball = trimesh.creation.icosphere(subdivisions=subdivisions, radius=10)
    ball.apply_translation((0, 0, 10))
    return ball, (ball.triangles_center[:, 0] > 0).astype(np.int64)


# ====================================================================== the cutting
def test_a_watertight_model_stays_watertight_with_the_same_volume_and_no_flat_triangles():
    ball, recipe = _half_mixed_ball()
    out, tools = BANDS.band(ball, recipe, [[4], [1, 2]], 0.2, 0.2)
    assert len(out.faces) > 4 * len(ball.faces)
    assert out.is_watertight and out.is_winding_consistent
    assert out.volume == pytest.approx(ball.volume, rel=1e-6)
    assert len(out.nondegenerate_faces()) == len(out.faces)
    assert len(tools) == len(out.faces) and set(np.unique(tools)) == {1, 2, 4}


def test_every_band_triangle_lies_in_its_own_layer():
    ball, recipe = _half_mixed_ball()
    out, tools, source = BANDS.band(ball, recipe, [[4], [1, 2]], 0.12, 0.2, return_source=True)
    from_mixed = recipe[source] == 1
    z = out.triangles[from_mixed][:, :, 2] - ball.bounds[0][2]
    layer = _layer(z.mean(axis=1))
    # Layer 0 is 0-0.2 mm; layer k >= 1 lies between boundary k and boundary k + 1.
    bottom = np.where(layer == 0, 0.0, FCH.plane_height(layer, 0.12, 0.2))
    top = FCH.plane_height(layer + 1, 0.12, 0.2)
    assert (z.min(axis=1) >= bottom - BANDS.SNAP_MM).all() and (z.max(axis=1) <= top + BANDS.SNAP_MM).all()
    # ...and is painted with that layer's tool: C1 : M1 is cyan on even layers.
    assert np.array_equal(tools[from_mixed], np.where(layer % 2 == 0, 1, 2))


def test_a_box_cut_by_hand_count_follows_its_pattern_layer_by_layer():
    """
    A 40 mm box, all of it C1 : Y3, at a 0.2 mm first layer then 0.12 mm: layer 0 is
    0-0.2 mm, layer k the 0.12 mm above that, 1 + ceil(39.8 / 0.12) = 333 layers. Cyan
    is on layers 0, 4, ..., 332: 84 of them; yellow on the other 249.
    """
    box = trimesh.creation.box((40.0, 40.0, 40.0))
    out, tools, source = BANDS.band(box, np.zeros(12, int), [CYAN_TO_YELLOW], 0.12, 0.2, return_source=True)
    assert BANDS.layers_of(box, 0.12, 0.2)["count"] == 333 == FCH.layer_count(40.0, 0.12, 0.2)
    side = np.abs(box.face_normals[source][:, 2]) < 0.5
    layer = _layer(out.triangles_center[side][:, 2] + 20.0)
    assert len(np.unique(layer)) == 333
    assert sorted(set(layer[tools[side] == 1].tolist())) == list(range(0, 333, 4))
    assert len(set(layer[tools[side] == 3].tolist())) == 249
    # Each side triangle spanning a whole layer is cut into 2 a layer, plus one: 2 * 332 + 1.
    walls = np.abs(box.face_normals[:, 2]) < 0.5
    assert (np.bincount(source[side], minlength=12)[walls] == 2 * 332 + 1).all()
    # The bottom is layer 0 (cyan), the top is in layer 332 (cyan again): neither is cut.
    assert np.array_equal(tools[~side], [1] * (~side).sum()) and (~side).sum() == 4
    assert out.is_watertight and out.volume == pytest.approx(64000.0, rel=1e-6)


def test_a_flat_face_on_a_layer_boundary_belongs_to_the_layer_above_as_filament_changes_counts_it():
    # A step at 1.4 mm, exactly the top of layer 10 (0.2 + 10 x 0.12): its flat top is layer 11.
    lower = trimesh.creation.box(bounds=[[0, 0, 0], [20, 20, 1.4]])
    upper = trimesh.creation.box(bounds=[[0, 0, 1.0], [10, 10, 3.0]])
    step = trimesh.boolean.union([lower, upper], engine="manifold")
    out, tools, source = BANDS.band(step, np.zeros(len(step.faces), int), [[1, 2]], 0.12, 0.2,
                                    return_source=True)
    # manifold3d works in single precision: 1.4 comes back a few hundred-millionths off.
    ledge = (np.abs(out.triangles_center[:, 2] - 1.4) < 1e-5) & (out.face_normals[:, 2] > 0.99)
    assert ledge.any() and (tools[ledge] == 2).all()             # layer 11 is odd: tool 2
    first, *_ = FCH._layer_spans(step, 0.12, first_mm=0.2)
    flat = (np.abs(step.triangles_center[:, 2] - 1.4) < 1e-5) & (step.face_normals[:, 2] > 0.99)
    assert (first[flat] == 11).all()


def test_pure_faces_away_from_a_mix_are_untouched_and_a_neighbour_keeps_its_tool():
    ball, recipe = _half_mixed_ball()
    out, tools, source = BANDS.band(ball, recipe, [[4], [1, 2]], 0.12, 0.2, return_source=True)
    pure = recipe[source] == 0
    assert (tools[pure] == 4).all(), "a pure face, cut or not, keeps its one tool"
    # A pure face with no mixed neighbour comes out as itself, the same three points.
    mixed_vertices = np.unique(ball.faces[recipe == 1])
    far = np.flatnonzero((recipe == 0) & ~np.isin(ball.faces, mixed_vertices).any(axis=1))
    assert len(far)
    counts = np.bincount(source, minlength=len(ball.faces))
    assert (counts[far] == 1).all()
    kept = np.flatnonzero(np.isin(source, far))
    assert np.allclose(out.triangles[kept], ball.triangles[source[kept]])
    # A pure face beside a mixed one got its neighbour's points, and more triangles.
    beside = np.flatnonzero((recipe == 0) & np.isin(ball.faces, mixed_vertices).any(axis=1))
    assert (counts[beside] >= 1).all() and (counts[beside] > 1).any()


def test_a_model_too_big_to_cut_is_refused_with_the_count_and_what_to_do(monkeypatch):
    ball, recipe = _half_mixed_ball()
    monkeypatch.setattr(BANDS, "MAX_FACES_OUT", 1000)
    with pytest.raises(BANDS.BandsError, match=r"about [\d,]+ triangles.*taller layer height.*Simplify"):
        BANDS.band(ball, recipe, [[4], [1, 2]], 0.12, 0.2)


def test_a_model_in_the_wrong_units_is_refused_rather_than_cut_at_another_height():
    tall = trimesh.creation.box((10.0, 10.0, 5000.0))
    with pytest.raises(BANDS.BandsError, match="wrong units"):
        BANDS.band(tall, np.zeros(12, int), [[1, 2]], 0.12, 0.2)


def test_a_low_poly_box_and_a_million_faces_both_cut_in_seconds():
    box = trimesh.creation.box((40.0, 40.0, 40.0))
    began = time.perf_counter()
    BANDS.band(box, np.zeros(12, int), [[1, 2, 3]], 0.12, 0.2)
    assert time.perf_counter() - began < 1.0
    ball = trimesh.creation.icosphere(subdivisions=8, radius=30)              # 1.3 M faces, all mixed
    began = time.perf_counter()
    out, tools = BANDS.band(ball, np.zeros(len(ball.faces), int), [[1, 2, 3]], 0.12, 0.2)
    assert time.perf_counter() - began < 20.0
    assert len(out.faces) > 2 * len(ball.faces) and set(np.unique(tools)) == {1, 2, 3}


# ====================================================================== the layer model
def test_without_a_first_layer_the_count_is_the_old_one_to_the_bit():
    heights = np.linspace(0, 10, 1001)
    assert np.array_equal(FCH.layer_coordinate(heights, 0.2), heights / 0.2)
    assert np.array_equal(FCH.layer_coordinate(heights, 0.2, 0.2), heights / 0.2)
    assert FCH.layer_count(10.0, 0.2) == 50 and FCH.layer_count(10.0, 0.12, 0.2) == 83


# ====================================================================== T6, fewer swaps
def test_fewer_swaps_takes_a_simpler_or_black_recipe_only_within_one_delta_e_of_the_nearest():
    rng = np.random.default_rng(3)
    colours = ["#%02X%02X%02X" % tuple(c) for c in rng.integers(0, 256, (400, 3))]
    with_t6, without = MIX.plan(colours), MIX.plan(colours, fewer_swaps=False)
    assert with_t6["fewer_swaps"] and not without["fewer_swaps"]
    black = MIX.black_ink(with_t6["inks"])
    changed = 0
    for one, near in zip(with_t6["colours"], without["colours"]):
        assert one["delta_e"] <= near["delta_e"] + MIX.T6_TOLERANCE + 0.05
        if one["recipe"] != near["recipe"]:
            changed += 1
            assert len(one["parts"]) < len(near["parts"]) or (
                len(one["parts"]) == len(near["parts"]) and any(i == black for i, _ in one["parts"]))
    assert changed > 0, "the rule never applied: the test colours prove nothing"


def test_the_black_is_the_ink_lettered_k_or_a_dark_enough_one():
    assert MIX.black_ink(MIX.DEFAULT_INKS) == 4
    assert MIX.black_ink([{"hex": "#FFFFFF", "code": "W"}, {"hex": "#101010", "code": "B"}]) == 1
    # A forest green (L* about 40) is dark, but not a black to put in place of C + M + Y.
    assert MIX.black_ink([{"hex": "#FFFFFF", "code": "W"}, {"hex": "#2E6B30", "code": "G"}]) is None


def test_a_colour_already_a_recipe_keeps_that_recipe():
    green = PALETTE.build([i["hex"] for i in MIX.DEFAULT_INKS])["recipes"]
    for recipe in green:
        found = MIX.plan([recipe["hex"]])["colours"][0]
        assert found["delta_e"] < MIX.T6_TOLERANCE


# ====================================================================== writing
def _box_file(tmp_path, unit_height=10.0):
    """A box `unit_height` tall standing on z = 0, its faces in rows of an eighth of its height."""
    mesh = trimesh.creation.box((10.0, 10.0, unit_height))
    mesh.apply_translation((0, 0, unit_height / 2))
    for _ in range(3):
        mesh = mesh.subdivide()
    path = tmp_path / "box.stl"
    mesh.export(path)
    return str(path)


def _paint(svc, below, above, unit_height=10.0):
    """Paint the open box with recipe hex `below` under half its height and `above` over it."""
    st = svc.current
    slots = np.where(st.mesh.triangles_center[:, 2] < unit_height / 2, 1, 2).astype(np.uint8)
    palette = [{"slot": 1, "hex": below, "name": "below", "share": 0.5},
               {"slot": 2, "hex": above, "name": "above", "share": 0.5}]
    svc._push_paint(st, {"slots": slots, "palette": palette}, "test_paint")
    return svc


def _box_service(svc, tmp_path, below, above, unit_height=10.0):
    assert svc.load(_box_file(tmp_path, unit_height))["success"]
    return _paint(svc, below, above, unit_height)


def _recipe_hex(parts):
    return next(r["hex"] for r in PALETTE.build([i["hex"] for i in MIX.DEFAULT_INKS])["recipes"]
                if r["parts"] == parts)


def _read_3mf(path):
    """(vertices, faces, tool of each face) from a 3MF Meshwright wrote."""
    with zipfile.ZipFile(path) as archive:
        text = archive.read("3D/3dmodel.model").decode("utf-8")
        saved = json.loads(archive.read(CE.PALETTE_ENTRY))
    vertices = np.array(re.findall(r'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"', text), dtype=np.float64)
    found = re.findall(r'<triangle v1="(\d+)" v2="(\d+)" v3="(\d+)"( paint_color="([0-9A-F]+)")?', text)
    decode = {CE.paint_code(n): n for n in range(1, 33)}
    faces = np.array([[int(a), int(b), int(c)] for a, b, c, *_ in found])
    tools = np.array([decode.get(code, 0) for *_, code in found])
    return vertices, faces, tools, saved


def test_the_mixed_3mf_paints_every_band_with_its_tool_and_counts_what_the_preview_counts(svc, tmp_path):
    """
    A 10 mm box: C1 : Y3 below 5 mm, magenta above, on the P3C (tools 1-5 C M Y W K).
    At 0.2 then 0.12 mm, 5 mm is exactly the top of layer 40, so the mix is layers 0-40
    and magenta 41-82 (83 layers). Changes: into Y at 1, 5, ..., 37 (10), back into C at
    4, ..., 40 (10), and C to M at 41: 21.
    """
    _box_service(svc, tmp_path, _recipe_hex([[0, 1], [2, 3]]), _recipe_hex([[1, 1]]))
    before = (svc.current.id, len(svc._states))
    out = svc.export_mixed(str(tmp_path / "box.3mf"), printer_id=P3C, backing="white")
    assert out["success"] and (svc.current.id, len(svc._states)) == before, "the export changed the model"
    assert out["layer_mm"] == 0.12 and out["first_layer_mm"] == 0.2 and out["layers"] == 83
    assert out["stats"]["changes"] == 21 and out["stats"]["layers"] == 83
    preview = svc.mix_preview(printer_id=P3C, layer_mm=0.12, first_layer_mm=0.2)
    assert preview["stats"] == out["stats"]
    assert out["mixed_colours"] == 1 and out["faces_after"] > out["faces_before"] == len(svc.current.mesh.faces)
    assert [f["tool"] for f in out["filaments"]] == list(range(1, 8))
    assert [f["role"] for f in out["filaments"]] == ["colour"] * 5 + ["support", "spare"]
    assert [f["name"] for f in out["filaments"][5:]] == ["Support", "Spare"]
    assert {f["hex"] for f in out["filaments"][5:]} == {"#808080"}
    assert out["backing"]["tool"] == 4 and out["backing"]["name"] == "White"

    vertices, faces, tools, saved = _read_3mf(out["path"])
    assert len(faces) == out["faces_after"] and (tools > 0).all(), "every triangle must be painted"
    mesh = trimesh.Trimesh(vertices, faces, process=False)
    assert mesh.is_watertight
    centre = mesh.triangles_center[:, 2]
    layer = _layer(centre)
    below = centre < 5.0
    assert np.array_equal(tools[below], np.array(CYAN_TO_YELLOW)[layer[below] % 4])
    assert (tools[~below] == 2).all() and (layer[~below] >= 41).all()
    assert [f["hex"] for f in saved["filaments"]] == [f["hex"] for f in out["filaments"]]
    assert saved["mixed"]["layer_mm"] == 0.12 and saved["mixed"]["backing_tool"] == 4
    assert [r["label"] for r in saved["mixed"]["recipes"]] == ["C1 : Y3", "M"]
    assert saved["mixed"]["recipes"][0]["tools"] == CYAN_TO_YELLOW

    steps = out["slicer_steps"]
    assert steps[0].startswith("Set the layer height to 0.12 mm and the first layer to 0.2 mm.")
    assert steps[1].startswith("Set the object's filament to 4 (White)")
    assert "0.8 mm" in steps[2] and steps[3].startswith("Load the filaments as listed: T1 Cyan, T2 Magenta")
    readme = open(out["readme"], encoding="utf-8").read()
    assert out["readme"].endswith("box-how-to-print.txt") and all(s in readme for s in steps)


def test_the_export_reopens_as_the_bands_it_was_written_with(svc, tmp_path):
    from engine.service import MeshService
    _box_service(svc, tmp_path, _recipe_hex([[0, 1], [2, 3]]), _recipe_hex([[1, 1]]))
    out = svc.export_mixed(str(tmp_path / "box.3mf"), printer_id=P3C)
    again = MeshService(autosave=False)
    try:
        opened = again.load(out["path"])
        assert opened["success"] and opened["analysis"]["stats"]["is_watertight"]
        assert opened["analysis"]["stats"]["face_count"] == out["faces_after"]
        assert {e["hex"] for e in opened["colours"]["own"]} == {"#009BC3", "#F6B921", "#C9378C"}
    finally:
        again.close()


def test_the_backing_follows_the_colours_and_says_why(svc, tmp_path):
    light = _box_service(svc, tmp_path, _recipe_hex([[2, 1], [3, 1]]), _recipe_hex([[3, 1]]))
    out = light.export_mixed(str(tmp_path / "light.3mf"), printer_id=P3C)
    assert out["backing"]["name"] == "White" and "light on average" in out["backing"]["why"]
    dark = _box_service(svc, tmp_path, _recipe_hex([[0, 1], [4, 1]]), _recipe_hex([[4, 1]]))
    out = dark.export_mixed(str(tmp_path / "dark.3mf"), printer_id=P3C)
    assert out["backing"]["tool"] == 5 and "dark on average" in out["backing"]["why"]
    # Four tools of C M Y W: no black to back the dark, so white does, and it says so.
    cmyw = dark.export_mixed(str(tmp_path / "cmyw.3mf"), printer_id=A1_MINI)
    assert cmyw["backing"]["name"] == "White" and "no tool holds black" in cmyw["notes"][0]
    none = dark.export_mixed(str(tmp_path / "none.3mf"), printer_id=P3C, backing="none")
    assert none["backing"] is None and len(none["slicer_steps"]) == 2
    assert "not used" in none["slicer_steps"][1]


@pytest.mark.parametrize("call, says", [
    (dict(printer_id=A1_MINI, backing="black"), "No tool holds black, so it cannot be the backing"),
    (dict(printer_id=ENDER), "holds one filament at a time"),
    (dict(printer_id="acme|x"), "does not know the printer"),
    (dict(layer_mm=0.5), "layer height must be between 0.04 and 0.4 mm; 0.5 mm"),
    (dict(first_layer_mm=0.01), "first layer height must be between 0.04 and 0.6 mm"),
    (dict(backing="grey"), "Auto, White, Black or None"),
])
def test_an_export_that_cannot_be_made_is_refused_in_words(svc, tmp_path, call, says):
    from engine.service import ServiceError
    _box_service(svc, tmp_path, _recipe_hex([[0, 1], [4, 1]]), _recipe_hex([[4, 1]]))
    with pytest.raises(ServiceError, match=says):
        svc.export_mixed(str(tmp_path / "x.3mf"), **call)
    assert not (tmp_path / "x.3mf").exists()


def test_a_resin_printer_and_an_unpainted_model_are_refused(svc, tmp_path):
    from engine.service import ServiceError
    resin = next(m["id"] for m in printers.catalogue()["machines"] if m["technology"] == "resin")
    mesh = trimesh.creation.box((10, 10, 10))
    mesh.export(tmp_path / "plain.stl")
    svc.load(str(tmp_path / "plain.stl"))
    with pytest.raises(ServiceError, match="reduced to filaments"):
        svc.export_mixed(str(tmp_path / "x.3mf"))
    _box_service(svc, tmp_path, _recipe_hex([[0, 1], [4, 1]]), _recipe_hex([[4, 1]]))
    with pytest.raises(ServiceError, match="resin printer"):
        svc.export_mixed(str(tmp_path / "x.3mf"), printer_id=resin)


def test_no_printer_is_the_five_default_inks_on_five_tools(svc, tmp_path):
    _box_service(svc, tmp_path, _recipe_hex([[0, 1], [2, 3]]), _recipe_hex([[1, 1]]))
    svc.cmyk_tools(A1_MINI)                     # a printer remembered elsewhere does not change it
    out = svc.export_mixed(str(tmp_path / "plain.3mf"))
    assert [f["code"] for f in out["filaments"]] == ["C", "M", "Y", "W", "K"]
    assert out["stats"]["change_kind"] == "single_nozzle"


def test_a_model_in_centimetres_is_cut_in_ten_times_the_layers(svc, tmp_path):
    _box_service(svc, tmp_path, _recipe_hex([[0, 1], [2, 3]]), _recipe_hex([[1, 1]]), unit_height=1.0)
    out = svc.export_mixed(str(tmp_path / "cm.3mf"), printer_id=P3C, scale_unit="cm")
    assert out["layers"] == 83 == out["stats"]["layers"]


def test_paint_all_paints_filament_one_too_and_the_old_writer_is_unchanged(tmp_path):
    mesh = trimesh.creation.box((10, 10, 10))
    slots = np.array([1] * 6 + [2] * 6)
    palette = [{"hex": "#FF0000", "name": "red"}, {"hex": "#0000FF", "name": "blue"}]
    CE.write_3mf(mesh, slots, palette, str(tmp_path / "old.3mf"))
    CE.write_3mf(mesh, slots, palette, str(tmp_path / "all.3mf"), paint_all=True, mixed={"layer_mm": 0.12})
    _, _, old, saved_old = _read_3mf(tmp_path / "old.3mf")
    _, _, every, saved = _read_3mf(tmp_path / "all.3mf")
    assert list(old) == [0] * 6 + [2] * 6 and list(every) == list(slots)
    assert "mixed" not in saved_old and saved["mixed"] == {"layer_mm": 0.12}


# ====================================================================== preview layers
def test_the_preview_counts_a_first_layer_and_keeps_the_old_count_without_one(svc, tmp_path):
    from engine.service import ServiceError
    _box_service(svc, tmp_path, _recipe_hex([[0, 1], [2, 3]]), _recipe_hex([[1, 1]]))
    old = svc.mix_preview(printer_id=P3C, layer_mm=0.12)["stats"]
    assert old["layers"] == 84 and old["first_layer_mm"] == 0.12           # ceil(10 / 0.12)
    new = svc.mix_preview(printer_id=P3C, layer_mm=0.12, first_layer_mm=0.2)["stats"]
    assert new["layers"] == 83 and new["first_layer_mm"] == 0.2
    with pytest.raises(ServiceError, match="first layer height must be between"):
        svc.mix_preview(printer_id=P3C, first_layer_mm=2)


# ====================================================================== the calibration card
def test_the_card_has_a_tile_for_every_recipe_and_the_files_to_measure_it_by(svc, tmp_path):
    out = svc.mixing_card(str(tmp_path / "card.3mf"), printer_id=P3C)
    recipes = PALETTE.build([i["hex"] for i in MIX.DEFAULT_INKS])["recipes"]
    assert out["success"] and out["tiles"] == len(recipes) == len(out["tile_list"])
    assert out["cols"] == int(np.ceil(np.sqrt(len(recipes)))) and out["rows"] * out["cols"] >= out["tiles"]
    assert out["tile_list"][0] == {"pos": "A1", "label": "C", "predicted_hex": "#009BC3"}
    assert out["tile_list"][out["cols"]]["pos"] == "B1"
    assert out["backing"]["name"] == "White" and out["size_mm"][2] == pytest.approx(13.2)

    data = json.load(open(out["data"], encoding="utf-8"))
    assert data["layer_mm"] == 0.12 and data["first_layer_mm"] == 0.2 and data["backing"]["tool"] == 4
    assert [t["label"] for t in data["tiles"]] == [t["label"] for t in out["tile_list"]]
    assert set(data["tiles"][0]) == {"pos", "parts", "label", "predicted_hex", "predicted_lab"}
    assert [i["code"] for i in data["inks"]] == ["C", "M", "Y", "W", "K"]
    legend = open(out["legend"], encoding="utf-8").read()
    assert out["legend"].endswith("card-legend.html") and "<table" in legend and "Measured" in legend
    assert all(t["pos"] in legend and t["predicted_hex"] in legend for t in out["tile_list"])

    vertices, faces, tools, _ = _read_3mf(out["path"])
    card = trimesh.Trimesh(vertices, faces, process=False)
    assert card.is_watertight and len(faces) == out["faces"] and (tools > 0).all()
    centre = card.triangles_center
    plate = centre[:, 2] < CARD.PLATE_MM - 1e-6
    assert (tools[plate] == 4).all(), "the plate is the backing alone"
    # Tile A1 is pure cyan; tile A2 (magenta) beside it. Their walls are their own tools.
    a1 = (centre[:, 2] > 2) & (centre[:, 0] < 10) & (centre[:, 0] > 0)
    assert set(np.unique(tools[a1 & (centre[:, 1] > card.bounds[1][1] - 20)])) == {1}


def test_a_card_too_big_for_the_plate_is_refused(svc, tmp_path, monkeypatch):
    from engine.service import ServiceError
    real = printers.find

    def small(printer_id):
        found = real(printer_id)
        return dict(found, build_mm=[60, 60, 60]) if found else found
    monkeypatch.setattr(printers, "find", small)
    with pytest.raises(ServiceError, match=r"larger than the plate.*Mark fewer tools as Colour"):
        svc.mixing_card(str(tmp_path / "card.3mf"), printer_id=P3C)
    assert CARD.fits([92, 92, 13.2], [256, 256, 256]) and CARD.fits([100, 40, 10], [50, 120, 20])
    assert not CARD.fits([92, 92, 13.2], [90, 200, 200])


def test_card_positions_read_like_a_spreadsheet():
    assert [CARD.position(i, 6) for i in (0, 5, 6, 35)] == ["A1", "A6", "B1", "F6"]
    assert CARD.position(26 * 3, 3) == "AA1"
    assert CARD.layout(44) == (7, 7) and CARD.layout(1) == (1, 1)


# ====================================================================== the window's bridge
def test_the_window_exports_through_the_save_dialog_and_never_writes_when_it_is_cancelled(tmp_path, monkeypatch):
    from test_workspace import _ws

    from app import AppApi
    api = AppApi(workspace=_ws())
    asked = []
    try:
        monkeypatch.setattr(api, "_save_dialog", lambda name, types: asked.append(name) or None)
        refused = api.export_mixed()                           # nothing open, nothing painted
        assert refused["success"] is False and not asked
        assert api.load_model_file(_box_file(tmp_path))["success"]
        _paint(api.svc, _recipe_hex([[0, 1], [2, 3]]), _recipe_hex([[1, 1]]))
        assert api.export_mixed() == {"success": False, "canceled": True}
        assert asked[-1].endswith("-mixed.3mf")
        assert api.mixing_card() == {"success": False, "canceled": True} and asked[-1] == "mixing-card.3mf"
        # What can be refused without the dialog is refused before it opens.
        count = len(asked)
        assert "holds one filament" in api.export_mixed("", ENDER)["error"]
        assert "layer height" in api.mixing_card("", P3C, 0.9)["error"]
        # A backing no tool holds, and a card too big for the plate: said before a file is picked.
        assert "No tool holds black" in api.export_mixed("", A1_MINI, 0.12, 0.2, "black")["error"]
        assert "No tool holds black" in api.mixing_card("", A1_MINI, 0.12, 0.2, "black")["error"]
        real = printers.find
        monkeypatch.setattr(printers, "find",
                            lambda pid: dict(real(pid), build_mm=[60, 60, 60]) if real(pid) else real(pid))
        assert "larger than the plate" in api.mixing_card("", P3C)["error"]
        monkeypatch.setattr(printers, "find", real)
        assert len(asked) == count

        chosen = str(tmp_path / "chosen.3mf")
        monkeypatch.setattr(api, "_save_dialog", lambda name, types: chosen)
        out = api.export_mixed("", P3C, 0.12, 0.2, "auto", "mm")
        assert out["success"] and out["path"] == chosen and out["readme"]
        given = api.mixing_card(str(tmp_path / "card.3mf"), P3C, 0.12, 0.2, "white")
        assert given["success"] and given["legend"] and given["data"]
        preview = api.mix_preview(None, None, P3C, 0.12, "mm", 0.2)
        assert preview["success"] and preview["stats"] == out["stats"]
        bad = api.export_mixed(str(tmp_path / "x.3mf"), P3C, 9.0)
        assert bad["success"] is False and "layer height" in bad["error"]
    finally:
        api.ws.close()


@pytest.mark.parametrize("fmt", ["3mf", "obj", "stl"])
def test_an_ordinary_export_that_cannot_be_written_says_what_to_do(svc, tmp_path, fmt):
    from engine.service import ServiceError
    ball, _ = _half_mixed_ball(2)
    ball.export(tmp_path / "ball.stl")
    assert svc.load(str(tmp_path / "ball.stl"))["success"]
    st = svc.current
    svc._push_paint(st, {"slots": np.ones(len(st.mesh.faces), dtype=np.uint8),
                         "palette": [{"slot": 1, "hex": "#FFFFFF", "name": "white", "share": 1.0}]}, "test_paint")
    target = tmp_path / f"locked.{fmt}"
    target.write_bytes(b"an earlier export")
    os.chmod(target, 0o444)
    try:
        with pytest.raises(ServiceError, match=rf"could not save locked.{fmt}.*then try again") as said:
            svc.export_model(str(target), fmt)
        assert "Errno" not in str(said.value)
    finally:
        os.chmod(target, 0o666)


def test_a_full_disk_is_called_a_full_disk():
    from engine.colour_service import _cannot_write
    full = _cannot_write("D:/prints/frog-mixed.3mf", OSError(28, "No space left on device"))
    assert "not enough room" in full and "frog-mixed.3mf" in full and "then try again" in full
    assert "open in another program" in _cannot_write("D:/prints/frog-mixed.3mf", PermissionError(13, "denied"))
    assert "open in another program" in _cannot_write("D:/prints/frog-mixed.3mf")
