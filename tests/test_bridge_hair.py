"""Bridge hair must survive as separate, attached, layer-aligned 3MF parts. The behaviour all
round a shape is in test_bridge_hair_around.py; these keep the one-side cases and the export."""
import json
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import numpy as np
import pytest
import trimesh

from engine import bridge_hair, fur
from engine.service import MeshService, ServiceError


def box():
    return trimesh.creation.box(extents=(10, 10, 10))


def patch(mesh, axis=0, sign=1, **settings):
    owners = (mesh.face_normals[:, axis] * sign > .72).astype(int)
    return fur.plan(mesh, owners, [{"id": 1, "style": "hair", "density": 25, **settings}])[0]


def load(tmp_path, mesh):
    path = tmp_path / "hair.stl"
    mesh.export(path)
    svc = MeshService()
    svc.load(str(path))
    return svc


@pytest.mark.parametrize(("axis", "sign"), [(0, 1), (0, -1), (1, 1), (1, -1)])
def test_horizontal_lines_at_layer_centres(axis, sign):
    mesh = box().apply_translation([7, 3, 22])
    p = patch(mesh, axis, sign, first_layer_mm=.28, layer_mm=.16, length_mm=35)
    # 25 per cm² on a 10 mm side: rows 12 layers apart from 2 mm above the bed (the box stands on it
    # at z = 17), so 4 rows of 5 and 4 bars in turn (staggered by half a gap), every bar a whole
    # line inside the painted side.
    assert len(p["roots"]) == 18
    assert p["roots"][:, 2].min() - .08 >= 17 + bridge_hair.MIN_ROW_MM
    np.testing.assert_allclose(p["tips"] - p["roots"], np.tile(np.eye(3)[axis] * sign * 35, (18, 1)), atol=1e-9)
    levels = (p["roots"][:, 2] - 17 - .28) / .16 - .5
    np.testing.assert_allclose(levels, np.round(levels))
    assert np.diff(np.unique(levels)).min() >= 2
    across = p["roots"][:, 1 - axis] - [7, 3][1 - axis]
    assert np.abs(across).max() <= 5 - .45 / 2
    rows = [np.sort(across[np.isclose(p["roots"][:, 2], z)]) for z in np.unique(p["roots"][:, 2])]
    assert [len(r) for r in rows] == [5, 4, 5, 4]
    np.testing.assert_allclose(rows[1], (rows[0][1:] + rows[0][:-1]) / 2)
    assert p["wall"][0, 2] == 17
    assert p["wall"][1, 2] > p["tips"][:, 2].max()
    # The wall's inner face is where the strands end, 35 mm out from the side.
    outward = (p["tips"][:, axis] - [7, 3][axis]) * sign
    np.testing.assert_allclose(outward, 40)
    assert p["span_mm"] == pytest.approx([35, 35])


def test_curved_patch_is_attached_and_the_wall_is_separate():
    pytest.importorskip("manifold3d")
    mesh = trimesh.creation.cylinder(radius=10, height=15, sections=48)
    p = patch(mesh)
    # The strands leave the round side square to it, so each is the hair length, to the wall that
    # follows the side round at that distance. At the patch's edges the direction is averaged with
    # neighbours on one side only, so those lean a little and run a few hundredths further.
    assert 19.98 <= p["span_mm"][0] <= p["span_mm"][1] <= 20.1
    bars, wall = fur.printable_parts(mesh, [p], 1)[1]
    body = fur.body_solid(mesh, 1)
    assert len(bars.decompose()) == len(p["roots"])
    assert abs((body ^ bars).volume()) < 1e-6
    # Each bar reaches half a line into the wall, so the slicer joins them.
    assert (wall ^ bars).volume() == pytest.approx(len(p["roots"]) * .45 * .2 * .45 / 2, rel=.05)
    assert len((body + bars + wall).decompose()) == 1
    # A boolean union of exactly coplanar triangles is sensitive to rounding.
    # Check all roots after float32 conversion, independently of the connecting wall.
    import manifold3d as m
    v, f = fur.arrays(bars)
    printed = m.Manifold(m.Mesh(vert_properties=v.copy(), tri_verts=f.copy()))
    assert len((body + printed.translate([-.00001, 0, 0])).decompose()) == 1
    assert len((body + printed.translate([.001, 0, 0])).decompose()) == len(p["roots"]) + 1


