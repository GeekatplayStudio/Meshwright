"""Skins and inside in several filaments: the parts, the coat, the file, and the window's and assistant's calls."""
import base64
import json
import os
import zipfile
from xml.etree import ElementTree

import numpy as np
import pytest
import trimesh

from engine import material_areas as M
from engine import threemf
from engine.service import MeshService, ServiceError

CORE = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


def _ball(radius=15.0, at=(0, 0, 0)):
    ball = trimesh.creation.icosphere(subdivisions=4, radius=radius)
    ball.apply_translation(at)
    return ball


def _service(mesh, tmp_path, name="model.stl"):
    path = tmp_path / name
    mesh.export(path)
    svc = MeshService()
    svc.load(str(path))
    return svc


def _solid(part):
    return trimesh.Trimesh(*part, process=False)


def _union(*meshes):
    return trimesh.boolean.union(list(meshes), engine="manifold")


# ------------------------------------------------------------------ one skin
def test_the_skin_and_the_inside_are_closed_and_add_up_to_the_model():
    ball = _ball()
    out = M.split(ball.vertices, ball.faces, [2.0])
    skin, inside = [_solid(p) for p in out["parts"]]
    assert skin.is_watertight and inside.is_watertight
    assert skin.volume > 0 and inside.volume > 0, "both face outwards"
    assert skin.volume + inside.volume == pytest.approx(ball.volume, rel=1e-9), "no gap and no overlap"
    assert out["mm3"] == pytest.approx([skin.volume, inside.volume])
    reach = np.linalg.norm(inside.vertices, axis=1)
    assert 12.8 < reach.min() and reach.max() < 13.1
    assert 1.9 <= out["thinnest_mm"][0] <= 2.02 and out["thinnest_mm"][1] is None


def test_the_models_own_faces_are_untouched_and_the_parts_share_one_surface():
    ball = _ball()
    out = M.split(ball.vertices, ball.faces, [2.0])
    (v, f), (_, inner) = out["parts"]
    assert out["whole"] == (0, len(ball.faces))
    assert np.array_equal(v[:len(ball.vertices)], ball.vertices) and np.array_equal(f[:len(ball.faces)], ball.faces)
    assert np.array_equal(f[len(ball.faces):][:, ::-1] - len(ball.vertices), inner), "the same triangles, the other way"


def test_a_skin_is_in_millimetres_whatever_the_model_is_in():
    ball = _ball(1.5)                                    # centimetres
    out = M.split(ball.vertices, ball.faces, [2.0], unit_mm=10.0)
    assert np.linalg.norm(out["parts"][1][0], axis=1).max() == pytest.approx(1.3, abs=0.02)
    assert sum(out["mm3"]) == pytest.approx(ball.volume * 1000, rel=1e-9)


def test_an_inside_out_model_gives_the_same_parts():
    ball = _ball()
    out = M.split(ball.vertices, ball.faces[:, ::-1], [2.0])
    assert _solid(out["parts"][0]).volume > 0 and sum(out["mm3"]) == pytest.approx(ball.volume)


def test_a_piece_hidden_in_another_is_left_out_and_two_balls_get_a_skin_each():
    both = trimesh.util.concatenate([_ball(), _ball(4.0)])
    out = M.split(both.vertices, both.faces, [2.0])
    assert out["buried_parts"] == 1 and sum(out["mm3"]) == pytest.approx(_ball().volume, rel=1e-6)
    two = trimesh.util.concatenate([_ball(), _ball(at=(40, 0, 0))])
    out = M.split(two.vertices, two.faces, [2.0])
    assert out["pieces"] == 2 and sum(out["mm3"]) == pytest.approx(two.volume, rel=1e-9)


def test_a_hollow_model_is_refused_in_words_of_its_own():
    inner = _ball(10.0)
    inner.invert()
    hollow = trimesh.util.concatenate([_ball(), inner])
    for outside in (False, True):
        with pytest.raises(M.MaterialError, match="closed space within it") as why:
            M.split(hollow.vertices, hollow.faces, [2.0], add_outside=outside)
        assert "drain" not in str(why.value), "the Hollow card's advice does not belong here"


# ------------------------------------------------------------------ several skins
def test_skins_lie_one_in_another_each_as_thick_as_asked():
    ball = _ball()
    out = M.split(ball.vertices, ball.faces, [1.0, 2.0, 3.0])
    parts = [_solid(p) for p in out["parts"]]
    assert len(parts) == 4 and all(p.is_watertight and p.volume > 0 for p in parts)
    assert sum(p.volume for p in parts) == pytest.approx(ball.volume, rel=1e-9), "no gap and no overlap"
    outside = [np.linalg.norm(p.vertices, axis=1).max() for p in parts]
    assert outside == pytest.approx([15, 14, 12, 9], abs=0.1)
    assert out["thinnest_mm"][:3] == pytest.approx([1, 2, 3], rel=0.05)


def test_a_sharp_model_keeps_its_skins_apart():
    block = _union(trimesh.creation.box((40, 30, 20)), trimesh.creation.cylinder(6, 50, sections=64))
    out = M.split(block.vertices, block.faces, [2, 2, 3])
    solids = [trimesh.Trimesh(*p, process=False) for p in out["parts"]]
    assert sum(p.volume for p in solids) == pytest.approx(block.volume, rel=1e-9)
    assert all(t >= 0.94 * s for t, s in zip(out["thinnest_mm"], (2, 2, 3)))


def test_where_the_model_is_too_thin_the_skins_that_fit_are_made():
    plate = trimesh.creation.box((30, 30, 6))
    out = M.split(plate.vertices, plate.faces, [2, 2, 2])
    assert [p is not None for p in out["parts"]] == [True, True, False, False]
    assert sum(out["mm3"]) == pytest.approx(5400)
    thin = trimesh.creation.box((30, 30, 3))
    assert M.split(thin.vertices, thin.faces, [2])["parts"][1] is None


# ------------------------------------------------------------------ a coat on the outside
def test_a_coat_grows_the_model_all_round_and_leaves_it_whole_inside():
    ball = _ball()
    out = M.split(ball.vertices, ball.faces, [2.0], add_outside=True)
    coat, model = [_solid(p) for p in out["parts"]]
    assert np.linalg.norm(coat.vertices, axis=1).max() == pytest.approx(17, abs=0.1)
    assert coat.is_watertight and coat.volume > 0 and model.volume == pytest.approx(ball.volume)
    assert np.array_equal(out["parts"][1][1], ball.faces) and out["whole"] == (1, len(ball.faces))
    assert coat.volume == pytest.approx(4 / 3 * np.pi * (17 ** 3 - 15 ** 3), rel=0.02)
    assert 1.9 <= out["thinnest_mm"][0] <= 2.02


def test_a_coat_is_the_same_thickness_over_edges_and_into_corners():
    block = _union(trimesh.creation.box((40, 30, 20)), trimesh.creation.cylinder(6, 50, sections=64))
    out = M.split(block.vertices, block.faces, [2.0], add_outside=True)
    coat, grown = out["parts"][0], len(block.faces)
    outer = coat[0][np.unique(coat[1][:-grown])]
    away = trimesh.proximity.ProximityQuery(block).signed_distance(outer[::7])
    assert (-away).min() > 1.89 and (-away).max() < 2.11
    assert np.ptp(outer, axis=0) == pytest.approx([44, 34, 54], abs=0.15)


def test_a_coat_and_skins_within_the_model_together():
    ball = _ball()
    out = M.split(ball.vertices, ball.faces, [1.0, 2.0], add_outside=True)
    reach = [np.linalg.norm(p[0], axis=1).max() for p in out["parts"]]
    assert reach == pytest.approx([16, 15, 13], abs=0.1)
    assert all(_solid(p).is_watertight for p in out["parts"])


def test_a_coat_that_shuts_an_opening_says_so():
    neck = trimesh.boolean.difference([_ball(), _ball(11.0), trimesh.creation.cylinder(1.5, 40)], engine="manifold")
    out = M.split(neck.vertices, neck.faces, [2.0], add_outside=True)
    assert out["closed"] == 1