@pytest.mark.parametrize("settings", [{"layer_mm": 0}, {"line_mm": .2, "layer_mm": .2},
                                      {"length_mm": 61}, {"first_layer_mm": -.2}])
def test_invalid_profile_rejected(settings):
    with pytest.raises(ValueError):
        patch(box(), **settings)


def test_bad_patch_layer_mismatch_and_density_cap():
    mesh = box()
    with pytest.raises(ValueError, match="upright"):
        patch(mesh, axis=2)
    with pytest.raises(ValueError, match="Too many"):
        fur.plan(mesh, (mesh.face_normals[:, 0] > .9).astype(int), [{"id": 1, "style": "hair"}], max_strands=2)
    owners = np.where(mesh.face_normals[:, 0] > .9, 1, np.where(mesh.face_normals[:, 0] < -.9, 2, 0))
    with pytest.raises(ValueError, match="same layer"):
        fur.plan(mesh, owners, [{"id": 1, "style": "hair"}, {"id": 2, "style": "hair", "layer_mm": .16}])


@pytest.mark.parametrize("x", [15, 25.5])
def test_strands_that_would_hit_an_obstacle_are_left_out_and_the_wall_goes_round_it(tmp_path, x):
    pytest.importorskip("manifold3d")
    obstacle = trimesh.creation.box(extents=(1, 4, 4)).apply_translation([x, 0, 0])
    svc = load(tmp_path, trimesh.util.concatenate([box(), obstacle]))
    areas = [{"side": "+x", "style": "hair", "density": 25, "points": [[5, 0, 0]], "radius_mm": 5}]
    preview = svc.fur_preview(areas, shape=True)
    row = preview["areas"][0]
    assert row["dropped"]["body"] > 0 and 0 < row["count"] < 23
    assert any("run into the model" in w for w in preview["warnings"])
    # No kept strand passes in front of the obstacle or touches it; the wall stands beyond it.
    roots = np.array(preview["shape"][0]["roots"])
    assert not np.any((np.abs(roots[:, 1]) < 2 + .45 / 2) & (np.abs(roots[:, 2]) <= 2 + .2 / 2))
    assert np.array(preview["shape"][0]["tips"])[:, 0].min() > x + .5
    path = tmp_path / "around.3mf"
    assert svc.export_fur(str(path), areas)["areas"][0]["count"] == row["count"]


def test_an_obstacle_in_front_of_every_strand_is_refused_in_words(tmp_path):
    pytest.importorskip("manifold3d")
    obstacle = trimesh.creation.box(extents=(1, 8, 8)).apply_translation([15, 0, 0])
    svc = load(tmp_path, trimesh.util.concatenate([box(), obstacle]))
    areas = [{"side": "+x", "style": "hair", "density": 25, "points": [[5, 0, 0]], "radius_mm": 5}]
    path = tmp_path / "blocked.3mf"
    for attempt in (lambda: svc.fur_preview(areas), lambda: svc.export_fur(str(path), areas)):
        with pytest.raises(ServiceError, match="run into another part of the model"):
            attempt()
    assert not path.exists()


def spike(root, tip):
    return {"id": 2, "style": "porcupine", "roots": np.array([root], float), "tips": np.array([tip], float),
            "root_mm": 1.2, "tip_mm": 1.2}


def test_the_build_refuses_a_wall_that_another_area_occupies():
    pytest.importorskip("manifold3d")
    mesh = box()
    with pytest.raises(ValueError, match="wall runs into the model or another fur area"):
        fur.printable_parts(mesh, [patch(mesh), spike([4, 0, 5], [25.5, 0, 0])], 1)