def test_a_coat_goes_on_a_model_too_thin_for_an_inside():
    card = trimesh.creation.box((40, 30, 0.4))
    out = M.split(card.vertices, card.faces, [1.0], add_outside=True)
    assert _solid(out["parts"][1]).volume == pytest.approx(card.volume) and out["thinnest_mm"][0] > 0.9
    out = M.split(card.vertices, card.faces, [1.0])
    assert out["parts"][1] is None, "all skin, and not called an open model"


# ------------------------------------------------------------------ big models
def _true_coat(side, coat):
    return 6 * side ** 2 * coat + 3 * np.pi * side * coat ** 2 + 4 / 3 * np.pi * coat ** 3


@pytest.mark.parametrize("cells", [40_000_000, 400_000])
def test_a_thin_skin_is_as_thick_as_asked_on_a_grid_coarse_beside_it(monkeypatch, cells):
    """With few cells a 30 mm cube is to its skin what a 140 mm one is in the app. The whole
    surface was once moved out until its thinnest edge was thick enough: 15 % too much."""
    monkeypatch.setattr(M.H, "MAX_CELLS", cells)
    cube = trimesh.creation.box((30, 30, 30))
    coat = M.split(cube.vertices, cube.faces, [0.6], add_outside=True)
    assert coat["mm3"][0] == pytest.approx(_true_coat(30, 0.6), rel=0.015)
    out = M.split(cube.vertices, cube.faces, [0.6, 0.6])
    assert out["mm3"][:2] == pytest.approx([27000 - 28.8 ** 3, 28.8 ** 3 - 27.6 ** 3], rel=0.015)


def test_a_skin_thinner_than_the_grid_can_make_is_refused_at_once(monkeypatch):
    monkeypatch.setattr(M.H, "_grid", lambda *_: pytest.fail("refused before the work"))
    big = trimesh.creation.box((400, 400, 400))
    for outside in (False, True):
        with pytest.raises(M.MaterialError, match=r"0\.9 mm or more"):
            M.split(big.vertices, big.faces, [0.6], add_outside=outside)


def test_the_grid_is_made_once_for_skins_alike(monkeypatch):
    made, real = [], M.H._grid
    monkeypatch.setattr(M.H, "_grid", lambda *a: made.append(a[2]) or real(*a))
    ball = trimesh.util.concatenate([_ball(), _ball(4.0)])              # with a piece left out on the way
    out = M.split(ball.vertices, ball.faces, [1.0] * 5)
    assert len(made) <= 2 and out["buried_parts"] == 1
    assert all(_solid(p).is_watertight for p in out["parts"])
    assert sum(out["mm3"]) == pytest.approx(_ball().volume, rel=1e-6)


def test_the_time_said_follows_the_size_and_the_skins():
    say = lambda mm, skins, **k: M.expected_seconds([mm] * 3, 12, skins, **k)     # noqa: E731
    assert say(20, [2]) < 2 < say(150, [1]) < say(150, [1, 1, 1]) < say(150, [1, 1, 1], add_outside=True) * 1.2 < 60


def test_far_from_the_origin_the_skins_are_the_same():
    near, far = _ball(), _ball(at=(1e6, -1e6, 1e6))
    a, b = (M.split(m.vertices, m.faces, [2.0])["mm3"] for m in (near, far))
    assert b == pytest.approx(a, rel=1e-3)


def test_pieces_that_run_into_each_other_are_counted_once():
    both = trimesh.util.concatenate([_ball(), _ball(at=(20, 0, 0))])
    out = M.split(both.vertices, both.faces, [2.0])
    one = _union(_ball(), _ball(at=(20, 0, 0))).volume
    assert sum(out["mm3"]) == pytest.approx(one, rel=1e-6)
    assert out["overlap_mm3"] == pytest.approx(2 * _ball().volume - one, rel=1e-6)
    assert M.split(_ball().vertices, _ball().faces, [2.0])["overlap_mm3"] == 0


@pytest.mark.parametrize("coat", [False, True])
def test_where_pieces_run_into_each_other_no_place_is_in_two_parts(coat):
    import manifold3d as m3

    boxes = [trimesh.creation.box((40, 30, 20)), trimesh.creation.box((40, 30, 20))]
    boxes[1].apply_translation((22, 5, 3))
    both = trimesh.util.concatenate(boxes)
    both.apply_translation((500, 0, 0))
    out = M.split(both.vertices, both.faces, [2.0, 2.0], add_outside=coat)
    solids = [m3.Manifold(m3.Mesh64(np.ascontiguousarray(v, np.float64), np.ascontiguousarray(f, np.uint64)))
              for v, f in out["parts"]]
    assert all(_solid(p).is_watertight for p in out["parts"]) and all(s.volume() > 0 for s in solids)
    for i, a in enumerate(solids):
        for b in solids[i + 1:]:
            assert (a ^ b).volume() < 1e-3 * min(a.volume(), b.volume())
    assert sum(out["mm3"]) == pytest.approx(m3.Manifold.batch_boolean(solids, m3.OpType.Add).volume(), rel=1e-4)
    assert out["pieces"] == 1 and out["buried_parts"] == 0, "the skins go round them both, not between them"
    low, high = np.vstack([out["parts"][0][0].min(0), out["parts"][0][0].max(0)])
    assert np.allclose(low + (2 if coat else 0), both.bounds[0], atol=0.2), "where it stood"


def test_a_piece_hidden_in_two_that_run_into_each_other_is_left_out_and_counted():
    three = trimesh.util.concatenate([_ball(), _ball(at=(20, 0, 0)), _ball(3.0)])
    out = M.split(three.vertices, three.faces, [2.0])
    assert out["buried_parts"] == 1 and out["overlap_mm3"] > 0 and out["pieces"] == 1
    assert sum(out["mm3"]) == pytest.approx(_union(_ball(), _ball(at=(20, 0, 0))).volume, rel=1e-6)


@pytest.mark.parametrize("pair", [False, True])
def test_a_speck_inside_out_does_not_stop_the_pieces_being_told_apart(pair):
    speck = _ball(0.5, at=(3, 0, 0))
    speck.invert()
    rest = [_ball()] + ([_ball(at=(20, 0, 0))] if pair else [])
    both = trimesh.util.concatenate(rest + [speck])
    out = M.split(both.vertices, both.faces, [2.0])
    whole = _union(*rest).volume if pair else rest[0].volume
    assert out["buried_parts"] == 1 and (out["overlap_mm3"] > 0) == pair
    assert sum(out["mm3"]) == pytest.approx(whole, rel=1e-4) and all(_solid(p).is_watertight for p in out["parts"])


def test_pieces_that_cannot_be_made_one_are_said_to_be_unknown(monkeypatch):
    import manifold3d as m3

    both = trimesh.util.concatenate([_ball(), _ball(at=(20, 0, 0))])
    monkeypatch.setattr(m3.Manifold, "batch_boolean", lambda *a: (_ for _ in ()).throw(RuntimeError("no")), raising=False)
    assert M.split(both.vertices, both.faces, [2.0])["overlap_mm3"] is None


# ------------------------------------------------------------------ what was asked
def test_parts_are_named_from_the_outside_in_and_nothing_is_made_up():
    one = M.asked([{"mm": 2, "material": "tpu"}], {"material": "wood"})
    assert [p["name"] for p in one] == ["Skin", "Inside"] and [p["material"] for p in one] == ["TPU", "Other"]
    bare = M.asked(None)
    assert [(p["filament"], p["mm"], p["material"], p["infill"], p["nozzle_mm"]) for p in bare] == \
        [(1, 2.0, "", None, None), (2, None, "", None, None)]
    assert [p["name"] for p in M.asked([{}, {}])] == ["Skin 1", "Skin 2", "Inside"]
    assert [p["name"] for p in M.asked([{}, {}, {}], add_outside=True)] == ["Coat", "Skin 1", "Skin 2", "Inside"]
    assert M.asked([{"colour": "#abcdef"}])[0]["colour"] == "#ABCDEF"
    assert M.asked([{"colour": "red\"/>"}])[0]["colour"] == M.COLOURS[0]