def test_a_bridge_another_area_blocks_is_left_out_and_counted_not_the_whole_area():
    pytest.importorskip("manifold3d")
    mesh = box()
    hair = patch(mesh)
    made = len(hair["roots"])
    # A spike from the top down across one bar's path, in the middle of the side.
    at = np.argmin(np.abs(hair["roots"][:, 1]) + np.abs(hair["roots"][:, 2] - hair["roots"][:, 2].mean()))
    root = hair["roots"][at]
    bars, _ = fur.printable_parts(mesh, [hair, spike([4, root[1], 5], [12, root[1], root[2]])], 1)[1]
    assert 1 <= hair["dropped"]["areas"] <= 3 and len(hair["roots"]) == made - hair["dropped"]["areas"]
    assert not np.any(np.all(np.isclose(hair["roots"], root), axis=1))
    assert len(fur.pieces(bars)[0]) == len(hair["roots"])


def test_bridges_all_blocked_by_another_area_are_refused_naming_it():
    pytest.importorskip("manifold3d")
    mesh = box()
    hair = patch(mesh)
    # A thick upright post as another area, across every path, standing just clear of the plate.
    wide = {"id": 2, "style": "porcupine", "roots": np.array([[12, 0, 6]], float),
            "tips": np.array([[12, 0, -4.9]], float), "root_mm": 14, "tip_mm": 14}
    with pytest.raises(ValueError, match="blocked on its way to the wall by another fur area"):
        fur.printable_parts(mesh, [hair, wide], 1)


def test_mixed_3mf_names_slots_layer_height_and_volume(tmp_path):
    pytest.importorskip("manifold3d")
    svc = load(tmp_path, box().apply_scale(.1))
    areas = [{"side": "+x", "style": "hair", "name": "Mane", "line_mm": .48, "length_mm": 15, "density": 25},
             {"side": "+z", "style": "bumps", "name": "Crown"}]
    svc.apply_fur(areas, "cm")
    preview = svc.fur_preview(shape=True)
    hair = preview["shape"][0]
    assert hair["height"] == pytest.approx(.02)
    assert hair["width"] == pytest.approx(.048)
    assert np.array(hair["tips"])[:, 0] == pytest.approx(2)
    assert hair["wall_mesh"]["count"] > 0
    path = tmp_path / "hair.3mf"
    saved = svc.export_fur(str(path))
    assert saved["areas"] == preview["areas"]
    with ZipFile(path) as archive:
        cfg = ET.fromstring(archive.read("Metadata/model_settings.config"))
        rows = [{e.get("key"): e.get("value") for e in part} for part in cfg.iter("part")]
        assert [(r["name"], r["extruder"]) for r in rows] == [
            ("Body", "1"), ("Mane", "2"), ("Mane - Cut away wall", "2"), ("Crown", "3")]
        model = ET.fromstring(archive.read("3D/3dmodel.model"))
        assert model.find("./{*}metadata[@name='Application']").text.startswith("Meshwright-")
        settings = json.loads(archive.read("Metadata/project_settings.config"))
        assert settings == {"filament_colour": ["#B9BEC6", "#975D3B", "#975D3B"]}
        for part in model.findall(".//{*}mesh")[1:3]:
            assert {t.get("paint_color") for t in part.findall(".//{*}triangle")} == {"8"}

        def read_part(index):
            obj = model.findall(".//{*}mesh")[index]
            v = [[float(e.get(k)) for k in "xyz"] for e in obj.findall(".//{*}vertex")]
            f = [[int(e.get(k)) for k in ("v1", "v2", "v3")] for e in obj.findall(".//{*}triangle")]
            return trimesh.Trimesh(v, f, process=False)
        bars, wall = read_part(1), read_part(2)
        assert bars.is_volume and wall.is_volume
        # Each bar runs from the skin 15 mm out, and half a line on into the wall.
        assert bars.volume == pytest.approx(len(hair["roots"]) * .48 * .2 * (15 + .24), rel=1e-5)
        assert wall.volume == pytest.approx(saved["areas"][0]["wall_mm3"], rel=1e-5)
        assert wall.bounds[0, 2] == pytest.approx(-5)
        assert bars.bounds[1, 0] == pytest.approx(20 + .24)
        # In front of the strands the wall is two lines thick, from where they end; it is not a
        # closed ring, so it has a leg at each end, beyond that.
        front = wall.section(plane_origin=[0, 0, 0], plane_normal=[0, 1, 0]).bounds
        assert front[:, 0] == pytest.approx([20, 20 + 2 * .48], abs=1e-4)
        assert not saved["areas"][0]["wall_closed"] and wall.bounds[1, 0] > 21