@pytest.mark.parametrize("skins, inside, words", [
    ([{"mm": 0.2}], None, "a thickness for the skin from 0.6 to 10 mm"), ([{"mm": "thick"}], None, "from 0.6 to 10 mm"),
    ([{"filament": 0}], None, "a filament number for the skin from 1 to 32"),
    ([{"filament": 2.7}], None, "a whole number"), ([{"filament": True}], None, "a whole number"),
    ([{"mm": True}], None, "from 0.6 to 10 mm"),
    ([{}], {"filament": 99}, "a filament number for the inside from 1 to 32"),
    ([{}, {"infill": 120}], None, "an infill for Skin 2 from 0 to 100"), ([], None, "from 1 to 6 skins"),
    ([{}] * 7, None, "from 1 to 6 skins"), ("2", None, "a list"), ([{}], "PLA", "like a skin"),
    ([{"filament": 1, "nozzle_mm": 0.2}], {"filament": 1, "nozzle_mm": 0.6}, "two nozzle sizes")])
def test_what_cannot_be_is_refused_in_words(skins, inside, words):
    with pytest.raises(M.MaterialError, match=words):
        M.asked(skins, inside)


def test_advice_says_what_the_file_cannot_hold():
    parts = M.asked([{"material": "PLA", "nozzle_mm": 0.2, "infill": 100}], {"material": "PLA", "nozzle_mm": 0.6, "infill": 15})
    said = " ".join(M.advice(parts))
    assert "Skin 100 %, Inside 15 %" in said
    assert "filament 1 on 0.2 mm, filament 2 on 0.6 mm" in said and "can mix them" in said
    assert "interlocking" not in said, "one plastic holds to itself"
    assert len(M.advice(M.asked([{}]))) == 1
    tpu = " ".join(M.advice(M.asked([{"material": "TPU"}], {"material": "PLA"})))
    assert "beam interlocking" in tpu and "softer TPU" in tpu
    doubts = M.doubts(M.asked([{"material": "TPU", "nozzle_mm": 0.2, "mm": 2}, {"mm": 1, "nozzle_mm": 0.6}]))
    assert len(doubts) == 2 and "TPU rarely prints" in doubts[0] and "less than two lines" in doubts[1]


# ------------------------------------------------------------------ the picture
def test_the_picture_is_each_part_cut_open_and_reads_back():
    ball = _ball()
    parts = M.split(ball.vertices, ball.faces, [2.0, 2.0])["parts"]
    halves = M.halves(parts)
    for half, part in zip(halves, parts):
        assert _solid(half).volume == pytest.approx(_solid(part).volume / 2, rel=0.01)
        assert half[0][:, 1].min() > -1e-6, "the half nearer the front is taken away"
    drawn = M.shape(halves[1])
    v = np.frombuffer(base64.b64decode(drawn["vertices"]), "<f4").reshape(-1, 3)
    f = np.frombuffer(base64.b64decode(drawn["faces"]), "<u4").reshape(-1, 3)
    assert len(f) == drawn["count"] == len(halves[1][1]) and np.allclose(v, halves[1][0], atol=1e-4)
    assert M.halves([parts[0], None])[1] is None
    pytest.importorskip("fast_simplification")
    assert M.shape(parts[1], most=500)["count"] <= 900


# ------------------------------------------------------------------ the file
THREE = [{"mm": 1, "filament": 3, "material": "TPU", "colour": "#112233"}, {"mm": 2, "filament": 1, "material": "PLA"}]


def _open(path):
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        return z.namelist(), ElementTree.fromstring(z.read("3D/3dmodel.model")), \
            ElementTree.fromstring(z.read("Metadata/model_settings.config")), \
            json.loads(z.read("Metadata/meshwright_palette.json"))


def _settings(element):
    return {m.get("key"): m.get("value") for m in element.findall("metadata")}