def test_narrow_obstacle_cannot_notch_a_single_line():
    pytest.importorskip("manifold3d")
    mesh = box()
    p = patch(mesh)
    made = len(p["roots"])
    root = p["roots"][0]
    chip = trimesh.creation.box(extents=(.3, .1, .1)).apply_translation(root + [5, .17, 0])
    bars, _ = fur.printable_parts(trimesh.util.concatenate([mesh, chip]), [p], 1)[1]
    # The notched strand is left out and counted; the others are printed.
    assert p["dropped"]["body"] == 1 and len(p["roots"]) == made - 1
    assert not np.any(np.all(np.isclose(p["roots"], root), axis=1))
    assert len(fur.pieces(bars)[0]) == made - 1


def test_two_hair_areas_share_layer_schedule_and_keep_independent_walls(tmp_path):
    pytest.importorskip("manifold3d")
    svc = load(tmp_path, box())
    svc.add_fur({"side": "+x", "name": "Mane", "style": "hair", "length_mm": 10})
    svc.add_fur({"side": "-x", "name": "Tail", "style": "hair", "length_mm": 35})
    preview = svc.fur_preview(shape=True)
    assert [a["filament"] for a in preview["areas"]] == [2, 3]
    assert np.array(preview["shape"][0]["tips"])[:, 0] == pytest.approx(15)
    assert np.array(preview["shape"][1]["tips"])[:, 0] == pytest.approx(-40)
    # Each painted side gets only its own stretch of wall, not a ring round the whole box.
    mane, tail = (np.array(s["wall"]) for s in preview["shape"])
    assert mane[0, 0] > 10 and tail[1, 0] < -35
    assert len(svc.undo()["fur_recipe"]["areas"]) == 1
    svc.redo()
    assert svc.fur_preview(shape=True)["shape"] == preview["shape"]


def test_a_wall_that_is_not_a_closed_ring_says_to_print_with_a_brim(tmp_path):
    pytest.importorskip("manifold3d")
    svc = load(tmp_path, box())
    one = svc.fur_preview([{"side": "+x", "style": "hair", "name": "Mane", "density": 25}])
    assert one["areas"][0]["wall_closed"] is False
    assert any(w.startswith("Mane: the cut-away wall goes only part of the way round") and "brim" in w
               for w in one["warnings"])
    # Hair all the way round (one brush stroke over the whole box): one closed ring, and no brim
    # needed, though the 10 mm box's sides are short beside the 20 mm hair and the strands alone
    # need under half of the ring.
    whole = [{"strokes": [{"points": [[0, 0, 0]], "radius_mm": 50}], "style": "hair", "name": "Mane", "density": 25}]
    round_ = svc.fur_preview(whole)
    assert round_["areas"][0]["wall_closed"] is True
    assert not any("brim" in w for w in round_["warnings"])


def test_strands_another_area_blocks_are_counted_and_said(tmp_path):
    pytest.importorskip("manifold3d")
    # A column standing on a plate: spikes on the plate's top stand in front of the hair's lowest rows.
    column = trimesh.creation.box((10, 10, 20)).apply_translation([0, 0, 10])
    plate = trimesh.creation.box((20, 20, 2)).apply_translation([5, 0, 1])
    svc = load(tmp_path, trimesh.boolean.union([column, plate]))
    areas = [{"side": "+x", "style": "hair", "name": "Mane", "density": 25},
             {"side": "+z", "style": "porcupine", "name": "Spikes"}]
    preview = svc.fur_preview(areas)
    mane = preview["areas"][0]
    assert mane["dropped"]["areas"] > 0 and mane["count"] > 0
    assert any(w.startswith("Mane: ") and "another fur area is in their way" in w for w in preview["warnings"])