def test_the_file_is_one_object_of_parts_with_a_filament_each(tmp_path):
    svc = _service(_ball(), tmp_path, "ball.stl")
    path = str(tmp_path / "out.3mf")
    res = svc.export_materials(path, THREE, {"filament": 5, "infill": 20, "nozzle_mm": 0.6})
    names, model, config, palette = _open(path)
    objects = {o.get("id"): o for o in model.iter(f"{CORE}object")}
    items = list(model.iter(f"{CORE}item"))
    assert len(objects) == 4 and len(items) == 1
    parts = [c.get("objectid") for c in objects[items[0].get("objectid")].iter(f"{CORE}component")]
    said = config.find("object")
    assert said.get("id") == items[0].get("objectid"), "the settings are about the object on the plate"
    assert [p.get("id") for p in said.findall("part")] == parts
    assert [_settings(p) for p in said.findall("part")] == [
        {"name": "Skin 1 (TPU)", "extruder": "3"}, {"name": "Skin 2 (PLA)", "extruder": "1"},
        {"name": "Inside", "extruder": "5"}], "a name and a filament, nothing a slicer would drop"
    assert {p.get("subtype") for p in said.findall("part")} == {"normal_part"}
    assert [e["slot"] for e in palette["filaments"]] == [1, 3, 5] and palette["filaments"][1]["hex"] == "#112233"
    assert not any("project_settings" in n for n in names), "nothing about the printer: the slicer keeps its own"
    assert [p["filament"] for p in res["parts"]] == [3, 1, 5] and any("20 %" in a for a in res["advice"])


@pytest.mark.parametrize("outside", [False, True])
def test_the_parts_in_the_file_are_solids_standing_on_the_plate(tmp_path, outside):
    svc = _service(_ball(at=(50, 20, 80)), tmp_path)
    path = str(tmp_path / "out.3mf")
    res = svc.export_materials(path, [{"mm": 2}, {"mm": 2}], add_outside=outside)
    _, model, _, _ = _open(path)
    solids = []
    for o in list(model.iter(f"{CORE}object"))[:3]:
        v = np.array([[float(e.get(k)) for k in "xyz"] for e in o.iter(f"{CORE}vertex")])
        f = np.array([[int(e.get(k)) for k in ("v1", "v2", "v3")] for e in o.iter(f"{CORE}triangle")])
        solids.append(trimesh.Trimesh(v, f, process=False))
    assert all(s.is_watertight and s.volume > 0 for s in solids)
    r = 17 if outside else 15
    assert np.allclose(solids[0].bounds, [[-r, -r, 0], [r, r, 2 * r]], atol=0.1)
    assert all(np.allclose(s.bounds.mean(axis=0), [0, 0, r], atol=0.1) for s in solids), "all moved together"
    assert res["dimensions_mm"] == pytest.approx([2 * r] * 3, abs=0.15)


@pytest.mark.parametrize("outside", [False, True])
def test_meshwright_opens_its_own_file_as_the_whole_model_again(tmp_path, outside):
    svc = _service(_ball(), tmp_path)
    path = str(tmp_path / "out.3mf")
    svc.export_materials(path, THREE, add_outside=outside)
    back = threemf.read(path)
    assert len(back.faces) == len(_ball().faces) and "one whole" in back.note
    again = MeshService()
    again.load(path)
    mesh = again.current.mesh
    assert mesh.is_watertight and mesh.volume == pytest.approx(_ball().volume, rel=1e-4)
    assert mesh.extents == pytest.approx([30, 30, 30], abs=0.01), "the model without the coat"


@pytest.mark.parametrize("marker", ["many", None, {"part": 0}, {"part": 9, "faces": 10, "of": 2},
                                    {"part": float("inf"), "faces": 10, "of": 2},
                                    {"part": 0, "faces": 10 ** 9, "of": 2}, {"part": 0, "faces": 100, "of": 5}])
def test_a_damaged_marker_opens_the_file_as_any_other(tmp_path, marker):
    svc = _service(_ball(), tmp_path)
    path, odd = str(tmp_path / "out.3mf"), str(tmp_path / "odd.3mf")
    svc.export_materials(path)
    with zipfile.ZipFile(path) as a, zipfile.ZipFile(odd, "w") as b:
        for name in a.namelist():
            data = a.read(name)
            if name.endswith("palette.json"):
                data = json.dumps({**json.loads(data), "whole": marker}).encode()
            b.writestr(name, data)
    assert len(threemf.read(odd).faces) > len(_ball().faces)


def test_a_name_with_awkward_letters_is_written_safely(tmp_path):
    svc = _service(_ball(), tmp_path)
    path = str(tmp_path / ("Tom & 'Jo'.3mf" if os.name == "nt" else "Tom & 'Jo' <1>.3mf"))
    svc.export_materials(path)
    assert _settings(_open(path)[2].find("object"))["name"].startswith("Tom & 'Jo'")


def test_a_failed_save_leaves_the_older_file(tmp_path, monkeypatch):
    svc = _service(_ball(), tmp_path)
    path = tmp_path / "out.3mf"
    path.write_bytes(b"older")
    monkeypatch.setattr(M.CE, "_vertex_lines", lambda *_: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    with pytest.raises(ServiceError):
        svc.export_materials(str(path))
    assert path.read_bytes() == b"older" and [p.name for p in tmp_path.glob("out*")] == ["out.3mf"]


# ------------------------------------------------------------------ the service
def test_looking_changes_nothing_and_is_worked_out_once(tmp_path, monkeypatch):
    svc = _service(_ball(), tmp_path)
    before = svc.current
    first = svc.material_preview([{"mm": 2}], shape=True)
    calls = []
    real = M.split
    monkeypatch.setattr(M, "split", lambda *a, **k: calls.append(1) or real(*a, **k))
    svc.export_materials(str(tmp_path / "out.3mf"), [{"mm": 2, "filament": 4, "material": "TPU"}], {"infill": 10})
    assert not calls, "what the look found is what is saved, whatever the filaments"
    svc.material_preview([{"mm": 3}])
    svc.material_preview([{"mm": 3}], add_outside=True)
    assert calls == [1, 1]
    assert svc.current is before and len(svc._states) == 1
    said = first["materials"]["parts"]
    assert sum(p["cm3"] for p in said) == pytest.approx(_ball().volume / 1000, abs=0.02)
    assert sum(p["share"] for p in said) == pytest.approx(1, abs=0.001)
    assert [s["colour"] for s in first["shape"]] == [p["colour"] for p in said] and "shape" not in svc.material_preview()


def test_the_look_is_forgotten_when_the_model_changes(tmp_path):
    svc = _service(_ball(), tmp_path)
    svc.material_preview()
    assert svc._material_cache is not None
    svc.rotate([[1, 0, 0], [0, 0, -1], [0, 1, 0]])
    assert svc._material_cache is None


def test_skins_too_deep_are_said_and_what_fits_is_saved(tmp_path):
    svc = _service(trimesh.creation.box((30, 30, 6)), tmp_path)
    said = svc.material_preview([{"mm": 2}, {"mm": 2}, {"mm": 2}])["materials"]
    assert "nowhere thick enough for Skin 3 and the inside" in said["note"] and said["can_save"]
    assert len(svc.export_materials(str(tmp_path / "out.3mf"), [{"mm": 2}, {"mm": 2}, {"mm": 2}])["parts"]) == 2
    with pytest.raises(ServiceError, match="Nothing was saved"):
        svc.export_materials("", [{"mm": 4}], check=True)
    assert svc.material_preview([{"mm": 4}], add_outside=True)["materials"]["can_save"], "a coat always has a model in it"


def test_refusals_come_before_the_save_dialog(tmp_path):
    svc = _service(_ball(), tmp_path)
    with pytest.raises(ServiceError, match="a filament number for the skin"):
        svc.export_materials("", [{"filament": 77}], check=True)
    ok = svc.export_materials("", check=True)
    assert ok["success"] and "output_path" not in ok


def test_an_open_model_is_refused(tmp_path):
    ball = _ball()
    svc = _service(trimesh.Trimesh(ball.vertices, ball.faces[5:], process=False), tmp_path)
    for outside in (False, True):
        with pytest.raises(ServiceError, match="Press Repair first"):
            svc.material_preview(add_outside=outside)
